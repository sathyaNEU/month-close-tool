"""Tables already in Databricks, registered as data sources' inputs (Stage 15e-2, ADR-0038).

- **Registering** a table reads its columns from the workspace (:mod:`close_platform.query.tables`) before any
  transaction, then keeps them with its three-part name. Only a Delta table the app may read is taken, never one in the
  install's own catalog, and only one with a column the matching DSL reads. A data source naming the table is checked
  against these columns (:func:`dsl_columns`), and a run's snapshot carries them (:func:`snapshot_columns`).
- **Refreshing** reads the columns again, for a table whose columns changed; a version already checked against the old
  ones is checked again when it is next saved, and a run reads the columns as they are when it starts.
- **Removing** takes a table that no data source version still names, short of retired or rejected ones.
- Each step is audited (``matching.table.register``, ``.refresh``, ``.remove``), and changes need the row's ETag.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any, Final

from sqlalchemy import Connection, Engine, RowMapping, text

from close_app import audit
from close_app.errors import Problem
from close_app.guard import not_found
from close_contracts.binding import registered_columns, registered_type
from close_contracts.config.data_source import is_registered
from close_contracts.dsl.ast import DslType
from close_contracts.resolver import ResolverError
from close_platform.query.tables import TableLookup

MAX_TABLES: Final = 200  # registered tables an install keeps at most: a list, never paged

_ONE: Final = text("SELECT * FROM matching_tables WHERE table_name = :n")
_ONE_LOCKED: Final = text("SELECT * FROM matching_tables WHERE table_name = :n FOR UPDATE")
_SOME: Final = text("SELECT table_name, columns FROM matching_tables WHERE table_name = ANY (:n)")
_LIST: Final = text(  # the list carries each table's column count, never its columns
    "SELECT table_name, jsonb_array_length(columns) AS column_count, registered_by, registered_at, refreshed_by, "
    "refreshed_at, row_version FROM matching_tables ORDER BY table_name LIMIT :limit"
)
_TURN: Final = text("SELECT pg_advisory_xact_lock(hashtext('matching_tables'))")
_COUNT: Final = text("SELECT count(*) FROM matching_tables")
_INSERT: Final = text(
    "INSERT INTO matching_tables (table_name, columns, registered_by) VALUES (:n, CAST(:c AS jsonb), :by) "
    "ON CONFLICT (table_name) DO NOTHING RETURNING table_name"
)
_REFRESH: Final = text(
    "UPDATE matching_tables SET columns = CAST(:c AS jsonb), refreshed_by = :by, refreshed_at = clock_timestamp(), "
    "row_version = row_version + 1 WHERE table_name = :n"
)
_DELETE: Final = text("DELETE FROM matching_tables WHERE table_name = :n")
_NAMED_BY: Final = text(
    "SELECT config_id, version FROM config_versions WHERE kind = 'data_source' AND spec ->> 'landing_table' = :n "
    "AND status NOT IN ('retired', 'rejected') ORDER BY config_id, version LIMIT 10"
)


def target(name: str) -> str:
    return f"matching_table:{name}"


def etag(row: Mapping[Any, Any]) -> str:
    """The row's version and when it was registered: a table removed and registered again has a new one."""
    return f'"{row["row_version"]}.{int(row["registered_at"].timestamp() * 1_000_000)}"'


def summary(row: Mapping[Any, Any]) -> dict[str, Any]:
    """A registered table as the list shows it: its column count, not its columns (``_LIST`` reads no more)."""
    return {
        "table_name": row["table_name"],
        "column_count": row["column_count"],
        "registered_by": row["registered_by"],
        "registered_at": row["registered_at"].isoformat(),
        "refreshed_by": row["refreshed_by"],
        "refreshed_at": row["refreshed_at"].isoformat() if row["refreshed_at"] else None,
        "row_version": row["row_version"],
        "etag": etag(row),
    }


def plain(row: Mapping[Any, Any]) -> dict[str, Any]:
    """A registered table with its columns, each with the rule language's type where the rules read it."""
    columns = [
        {**c, "dsl_type": None if (found := registered_type(str(c["type"]))) is None else str(found)}
        for c in row["columns"]
    ]
    return summary({**row, "column_count": len(columns)}) | {"columns": columns}


