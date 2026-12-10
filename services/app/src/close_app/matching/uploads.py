"""Files uploaded to data sources (Stage 15e-1, ADR-0037).

- **Checking a file** (:func:`read`) happens before any transaction: a workbook becomes CSV in the limited subprocess
  journal imports use (:mod:`close_app.journals.xlsx`), and the CSV is read one row at a time against the data
  source's file layout. The header names the columns (case and spaces aside; others are ignored, a required one
  missing refuses the file). Each row's values are checked by type: text as it is (500 characters at most), an amount
  as a decimal with an optional sign and thousands separators, a date as ``YYYY-MM-DD``, a whole number. A required
  value left empty, a value of the wrong type, or an identity key on an earlier line too rejects the row, with why.
  A file with no row accepted is refused (422), as is one over ``MAX_BYTES`` or ``MAX_ROWS``.
- **Recording it** (:func:`record`) keeps the upload, its accepted rows (their values in canonical text) and its
  rejects, and audits it (``matching.upload``). Then its ingest starts: the ``upload_ref`` job lands the rows in
  ``landing.matching_uploads`` under the lease of the source and entity. With another upload of them ingesting, it
  waits (``received``), and the reconcile sweep starts it once that one settles.
- **Settling** (:func:`reconcile`) records each finished ingest's outcome (``ingested``, ``refused`` or ``failed``,
  audited), then starts the waiting uploads; and, for an upload ingested, a run of each active match set that reads
  its source in its entity, unless one is in progress (that one's next run reads the rows).
"""

from __future__ import annotations

import csv
import io
import json
import re
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from sqlalchemy import Connection, Engine, RowMapping, text

from close_app import audit, paging
from close_app.errors import Problem
from close_app.guard import not_found
from close_contracts.config.data_source import DataSource, FileColumn
from close_platform.leases import LeaseBusyError

if TYPE_CHECKING:
    from close_platform.coordinator import RunCoordinator

JOB: Final = "upload_ref"
SETTLER: Final = "system:matching"
MAX_BYTES: Final = 10 * 1024 * 1024
MAX_ROWS: Final = 50_000
MAX_TEXT: Final = 500
REJECTS_SHOWN: Final = 20  # in a refusal's issues; every reject is kept with the upload
_AMOUNT: Final = re.compile(r"^[+-]?(\d{1,3}(,\d{3})+|\d+)(\.\d{1,12})?$")
_INTEGER: Final = re.compile(r"^[+-]?\d{1,18}$")
_DATE: Final = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FILE_NAME: Final = re.compile(r"[^\w .()-]")

_ACTIVE: Final = text(
    "SELECT version, spec FROM config_versions WHERE kind = 'data_source' AND config_id = :c AND status = 'active'"
)
_INSERT: Final = text(
    "INSERT INTO matching_uploads (upload_id, source_id, source_version, entity_id, file_name, file_sha256, "
    "file_bytes, rows_accepted, rows_rejected, status, uploaded_by) VALUES (:id, :s, :v, :e, :name, :sha, :bytes, "
    ":accepted, :rejected, 'received', :by)"
)
_ROW: Final = text(
    "INSERT INTO matching_upload_rows (upload_id, row_number, row_values) VALUES (:id, :n, CAST(:v AS jsonb))"
)
_REJECT: Final = text("INSERT INTO matching_upload_rejects (upload_id, row_number, reason) VALUES (:id, :n, :why)")
_ONE: Final = text("SELECT * FROM matching_uploads WHERE upload_id = :id")
_ONE_LOCKED: Final = text("SELECT * FROM matching_uploads WHERE upload_id = :id FOR UPDATE")
_INGESTING: Final = text(
    "UPDATE matching_uploads SET status = 'ingesting', run_id = :run, row_version = row_version + 1 "
    "WHERE upload_id = :id AND status = 'received'"
)
_BUSY: Final = text(
    "SELECT EXISTS (SELECT 1 FROM matching_uploads WHERE source_id = :s AND entity_id = :e AND status = 'ingesting')"
)
_FINISHED: Final = text(
    "SELECT u.upload_id, r.state, r.result, r.error FROM matching_uploads u JOIN runs r ON r.run_id = u.run_id "
    "WHERE u.status = 'ingesting' AND r.state IN ('succeeded', 'failed', 'cancelled', 'submit_failed') "
    "ORDER BY u.uploaded_at LIMIT 100"
)
_SETTLE: Final = text(
    "UPDATE matching_uploads SET status = :st, reason = :why, settled_at = clock_timestamp(), "
    "row_version = row_version + 1 WHERE upload_id = :id"
)
_WAITING: Final = text(  # the oldest upload waiting for each source and entity none of whose uploads is ingesting
    "SELECT DISTINCT ON (source_id, entity_id) upload_id FROM matching_uploads w WHERE status = 'received' "
    "AND NOT EXISTS (SELECT 1 FROM matching_uploads i WHERE i.source_id = w.source_id AND i.entity_id = w.entity_id "
    "AND i.status = 'ingesting') ORDER BY source_id, entity_id, uploaded_at, upload_id LIMIT 50"
)
_READERS: Final = text(  # the active match sets reading a source in an entity
    "SELECT config_id FROM config_versions WHERE kind = 'match_set' AND status = 'active' "
    "AND :e = ANY (entity_ids) AND EXISTS (SELECT 1 FROM jsonb_array_elements(spec -> 'sources') b "
    "WHERE b ->> 'source_id' = :s) ORDER BY config_id"
)
_REJECTS: Final = text(
    "SELECT row_number, reason FROM matching_upload_rejects WHERE upload_id = :id ORDER BY row_number"
)
_LIST: Final = (
    "SELECT * FROM matching_uploads WHERE entity_id = ANY (:e) AND (CAST(:s AS text) IS NULL OR source_id = :s)"
)
_AFTER: Final = (
    " AND (uploaded_at < CAST(:ct AS timestamptz) "
    "OR (uploaded_at = CAST(:ct AS timestamptz) AND upload_id > CAST(:ci AS uuid)))"
)


