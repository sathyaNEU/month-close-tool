"""Journal file extracts (Stage 16c-2, ADR-0042): the posted journals an ERP without a connector takes as files.

- **What an extract takes:** an entity's journals of one period that the GL took and the ERP hasn't answered for
  (``posted``), that no earlier extract holds, and that are meant for the ERP (not the reversal of a journal it
  rejected, which it never took), in number order. At most 2,000 journals and 50,000 ledger lines, and totals a JSON
  number holds exactly: the period's later journals go in the next extract.
- **An extract is a record,** not a stored file: which journals it holds, each at its revision and content hash, who
  made it and when, and its manifest. The files are made again from the record on download and checked against the
  manifest; a journal that changed, or a file whose SHA-256 differs, refuses the download. The app keeps no copy.
- **Layout 1:**
  - ``journals.csv``, one row a journal;
  - ``journal_lines.csv``, one row a ledger line as the GL took it: a foreign-currency journal's lines with their
    functional amounts, and its FX rounding line;
  - ``journals.jsonl``, one journal a line with its lines, in canonical JSON, the text exactly as typed.

  Amounts are integer minor units and a rate a decimal string; times are UTC. CSV text that starts like a formula has
  a leading apostrophe, as the evidence pack's (CWE-1236); the JSON lines are exact.
- **The manifest** (``manifest.json``, canonical JSON): the layout, the extract, the entity and period, who made it
  and when, the journal and line counts, the totals per currency and per functional currency, and each file's rows,
  bytes and SHA-256.
- **A journal reaches the ERP once:** an entity whose journals go through the ERP's connector has no extracts, and the
  connector never sends a journal an extract holds (:mod:`close_app.erp.flow`).
"""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import Connection, RowMapping, text

from close_app.close.evidence_pack import zip_files
from close_app.errors import Problem
from close_app.journals.evidence import FORMULA_START, spreadsheet_safe
from close_contracts.canonical_json import MAX_SAFE_INTEGER, canonical_json

LAYOUT_VERSION: Final = 1
MAX_JOURNALS: Final = 2_000  # journals in one extract
MAX_LINES: Final = 50_000  # ledger lines in one extract (a journal has at most 10,001, its FX rounding line included)
JOURNAL_COLUMNS: Final = (
    "journal_id", "entity_id", "number", "period", "accounting_date", "original_period", "currency",
    "total_debit_minor", "total_credit_minor", "functional_currency", "functional_debit_minor",
    "functional_credit_minor", "fx_rate", "fx_rate_date", "fx_rate_type", "ledger_line_count", "description",
    "header", "source", "reverses_journal_id", "revision", "content_hash", "posted_at",
)  # fmt: skip
LINE_COLUMNS: Final = (
    "journal_id", "number", "line_no", "line_kind", "account", "side", "amount_minor", "currency",
    "functional_amount_minor", "functional_currency", "dimensions", "description",
)  # fmt: skip
FILES: Final = ("journals.csv", "journal_lines.csv", "journals.jsonl")
FORMULA_GUARD: Final = f"a text cell starting with one of {list(FORMULA_START)} has a leading apostrophe"

