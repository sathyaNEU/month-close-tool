"""CSV import of journals for one entity (BlackLine's "Import from Excel"; an XLSX workbook arrives here as CSV).

One row per journal line. Rows with the same ``journal_key`` form one journal:

- **Required columns:** ``journal_key``, ``template_id``, ``accounting_date``, ``description``, ``account``,
  ``side`` (DR or CR) and ``amount`` (in major units, such as 1234.56).
- **Optional columns:** ``currency`` (Stage 7c; empty means the entity's functional currency), ``line_description``,
  ``header:<column>``, ``dim:<dimension>`` and ``value:<column>``.
- **Journal-level values** (template, date, description, currency, header) come from a journal's first row. A later
  row may repeat them or leave them empty.
- **Amounts** are read with the journal currency's own decimals (none for JPY, three for KWD).
- **All or nothing.** Every journal is checked before any is created, and problems come back with CSV row numbers
  (the header is row 1). A rejected file is still recorded, with its SHA-256 and its issues.
- **Submitting what it creates** (Stage 16c-3): an import may submit every journal it creates, each routed as if it
  were submitted by hand, in the same transaction. Still all or nothing: a journal that can't be submitted refuses the
  import, which creates nothing and is recorded with why.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Final
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import Connection, RowMapping, text

from close_app import audit
from close_app.errors import Problem
from close_app.identity import Principal
from close_app.journals import store, workflow
from close_app.journals.setup import Setup
from close_contracts.config.journal_workflow import Entity
from close_contracts.fx import Rate, RateKey
from close_contracts.journals import JournalDraft, journal_issues
from close_contracts.money import CURRENCY_EXPONENTS

MAX_BYTES: Final = 5 * 1024 * 1024
MAX_ROWS: Final = 50_000
MAX_DIGITS: Final = 18  # amounts stay below 10^18 minor units, the platform's range (close_contracts.money)
# Plain or scientific notation (spreadsheet numbers arrive as "1E+16"), an optional "+", ASCII digits only.
_AMOUNT: Final = re.compile(r"\+?(?:[0-9]{1,40}(?:\.[0-9]{0,40})?|\.[0-9]{1,40})(?:[eE][+-]?[0-9]{1,3})?")
REQUIRED: Final = ("journal_key", "template_id", "accounting_date", "description", "account", "side", "amount")
JOURNAL_LEVEL: Final = ("template_id", "accounting_date", "description")
OPTIONAL: Final = ("currency", "line_description")
_PREFIXED: Final = re.compile(r"^(header|dim|value):([a-z][a-z0-9_]{0,40})$")
_PERIOD: Final = text("SELECT status FROM accounting_periods WHERE entity_id = :e AND period = :p")
MAX_REFUSALS: Final = 100  # journals named when an import can't submit them (Stage 16c-3)
_RECORD: Final = text(
    "INSERT INTO journal_imports (import_id, entity_id, sha256, row_count, journal_count, status, issues, "
    "imported_by) VALUES (:id, :e, :sha, :rows, :n, :st, CAST(:issues AS jsonb), :by)"
)


@dataclass
class _Group:
    first_row: int
    fields: dict[str, str]
    header: dict[str, str]
    lines: list[dict[str, Any]] = field(default_factory=list)
    rows: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Parsed:
    """A journal the file holds: its key in the file, the row it starts on, and its draft."""

    key: str
    first_row: int
    draft: JournalDraft


class _Refused(Exception):  # noqa: N818 (not an error: the import's answer)
    """Journals the import couldn't submit: everything it made is taken back."""

    def __init__(self, issues: list[dict[str, str]]) -> None:
        super().__init__("not submitted")
        self.issues = issues


def _malformed(reader: csv.DictReader[str], exc: csv.Error) -> dict[str, str]:
    return {"code": "malformed_csv", "path": f"/rows/{max(reader.line_num, 1)}", "message": f"not valid CSV: {exc}"}


def _issue(row: int, where: str, code: str, message: str) -> dict[str, str]:
    return {"code": code, "path": f"/rows/{row}/{where}".rstrip("/"), "message": message}


def _minor(amount: str, units: int) -> int | None:
    """A positive amount in minor units, or None. ASCII digits only (``Decimal`` would also take "1_000" and other
    scripts' digits), and exact: more decimals than the currency has, trailing zeros aside, are refused rather than
    rounded (ADR-0017), and no decimal context can round, overflow or trap on the way."""
    value = amount.strip()
    if not _AMOUNT.fullmatch(value):
        return None
    _, digits, exp = Decimal(value).as_tuple()  # the pattern admits only finite numbers
    places, shift = list(digits), int(exp) + units
    while places and places[-1] == 0 and shift < 0:  # trailing zeros past the currency's decimals
        places.pop()
        shift += 1
    if not places or shift < 0 or len(places) + shift > MAX_DIGITS:
        return None
    minor = int("".join(map(str, places))) * 10**shift
    return minor if minor > 0 else None