@dataclass
class Read:
    """A file as the data source's layout reads it: its accepted rows (line, values) and its rejects (line, why)."""

    accepted: list[tuple[int, dict[str, str | None]]] = field(default_factory=list)
    rejected: list[tuple[int, str]] = field(default_factory=list)


def _refuse(message: str, code: str = "invalid_file", issues: Sequence[dict[str, str]] | None = None) -> Problem:
    found = list(issues or [{"code": code, "path": "/", "message": message}])
    return Problem(422, "The file was not uploaded", message, kind="validation-failed", issues=found)


def _amount(raw: str) -> str | None:
    """An amount as canonical text (no thousands separators, no plus sign), or None when it isn't one."""
    if not _AMOUNT.fullmatch(raw):
        return None
    try:
        value = Decimal(raw.replace(",", "").lstrip("+"))
    except InvalidOperation:  # pragma: no cover - the pattern admits only decimals
        return None
    return format(value, "f")


def _date(raw: str) -> str | None:
    if not _DATE.fullmatch(raw):
        return None
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        return None


def value_of(column: FileColumn, raw: str) -> tuple[str | None, str | None]:
    """A cell's value as canonical text and the problem with it, if any: (None, None) for one left empty."""
    if raw == "":
        return None, (f"{column.header} is empty" if column.required else None)
    if column.type == "amount":
        found = _amount(raw)
        return found, (None if found is not None else f"{column.header} isn't an amount: {raw[:40]!r}")
    if column.type == "date":
        found = _date(raw)
        return found, (None if found is not None else f"{column.header} isn't a date as YYYY-MM-DD: {raw[:40]!r}")
    if column.type == "integer":
        ok = _INTEGER.fullmatch(raw) is not None
        return (str(int(raw)) if ok else None), (None if ok else f"{column.header} isn't a whole number: {raw[:40]!r}")
    if len(raw) > MAX_TEXT:
        return None, f"{column.header} is longer than {MAX_TEXT} characters"
    return raw, None


def _lines(data: bytes) -> Iterator[list[str]]:
    try:
        decoded = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _refuse("the file is not UTF-8 text") from None
    csv.field_size_limit(MAX_TEXT * 4)
    try:
        yield from csv.reader(io.StringIO(decoded, newline=""))
    except csv.Error as exc:
        raise _refuse(f"the file is not CSV: {exc}") from None