# A period's journals the ERP still waits for: posted, meant for it, and in no extract.
_WAITING_WHERE: Final = (
    "j.entity_id = :e AND j.period = :p AND j.status = 'posted' AND NOT j.erp_skip "
    "AND NOT EXISTS (SELECT FROM journal_extract_journals x WHERE x.journal_id = j.journal_id)"
)
# FOR SHARE: the ERP's answer for one of them waits until the extract is made, and then finds it extracted.
_WAITING: Final = text(
    "SELECT j.journal_id, j.number, j.revision, j.content_hash, j.currency, j.total_debit_minor, "  # noqa: S608
    "j.functional_currency, coalesce(j.functional_debit_minor, j.total_debit_minor) AS functional_debit_minor, "
    "coalesce(j.ledger_line_count, j.line_count) AS ledger_line_count "
    f"FROM journals j WHERE {_WAITING_WHERE} ORDER BY j.number LIMIT :n FOR SHARE OF j"
)  # S608: fixed SQL text, no input
_WAITING_COUNT: Final = text(
    "SELECT count(*) AS journals, coalesce(sum(coalesce(j.ledger_line_count, j.line_count)), 0) AS lines "  # noqa: S608
    f"FROM journals j WHERE {_WAITING_WHERE}"
)
_LOCK: Final = text("SELECT pg_advisory_xact_lock(hashtextextended('journal_extracts:' || :e || ':' || :p, 0))")
_PERIOD: Final = text("SELECT 1 FROM accounting_periods WHERE entity_id = :e AND period = :p")
_JOURNALS: Final = text(
    "SELECT j.journal_id, j.entity_id, j.number, j.period, j.accounting_date, j.original_period, j.currency, "
    "j.total_debit_minor, j.total_credit_minor, j.functional_currency, "
    "coalesce(j.functional_debit_minor, j.total_debit_minor) AS functional_debit_minor, "
    "coalesce(j.functional_credit_minor, j.total_credit_minor) AS functional_credit_minor, c.rate AS fx_rate, "
    "c.rate_date AS fx_rate_date, c.rate_type AS fx_rate_type, "
    "coalesce(j.ledger_line_count, j.line_count) AS ledger_line_count, j.description, j.header, j.source, "
    "j.reverses_journal_id, j.revision, j.content_hash, j.posted_at FROM journals j "
    "LEFT JOIN journal_conversions c ON c.journal_id = j.journal_id AND c.submission = j.submission "
    "WHERE j.journal_id = ANY (:ids) ORDER BY j.number"
)
# The lines as the GL took them: what posting_queue gave the posting job (migration 0006), for these journals.
_LINES: Final = text(
    "SELECT j.journal_id, j.number, l.line_no, 'entry' AS line_kind, l.account, l.side, l.amount_minor, j.currency, "
    "COALESCE((c.detail #>> ARRAY['lines', (l.line_no - 1)::text, 'functional_amount_minor'])::bigint, "
    "l.amount_minor) AS functional_amount_minor, j.functional_currency, l.dimensions, l.description "
    "FROM journals j JOIN journal_lines l ON l.journal_id = j.journal_id AND l.revision = j.revision "
    "LEFT JOIN journal_conversions c ON c.journal_id = j.journal_id AND c.submission = j.submission "
    "WHERE j.journal_id = ANY (:ids) "
    "UNION ALL "
    "SELECT j.journal_id, j.number, j.line_count + 1, 'fx_rounding', c.rounding_account, c.rounding_side, 0::bigint, "
    "j.currency, c.rounding_minor, j.functional_currency, '{}'::jsonb, 'FX rounding' FROM journals j "
    "JOIN journal_conversions c ON c.journal_id = j.journal_id AND c.submission = j.submission "
    "WHERE j.journal_id = ANY (:ids) AND c.rounding_minor > 0 "
    "ORDER BY number, line_no"
)
_INSERT: Final = text(
    "INSERT INTO journal_extracts (extract_id, entity_id, period, layout_version, journal_count, line_count, "
    "manifest, manifest_sha256, created_by, created_at) VALUES (:id, :e, :p, :v, :jc, :lc, CAST(:m AS jsonb), "
    ":sha, :by, :at)"
)
_INSERT_JOURNAL: Final = text(
    "INSERT INTO journal_extract_journals (extract_id, journal_id, revision, content_hash) VALUES (:x, :j, :r, :h)"
)
_ONE: Final = text("SELECT * FROM journal_extracts WHERE extract_id = :id")
_HELD: Final = text(
    "SELECT x.journal_id, x.revision, x.content_hash, j.number FROM journal_extract_journals x "
    "JOIN journals j ON j.journal_id = x.journal_id WHERE x.extract_id = :id ORDER BY j.number"
)


@dataclass(frozen=True)
class Waiting:
    """The period's journals the ERP still waits for, outside any extract."""

    journals: int
    lines: int


@dataclass(frozen=True)
class Made:
    """An extract's files and manifest, as made from its journals."""

    files: dict[str, bytes]
    manifest: dict[str, Any]

    @property
    def manifest_bytes(self) -> bytes:
        return canonical_json(self.manifest)

    def zip(self) -> bytes:
        return zip_files({**self.files, "manifest.json": self.manifest_bytes})


def waiting(conn: Connection, entity_id: str, period: str) -> Waiting:
    row = conn.execute(_WAITING_COUNT, {"e": entity_id, "p": period}).one()
    return Waiting(int(row.journals), int(row.lines))


def period_exists(conn: Connection, entity_id: str, period: str) -> bool:
    return conn.execute(_PERIOD, {"e": entity_id, "p": period}).first() is not None


def choose(conn: Connection, entity_id: str, period: str) -> list[RowMapping]:
    """The journals the next extract takes: the waiting ones in number order, up to the journal and line limits, and
    while every total stays a number JSON holds exactly."""
    rows = conn.execute(_WAITING, {"e": entity_id, "p": period, "n": MAX_JOURNALS}).mappings().all()
    chosen: list[RowMapping] = []
    lines = 0
    totals: dict[tuple[str, str], int] = {}
    for row in rows:
        adds = {
            ("currency", str(row["currency"])): int(row["total_debit_minor"]),
            ("functional", str(row["functional_currency"])): int(row["functional_debit_minor"]),
        }
        over = any(totals.get(key, 0) + amount > MAX_SAFE_INTEGER for key, amount in adds.items())
        if (chosen and lines + int(row["ledger_line_count"]) > MAX_LINES) or (chosen and over):
            break
        chosen.append(row)
        lines += int(row["ledger_line_count"])
        for key, amount in adds.items():
            totals[key] = totals.get(key, 0) + amount
    return chosen