def _groups(reader: csv.DictReader[str], entity: Entity, issues: list[dict[str, str]]) -> dict[str, _Group]:
    groups: dict[str, _Group] = {}
    for raw in reader:
        n = reader.line_num  # the file line that ends the row: blank lines and quoted line breaks count
        row = {k: (v or "").strip() for k, v in raw.items() if k is not None}
        key = row["journal_key"]
        if not key:
            issues.append(_issue(n, "journal_key", "missing_key", "every row needs a journal_key"))
            continue
        header = {m.group(2): v for k, v in row.items() if (m := _PREFIXED.match(k)) and m.group(1) == "header" and v}
        group = groups.get(key)
        level = {f: row.get(f, "") for f in (*JOURNAL_LEVEL, "currency")}
        if group is None:
            group = groups[key] = _Group(n, level, header)
        else:
            issues.extend(
                _issue(n, f, "inconsistent_journal", f"{f} differs from row {group.first_row}")
                for f, value in level.items()
                if value and value != group.fields[f]
            )
            for k, v in header.items():
                if group.header.get(k, v) != v:
                    issues.append(
                        _issue(n, f"header:{k}", "inconsistent_journal", f"differs from row {group.first_row}")
                    )
                group.header.setdefault(k, v)
        currency = group.fields["currency"] or entity.functional_currency
        units = CURRENCY_EXPONENTS.get(currency)
        if units is None:
            issues.append(_issue(n, "currency", "unknown_currency", f"{currency} is not a currency the platform knows"))
            continue
        amount = _minor(row["amount"], units)
        if amount is None:
            message = f"{row['amount']!r} isn't a positive {currency} amount with at most {units} decimals"
            issues.append(_issue(n, "amount", "invalid_amount", message))
            continue
        group.lines.append(
            {
                "account": row["account"],
                "side": row["side"].upper(),
                "amount_minor": amount,
                "description": row.get("line_description", ""),
                "dimensions": {
                    m.group(2): v for k, v in row.items() if (m := _PREFIXED.match(k)) and m.group(1) == "dim" and v
                },
                "values": {
                    m.group(2): v for k, v in row.items() if (m := _PREFIXED.match(k)) and m.group(1) == "value" and v
                },
            }
        )
        group.rows.append(n)
    return groups


_LINE_COLUMNS: Final = {"amount_minor": "amount", "description": "line_description"}
_PREFIX_OF: Final = {"dimensions": "dim", "values": "value"}


def _line_column(parts: list[str]) -> str:
    """A line's field as the file names its column (Stage 9b): ``amount``, ``line_description``, ``dim:<d>``,
    ``value:<v>``; any other field as it is."""
    if len(parts) >= 2 and parts[0] in _PREFIX_OF:
        return f"{_PREFIX_OF[parts[0]]}:{parts[1]}"
    if len(parts) == 1:
        return _LINE_COLUMNS.get(parts[0], parts[0])
    return "/".join(parts)


def _row_path(group: _Group, path: str) -> tuple[int, str]:
    """Map a journal issue's path to a CSV row and column: a line's issue to that line's row, the rest to the first
    row. A journal's own problem with its lines (unbalanced, too few) stays ``lines``."""
    parts = path.strip("/").split("/")
    if len(parts) >= 2 and parts[0] == "lines" and parts[1].isdigit() and int(parts[1]) < len(group.rows):
        return group.rows[int(parts[1])], _line_column(parts[2:])
    if parts[0] == "header" and len(parts) > 1:
        return group.first_row, f"header:{parts[1]}"
    return group.first_row, "/".join(parts)