def read_columns(lookup: TableLookup | None, name: str) -> list[dict[str, Any]]:
    """The table's columns from the workspace, outside any transaction: a 422 for a name that isn't a table one may
    register, or one with no column the DSL reads; a 404 when no Delta table by that name is one the app may read."""
    if lookup is None:
        raise Problem(
            503, "The read path isn't configured", "registering a table reads its columns", kind="unavailable"
        )
    try:
        found = lookup.columns(name)
    except (ResolverError, ValueError) as exc:
        raise Problem(422, "The table can't be registered", str(exc), kind="validation-failed") from None
    if found is None:
        raise Problem(404, "No Delta table by that name that the app may read", name, kind="not-found")
    columns = [c.plain() for c in found]
    if not registered_columns(columns):
        raise Problem(
            422, "The table can't be registered", f"no column of {name} is one the DSL reads", kind="validation-failed"
        )
    return columns


def one(conn: Connection, name: str, *, lock: bool = False) -> RowMapping:
    row = conn.execute(_ONE_LOCKED if lock else _ONE, {"n": name}).mappings().first()
    if row is None:
        raise not_found(target(name))
    return row


def listed(conn: Connection) -> list[RowMapping]:
    return list(conn.execute(_LIST, {"limit": MAX_TABLES}).mappings())


def _event(
    tx: Connection, actor: str, action: str, name: str, *, payload: dict[str, Any], request_id: str | None
) -> None:
    audit.append(tx, audit.Event(actor, action, entity_ids=(), target=target(name), payload=payload), request_id)


def register(
    tx: Connection, name: str, columns: list[dict[str, Any]], *, by: str, request_id: str | None
) -> RowMapping:
    tx.execute(_TURN)  # one registration at a time, so the count holds
    if int(tx.execute(_COUNT).scalar_one()) >= MAX_TABLES:
        raise Problem(409, "Too many registered tables", f"an install registers {MAX_TABLES} at most", kind="conflict")
    if tx.execute(_INSERT, {"n": name, "c": json.dumps(columns), "by": by}).first() is None:
        raise Problem(409, "The table is registered already", name, kind="conflict")
    _event(tx, by, "matching.table.register", name, payload={"columns": len(columns)}, request_id=request_id)
    return one(tx, name)


def refresh(
    tx: Connection, row: RowMapping, columns: list[dict[str, Any]], *, by: str, request_id: str | None
) -> RowMapping:
    name = str(row["table_name"])
    tx.execute(_REFRESH, {"n": name, "c": json.dumps(columns), "by": by})
    before = {c["name"] for c in row["columns"]}
    after = {c["name"] for c in columns}
    payload = {"added": sorted(after - before), "removed": sorted(before - after)}
    _event(tx, by, "matching.table.refresh", name, payload=payload, request_id=request_id)
    return one(tx, name)


def remove(tx: Connection, row: RowMapping, *, by: str, request_id: str | None) -> dict[str, Any]:
    name = str(row["table_name"])
    naming = [f"{r[0]} v{r[1]}" for r in tx.execute(_NAMED_BY, {"n": name})]
    if naming:
        raise Problem(409, "A data source still reads the table", ", ".join(naming), kind="conflict")
    tx.execute(_DELETE, {"n": name})
    _event(tx, by, "matching.table.remove", name, payload={}, request_id=request_id)
    return {"table_name": name, "removed": True}


def dsl_columns(engine: Engine, name: str) -> dict[str, DslType] | None:
    """A registered table's columns as a data source is checked against them; None when it isn't registered."""
    with engine.connect() as conn:
        row = conn.execute(_ONE, {"n": name}).mappings().first()
    return None if row is None else registered_columns(row["columns"])


def snapshot_columns(conn: Connection, specs: Iterable[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """The registered columns of each table the data sources read, for a run's snapshot: a 409 when one isn't
    registered (it was never, or no longer is), so no run starts that would be refused."""
    names = sorted({str(s.get("landing_table")) for s in specs if is_registered(str(s.get("landing_table", "")))})
    if not names:
        return {}
    found = {str(r["table_name"]): list(r["columns"]) for r in conn.execute(_SOME, {"n": names}).mappings()}
    missing = [n for n in names if n not in found]
    if missing:
        raise Problem(409, "A data source reads a table that isn't registered", ", ".join(missing), kind="conflict")
    return found