def create(conn: Connection, entity_id: str, period: str, *, actor: str) -> tuple[dict[str, Any], Waiting] | None:
    """Make an extract of the period's waiting journals, in ``conn``'s transaction; None when nothing waits. One extract
    of an entity's period is made at a time, so two never take the same journal."""
    conn.execute(_LOCK, {"e": entity_id, "p": period})
    chosen = choose(conn, entity_id, period)
    if not chosen:
        return None
    extract_id = uuid.uuid4()
    made_at = datetime.now(tz=UTC)
    made = make(
        conn,
        {"extract_id": str(extract_id), "entity_id": entity_id, "period": period, "made_by": actor,
         "made_at": made_at.isoformat()},
        [(r["journal_id"], int(r["revision"]), str(r["content_hash"])) for r in chosen],
    )  # fmt: skip
    manifest = made.manifest
    conn.execute(
        _INSERT,
        {
            "id": extract_id,
            "e": entity_id,
            "p": period,
            "v": LAYOUT_VERSION,
            "jc": manifest["journal_count"],
            "lc": manifest["line_count"],
            "m": made.manifest_bytes.decode("utf-8"),
            "sha": hashlib.sha256(made.manifest_bytes).hexdigest(),
            "by": actor,
            "at": made_at,
        },
    )
    conn.execute(
        _INSERT_JOURNAL,
        [{"x": extract_id, "j": r["journal_id"], "r": r["revision"], "h": r["content_hash"]} for r in chosen],
    )
    row = conn.execute(_ONE, {"id": extract_id}).mappings().one()
    return as_json(row), waiting(conn, entity_id, period)


def load(conn: Connection, extract_id: uuid.UUID) -> RowMapping | None:
    return conn.execute(_ONE, {"id": extract_id}).mappings().first()


def held(conn: Connection, extract_id: uuid.UUID) -> list[RowMapping]:
    """The journals an extract holds, in number order, each at the revision and content hash it holds them at."""
    return list(conn.execute(_HELD, {"id": extract_id}).mappings())


def remake(conn: Connection, row: RowMapping) -> Made:
    """An extract's files and manifest made again from its record, checked against the manifest it was made with."""
    manifest: dict[str, Any] = dict(row["manifest"])
    if hashlib.sha256(canonical_json(manifest)).hexdigest() != row["manifest_sha256"]:
        raise _differs(row, "its manifest isn't the one it was made with")
    if int(row["layout_version"]) != LAYOUT_VERSION:
        raise _differs(row, f"its layout {row['layout_version']} isn't one this version of the app makes")
    journals = [(r["journal_id"], int(r["revision"]), str(r["content_hash"])) for r in held(conn, row["extract_id"])]
    keys = ("extract_id", "entity_id", "period", "made_by", "made_at")
    made = make(conn, {k: manifest.get(k) for k in keys}, journals, record=row)
    for name in sorted(set(manifest.get("files", {})) | set(made.manifest["files"])):
        if manifest.get("files", {}).get(name) != made.manifest["files"].get(name):
            raise _differs(row, f"{name} isn't the file it was made as")
    if made.manifest != manifest:
        raise _differs(row, "its counts or totals aren't the ones it was made with")
    return made