def parse(body: bytes, setup: Setup, entity: Entity, tx: Connection) -> tuple[list[Parsed], int, list[dict[str, str]]]:
    """The journals in ``body``, the number of data rows, and every problem found (empty when all are valid)."""
    issues: list[dict[str, str]] = []
    try:
        text_body = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], 0, [{"code": "not_utf8", "path": "/", "message": "the file must be UTF-8 text"}]
    reader = csv.DictReader(io.StringIO(text_body, newline=""))
    try:
        columns = reader.fieldnames or []
    except csv.Error as exc:
        return [], 0, [_malformed(reader, exc)]
    missing = [c for c in REQUIRED if c not in columns]
    unknown = [c for c in columns if c not in REQUIRED and c not in OPTIONAL and not _PREFIXED.match(c)]
    if missing or unknown:
        message = f"missing columns: {missing}; unknown columns: {unknown}"
        return [], 0, [{"code": "bad_columns", "path": "/rows/1", "message": message}]
    try:
        groups = _groups(reader, entity, issues)
    except csv.Error as exc:  # an unbalanced quote, say: refused and recorded like any other invalid file
        return [], max(reader.line_num - 1, 0), [_malformed(reader, exc)]
    rows = reader.line_num - 1
    if rows > MAX_ROWS:
        return [], rows, [{"code": "too_many_rows", "path": "/", "message": f"at most {MAX_ROWS} rows"}]
    drafts: list[Parsed] = []
    for key, group in groups.items():
        try:
            draft = JournalDraft.model_validate(
                {
                    "entity_id": entity.entity_id,
                    "template_id": group.fields["template_id"],
                    "accounting_date": group.fields["accounting_date"],
                    "description": group.fields["description"],
                    "header": group.header,
                    "lines": group.lines,
                    "currency": None
                    if group.fields["currency"] in ("", entity.functional_currency)
                    else group.fields["currency"],
                }
            )
        except ValidationError as exc:
            for e in exc.errors():
                n, where = _row_path(group, "/".join(map(str, e["loc"])))
                issues.append(_issue(n, where, str(e["type"]), str(e["msg"])))
            continue
        template = setup.templates.get(draft.template_id)
        if template is None:
            issues.append(
                _issue(group.first_row, "template_id", "unknown_template", f"{draft.template_id} is not active")
            )
            continue
        for i in journal_issues(
            draft,
            template=template[0],
            chart=setup.chart,
            dimensions=setup.dimensions,
            currency=entity.functional_currency,
        ):
            n, where = _row_path(group, i.path)
            issues.append(_issue(n, where, i.code, i.message))
        status = tx.execute(_PERIOD, {"e": entity.entity_id, "p": store.period_of(draft.accounting_date)}).scalar()
        if status not in store.TAKES_MANUAL:
            message = f"period {store.period_of(draft.accounting_date)} is {status or 'not opened'}"
            issues.append(_issue(group.first_row, "accounting_date", "period_not_open", message))
        drafts.append(Parsed(key, group.first_row, draft))
    return drafts, rows, issues


def rate_keys(parsed: list[Parsed], entity: Entity) -> set[RateKey]:
    """The rates the file's foreign-currency journals need to be submitted, each at its accounting date."""
    return {
        RateKey(item.draft.currency, entity.functional_currency, item.draft.accounting_date)
        for item in parsed
        if item.draft.currency is not None and item.draft.currency != entity.functional_currency
    }


def run(
    tx: Connection,
    setup: Setup,
    entity: Entity,
    body: bytes,
    *,
    p: Principal,
    request_id: str | None,
    digest: str | None = None,
    refused: list[dict[str, str]] | None = None,
    submit: bool = False,
    rates: Mapping[RateKey, Rate] | None = None,
) -> tuple[int, dict[str, Any]]:
    """Create every journal in the file, or none, and with ``submit`` submit each one too: a journal that can't be
    submitted refuses the import. Returns the HTTP status and body (201, or 422 with the issues).

    ``digest`` is the uploaded file's SHA-256 when ``body`` was converted from it (an XLSX workbook), and
    ``refused`` holds the issues of a file that couldn't be converted at all; either way the import is recorded.
    ``rates`` are the foreign-currency journals' rates, looked up before the transaction (:func:`rate_keys`)."""
    digest = digest or hashlib.sha256(body).hexdigest()
    import_id = uuid.uuid4()
    parsed: list[Parsed] = []
    rows = 0
    if refused is not None:
        issues = refused
    elif len(body) > MAX_BYTES:
        issues = [{"code": "too_large", "path": "/", "message": f"at most {MAX_BYTES} bytes"}]
    else:
        parsed, rows, issues = parse(body, setup, entity, tx)
    if not issues and not parsed:
        issues = [{"code": "empty", "path": "/", "message": "the file has no journal lines"}]
    created: list[dict[str, Any]] = []
    if not issues:
        try:
            with tx.begin_nested():  # all or nothing: a journal that can't be submitted takes back every one made
                _record(tx, import_id=import_id, entity_id=entity.entity_id, digest=digest, rows=rows,
                        journals=len(parsed), issues=[], by=p.user_id)  # fmt: skip
                created = _create(tx, setup, parsed, import_id, p=p, request_id=request_id, submit=submit,
                                  rates=rates or {})  # fmt: skip
        except _Refused as refusal:
            issues = refusal.issues
    status = "rejected" if issues else "created"
    if issues:
        _record(tx, import_id=import_id, entity_id=entity.entity_id, digest=digest, rows=rows, journals=0,
                issues=issues, by=p.user_id)  # fmt: skip
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "journal.import",
            entity_ids=(entity.entity_id,),
            target=f"journal_import:{import_id}",
            payload={
                "sha256": digest,
                "rows": rows,
                "status": status,
                "journals": len(created),
                "issues": len(issues),
                "submit": submit,
            },
        ),
        request_id,
    )
    body_out: dict[str, Any] = {
        "import_id": str(import_id),
        "status": status,
        "sha256": digest,
        "rows": rows,
        "journals": created,
    }
    if issues:  # a problem document (RFC 9457): its status is the HTTP status, and the record says "rejected"
        body_out |= {
            "type": "urn:close:problem:validation-failed",
            "title": "The file was not imported",
            "status": 422,
            "detail": "Nothing in the file was imported. Fix the rows its issues name, then upload it again.",
            "issues": issues,
        }
        return 422, body_out
    return 201, body_out