def read(source: DataSource, data: bytes) -> Read:
    """The file's rows as the source's layout reads them (CSV bytes: a workbook is converted before). A 422 for a
    file that can't be read, has no header the layout needs, is too large, or has no row accepted."""
    if len(data) > MAX_BYTES:
        raise _refuse(f"the file is larger than {MAX_BYTES} bytes", "too_large")
    lines = _lines(data)
    header = next(lines, None)
    if header is None:
        raise _refuse("the file is empty")
    at = {h.strip().casefold(): i for i, h in enumerate(header)}
    missing = [c.header for c in source.file_columns if c.required and c.header.strip().casefold() not in at]
    if missing:
        raise _refuse(f"the header has no column {', '.join(repr(m) for m in missing)}", "missing_column")
    where = {c.name: at.get(c.header.strip().casefold()) for c in source.file_columns}
    out = Read()
    seen: dict[tuple[str | None, ...], int] = {}
    for number, cells in enumerate(lines, start=2):
        if not any(cell.strip() for cell in cells):
            continue  # a blank line
        if len(out.accepted) + len(out.rejected) >= MAX_ROWS:
            raise _refuse(f"the file has more than {MAX_ROWS} rows", "too_large")
        values: dict[str, str | None] = {}
        problems: list[str] = []
        for column in source.file_columns:
            i = where[column.name]
            raw = cells[i].strip() if i is not None and i < len(cells) else ""
            value, problem = value_of(column, raw)
            values[column.name] = value
            if problem is not None:
                problems.append(problem)
        key = tuple(values[k] for k in source.identity_key)
        if not problems and any(v is None for v in key):
            problems.append("the identity key is incomplete")
        if not problems and key in seen:
            problems.append(f"the identity key is on line {seen[key]} too")
        if problems:
            out.rejected.append((number, "; ".join(problems)[:MAX_TEXT]))
        else:
            seen[key] = number
            out.accepted.append((number, values))
    if not out.accepted:
        issues = [{"code": "rejected", "path": f"/line/{n}", "message": why} for n, why in out.rejected[:REJECTS_SHOWN]]
        raise _refuse("no row of the file was accepted", issues=issues or None)
    return out


def file_name(name: str | None) -> str:
    """A file's name as it is kept: what was given, its odd characters replaced, 255 characters at most."""
    cleaned = _FILE_NAME.sub("_", (name or "upload").strip())[:255]
    return cleaned or "upload"


def active_source(conn: Connection, source_id: str) -> tuple[DataSource, int]:
    """The data source's active version, which must read uploads: a 404 or a 409 otherwise."""
    found = conn.execute(_ACTIVE, {"c": source_id}).mappings().first()
    if found is None:
        raise not_found(f"data_source:{source_id}")
    source = DataSource.model_validate(found["spec"])
    if source.kind != "upload":
        raise Problem(409, "The data source reads a table", f"{source_id} isn't one files are uploaded to",
                      kind="conflict")  # fmt: skip
    return source, int(found["version"])


def target(upload_id: UUID | str) -> str:
    return f"matching_upload:{upload_id}"


def plain(row: RowMapping) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, UUID):
            out[k] = str(v)
        else:
            out[k] = v
    return out


def record(
    tx: Connection,
    coordinator: RunCoordinator,
    *,
    source: DataSource,
    version: int,
    entity_id: str,
    name: str,
    sha256: str,
    size: int,
    found: Read,
    uploaded_by: str,
    request_id: str | None,
) -> RowMapping:
    """Keep the upload, its rows and rejects, audit it, and start its ingest (or leave it waiting for another)."""
    upload_id = uuid.uuid4()
    tx.execute(
        _INSERT,
        {
            "id": upload_id,
            "s": source.source_id,
            "v": version,
            "e": entity_id,
            "name": name,
            "sha": sha256,
            "bytes": size,
            "accepted": len(found.accepted),
            "rejected": len(found.rejected),
            "by": uploaded_by,
        },
    )
    rows = [{"id": upload_id, "n": n, "v": json.dumps(values, sort_keys=True)} for n, values in found.accepted]
    for start in range(0, len(rows), 1000):
        tx.execute(_ROW, rows[start : start + 1000])
    rejects = [{"id": upload_id, "n": n, "why": why} for n, why in found.rejected]
    for start in range(0, len(rejects), 1000):
        tx.execute(_REJECT, rejects[start : start + 1000])
    audit.append(
        tx,
        audit.Event(
            uploaded_by,
            "matching.upload",
            entity_ids=(entity_id,),
            target=target(upload_id),
            payload={
                "source_id": source.source_id,
                "source_version": version,
                "file_sha256": sha256,
                "accepted": len(found.accepted),
                "rejected": len(found.rejected),
            },
        ),
        request_id,
    )
    ingest(tx, coordinator, upload_id, requested_by=uploaded_by, request_id=request_id)
    return one(tx, upload_id)


def ingest(
    tx: Connection, coordinator: RunCoordinator, upload_id: UUID, *, requested_by: str, request_id: str | None
) -> bool:
    """Start the upload's ingest, unless another upload of its source and entity is ingesting. Whether it started."""
    row = tx.execute(_ONE_LOCKED, {"id": upload_id}).mappings().one()
    if row["status"] != "received":
        return False
    if tx.execute(_BUSY, {"s": row["source_id"], "e": row["entity_id"]}).scalar():
        return False
    run_id = uuid.uuid4()
    try:
        with tx.begin_nested():
            coordinator.start(
                tx,
                job_key=JOB,
                lease_resource=f"upload:{row['source_id']}.{row['entity_id']}",
                requested_by=requested_by,
                request_id=request_id,
                params={"upload_id": str(upload_id)},
                run_id=run_id,
            )
            tx.execute(_INGESTING, {"id": upload_id, "run": run_id})
    except LeaseBusyError:
        return False
    return True