def make(
    conn: Connection,
    about: Mapping[str, Any],
    journals: Sequence[tuple[Any, int, str]],
    *,
    record: RowMapping | None = None,
) -> Made:
    """The files and manifest of an extract holding ``journals`` (id, revision, content hash), read on ``conn``. A
    journal whose revision or content isn't the one given refuses it: the GL took it as it was then."""
    ids = [j for j, _, _ in journals]
    expected = {str(j): (revision, content) for j, revision, content in journals}
    heads = conn.execute(_JOURNALS, {"ids": ids}).mappings().all()
    found = {str(h["journal_id"]): h for h in heads}
    for journal_id, (revision, content) in expected.items():
        head = found.get(journal_id)
        if head is None or int(head["revision"]) != revision or str(head["content_hash"]) != content:
            raise _differs(record, f"journal {journal_id} isn't the one it holds")
    journals_csv, lines_csv, jsonl = _Csv(JOURNAL_COLUMNS), _Csv(LINE_COLUMNS), io.BytesIO()
    for head in heads:
        journals_csv.add([_value(head[c]) for c in JOURNAL_COLUMNS])
    # The lines stream in the journals' order, a thousand at a time: one journal's lines are held, never all of them.
    stream = iter(conn.execute(_LINES.execution_options(yield_per=1_000), {"ids": ids}).mappings())
    line = next(stream, None)
    for head in heads:
        mine: list[RowMapping] = []
        while line is not None and line["journal_id"] == head["journal_id"]:
            mine.append(line)
            lines_csv.add([_value(line[c]) for c in LINE_COLUMNS])
            line = next(stream, None)
        jsonl.write(canonical_json(_journal_json(head, mine)) + b"\n")
    files = {
        "journals.csv": journals_csv.done(),
        "journal_lines.csv": lines_csv.done(),
        "journals.jsonl": jsonl.getvalue(),
    }
    rows = {"journals.csv": journals_csv.rows, "journal_lines.csv": lines_csv.rows, "journals.jsonl": len(heads)}
    manifest = {
        "layout_version": LAYOUT_VERSION,
        **dict(about),
        "journal_count": len(heads),
        "line_count": lines_csv.rows,
        "totals": _totals(heads, "currency", "total_debit_minor", "total_credit_minor"),
        "functional_totals": _totals(heads, "functional_currency", "functional_debit_minor", "functional_credit_minor"),
        "csv": {"formula_guard": FORMULA_GUARD},
        "files": {
            name: {"sha256": hashlib.sha256(body).hexdigest(), "rows": rows[name], "bytes": len(body)}
            for name, body in files.items()
        },
    }
    return Made(files, manifest)


def as_json(row: RowMapping) -> dict[str, Any]:
    manifest = row["manifest"]
    return {
        "extract_id": str(row["extract_id"]),
        "entity_id": row["entity_id"],
        "period": row["period"],
        "layout_version": int(row["layout_version"]),
        "journal_count": int(row["journal_count"]),
        "line_count": int(row["line_count"]),
        "totals": manifest["totals"],
        "functional_totals": manifest["functional_totals"],
        "files": manifest["files"],
        "manifest_sha256": row["manifest_sha256"],
        "created_by": row["created_by"],
        "created_at": row["created_at"].astimezone(UTC).isoformat(),
    }


def filename(row: RowMapping) -> str:
    return f"journal-extract-{row['entity_id']}-{row['period']}-{str(row['extract_id'])[:8]}.zip"


def _journal_json(head: RowMapping, lines: Sequence[RowMapping]) -> dict[str, Any]:
    body = {c: _json_value(head[c]) for c in JOURNAL_COLUMNS if c not in {"fx_rate", "fx_rate_date", "fx_rate_type"}}
    body["fx"] = (
        None
        if head["fx_rate"] is None
        else {k: _json_value(head[f"fx_{k}"]) for k in ("rate", "rate_date", "rate_type")}
    )
    body["lines"] = [
        {c: _json_value(ln[c]) for c in LINE_COLUMNS if c not in {"journal_id", "number", "currency",
                                                                 "functional_currency"}}
        for ln in lines
    ]  # fmt: skip
    return body


def _totals(heads: Sequence[RowMapping], currency: str, debit: str, credit: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for h in heads:
        t = out.setdefault(str(h[currency]), {"journals": 0, "debit_minor": 0, "credit_minor": 0})
        t["journals"] += 1
        t["debit_minor"] += int(h[debit])
        t["credit_minor"] += int(h[credit])
    return out


def _json_value(value: Any) -> Any:
    """A value as the JSON lines hold it: text exactly, numbers as integers, a rate as a decimal string."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, Mapping):
        return {str(k): _json_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_value(v) for v in value]
    return _plain(value)


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()  # the same text whatever the session's time zone
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _value(value: Any) -> Any:
    """A value as a CSV cell holds it: JSON as canonical JSON, text a spreadsheet won't run as a formula."""
    if isinstance(value, Mapping | list):
        return spreadsheet_safe(canonical_json(_json_value(value)).decode("utf-8"))
    plain = _plain(value)
    return spreadsheet_safe(plain) if isinstance(plain, str) else plain


class _Csv:
    """A CSV file written a row at a time: its header, then its rows."""

    def __init__(self, columns: Sequence[str]) -> None:
        self._out = io.StringIO(newline="")
        self._writer = csv.writer(self._out, lineterminator="\n")
        self._writer.writerow(columns)
        self.rows = 0

    def add(self, row: Sequence[Any]) -> None:
        self._writer.writerow(row)
        self.rows += 1

    def done(self) -> bytes:
        return self._out.getvalue().encode("utf-8")


def _differs(row: RowMapping | None, why: str) -> Problem:
    which = f"extract {row['extract_id']}" if row is not None else "the extract"
    return Problem(
        409,
        "The extract can't be made again as it was",
        f"{which} no longer matches its record: {why}",
        kind="conflict",
    )