def _record(
    tx: Connection,
    *,
    import_id: uuid.UUID,
    entity_id: str,
    digest: str,
    rows: int,
    journals: int,
    issues: list[dict[str, str]],
    by: str,
) -> None:
    status = "rejected" if issues else "created"
    params = {"id": import_id, "e": entity_id, "sha": digest, "rows": rows, "n": journals, "st": status,
              "issues": json.dumps(issues), "by": by}  # fmt: skip
    tx.execute(_RECORD, params)


def _create(
    tx: Connection,
    setup: Setup,
    parsed: list[Parsed],
    import_id: uuid.UUID,
    *,
    p: Principal,
    request_id: str | None,
    submit: bool,
    rates: Mapping[RateKey, Rate],
) -> list[dict[str, Any]]:
    """Each journal created, and submitted with ``submit``; every journal that can't be is named (at most
    ``MAX_REFUSALS``) before the import is refused. A submission checks everything before it writes, so the ones
    after a refusal are still tried."""
    created: list[dict[str, Any]] = []
    refusals: list[dict[str, str]] = []
    for item in parsed:
        row = workflow.create(
            tx, setup, item.draft, created_by=p.user_id, actor=p.user_id, request_id=request_id, source="import",
            import_id=import_id,
        )  # fmt: skip
        if submit:
            try:
                row = workflow.submit(tx, setup, row, p=p, request_id=request_id, rate=_rate(row, rates))
            except Problem as exc:
                refusals.append(_not_submitted(item, exc))
                continue
        created.append(
            {"journal_id": str(row["journal_id"]), "number": row["number"], "status": row["status"],
             "etag": store.etag(row)}
        )  # fmt: skip
    if refusals:
        more = len(refusals) - MAX_REFUSALS
        tail = [{"code": "not_submitted", "path": "/", "message": f"and {more} more journals can't be submitted"}]
        raise _Refused(refusals[:MAX_REFUSALS] + (tail if more > 0 else []))
    return created


def _rate(row: RowMapping, rates: Mapping[RateKey, Rate]) -> Rate | None:
    """A foreign-currency journal's rate, if it was published; None for one in its entity's own currency."""
    if row["currency"] == row["functional_currency"]:
        return None
    return rates.get(RateKey(row["currency"], row["functional_currency"], row["accounting_date"]))


def _not_submitted(item: Parsed, exc: Problem) -> dict[str, str]:
    """Why a journal of the file can't be submitted, at the row it starts on."""
    given = exc.extra.get("issues")
    listed = given if isinstance(given, list) else []
    details = [str(i["message"]) for i in listed if isinstance(i, dict) and "message" in i]
    why = "; ".join(details) or exc.detail or ""
    message = f"journal {item.key} can't be submitted: {exc.title}" + (f" ({why})" if why else "")
    return _issue(item.first_row, "", "not_submitted", message[:1000])


def load(conn: Connection, import_id: UUID) -> dict[str, Any] | None:
    row = (
        conn.execute(text("SELECT * FROM journal_imports WHERE import_id = :id"), {"id": import_id}).mappings().first()
    )
    if row is None:
        return None
    out = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in row.items()}
    out["import_id"] = str(row["import_id"])
    return out