def one(conn: Connection, upload_id: UUID) -> RowMapping:
    row = conn.execute(_ONE, {"id": upload_id}).mappings().first()
    if row is None:
        raise not_found(target(upload_id))
    return row


def rejects(conn: Connection, upload_id: UUID) -> list[tuple[int, str]]:
    return [(int(n), str(why)) for n, why in conn.execute(_REJECTS, {"id": upload_id})]


def page(
    conn: Connection,
    entities: Sequence[str],
    *,
    source_id: str | None,
    fp: str,
    limit: int,
    cursor: str | None,
) -> tuple[list[RowMapping], str | None]:
    """Uploads in the entities, the newest first, a page at a time."""
    at = paging.position(cursor, fp, t=str, i=str)
    bound: dict[str, Any] = {"e": list(entities), "s": source_id, "n": limit + 1}
    sql = _LIST
    if at is not None:
        sql, bound = sql + _AFTER, bound | {"ct": at["t"], "ci": at["i"]}
    rows = conn.execute(text(sql + " ORDER BY uploaded_at DESC, upload_id LIMIT :n"), bound).mappings().all()
    return paging.page(rows, limit, fp, lambda r: {"t": r["uploaded_at"].isoformat(), "i": str(r["upload_id"])})


def _settle(tx: Connection, row: RowMapping, state: str, result: dict[str, Any] | None, error: str | None) -> str:
    ok = state == "succeeded" and result is not None and not result.get("fenced")
    if ok and result is not None and "refused" in result:
        status, reason = "refused", str(result["refused"])[:2000]
    elif ok and result is not None and result.get("upload_id") != str(row["upload_id"]):
        status, reason = "failed", "the job reported another upload"
    elif ok and result is not None and result.get("rows") != row["rows_accepted"]:
        status, reason = "failed", f"the job wrote {result.get('rows')} rows of the {row['rows_accepted']} accepted"
    elif ok:
        status, reason = "ingested", None
    else:
        status, reason = "failed", (error or "the upload job did not report")[:2000]
    tx.execute(_SETTLE, {"id": row["upload_id"], "st": status, "why": reason})
    audit.append(
        tx,
        audit.Event(
            SETTLER,
            f"matching.upload.{status}",
            entity_ids=(str(row["entity_id"]),),
            target=target(row["upload_id"]),
            payload={"source_id": row["source_id"], "rows": row["rows_accepted"], "reason": reason},
        ),
        None,
    )
    return status


def reconcile(engine: Engine, coordinator: RunCoordinator) -> int:
    """Settle each finished ingest, start a matching run where an upload landed, then start the waiting uploads.
    Returns how many ingests were settled."""
    from close_app.matching import runs

    with engine.connect() as conn:
        finished = [dict(r) for r in conn.execute(_FINISHED).mappings()]
    settled = 0
    for f in finished:
        with engine.begin() as tx:
            row = tx.execute(_ONE_LOCKED, {"id": f["upload_id"]}).mappings().first()
            if row is None or row["status"] != "ingesting":
                continue  # another instance settled it
            result = dict(f["result"]) if f["result"] is not None else None
            status = _settle(tx, row, str(f["state"]), result, f["error"])
            settled += 1
        if status == "ingested":
            _match(engine, coordinator, str(row["source_id"]), str(row["entity_id"]), runs)
    with engine.connect() as conn:
        waiting = [r[0] for r in conn.execute(_WAITING)]
    for upload_id in waiting:
        with engine.begin() as tx:
            ingest(tx, coordinator, upload_id, requested_by=SETTLER, request_id=None)
    return settled


def _match(engine: Engine, coordinator: RunCoordinator, source_id: str, entity_id: str, runs: Any) -> None:
    """A run of each active match set that reads the source in the entity, unless one is in progress."""
    with engine.connect() as conn:
        readers = [str(r[0]) for r in conn.execute(_READERS, {"s": source_id, "e": entity_id})]
    for match_set_id in readers:
        try:
            with engine.begin() as tx:
                if runs.in_progress(tx, match_set_id, entity_id):
                    continue
                runs.start(tx, coordinator, match_set_id, entity_id, requested_by=SETTLER, request_id=None,
                           because=f"rows of {source_id} were uploaded")  # fmt: skip
        except Problem:  # it can't run now (say, an intercompany set): its next run reads the rows
            continue
