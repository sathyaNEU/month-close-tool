"""The read path on a Databricks SQL warehouse (Stage 10c, ADR-0021).

A Databricks App has no Spark Connect server, so on Databricks the query engine's plans run on a SQL warehouse, as
the parameterised SQL :mod:`close_platform.query.sql` already renders, through the Databricks SDK's Statement
Execution API. Nothing here writes SQL from a caller's value: the renderer binds every one as a named marker, and
each marker goes to the warehouse as a typed parameter (``INT`` or ``BIGINT``, ``STRING`` or ``DATE``).

- **Typed rows.** The API returns every value as a string. Each column is converted by the result's own schema, and
  a type this module doesn't know fails the query rather than pass a string through.
- **Versions.** ``DESCRIBE HISTORY`` on the table's Unity Catalog name gives the version a paging session is pinned
  to, and each page reads ``VERSION AS OF`` it, as on Spark Connect.
- **Limits.** At most ``concurrency`` statements run at a time from one app instance. A statement that outlasts the
  timeout is cancelled by the warehouse (``on_wait_timeout=CANCEL``): :class:`QueryTimeoutError`, a 504. No free
  slot within the timeout is :class:`QueryBusyError`, and a warehouse that can't be reached
  :class:`QueryUnavailableError`, each a 503 to retry.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Final

from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import DeadlineExceeded, ResourceExhausted, TemporarilyUnavailable, TooManyRequests
from databricks.sdk.errors.base import DatabricksError

from close_contracts.fx import Rate, RateKey, check_keys, latest
from close_contracts.query import QueryableTable, Row
from close_contracts.queryable import QUERYABLE
from close_contracts.resolver import TableResolver, registered_parts
from close_contracts.tables import LogicalTable, Tables
from close_platform.query.calendars import EntityCalendar, check_range
from close_platform.query.engine import (
    QueryBusyError,
    QueryPlan,
    QueryTimeoutError,
    QueryUnavailableError,
    TableMissingError,
)
from close_platform.query.history import HISTORY_COLUMNS
from close_platform.query.rates import COLUMNS as RATE_COLUMNS
from close_platform.query.sql import render
from close_platform.query.tables import TableColumn, checked
from close_platform.query.vault import MAX_FOUND, Revealed, check_scope, check_search, check_tokens, found_rows
from close_platform.query.writers import Commit, commit_of

Param = str | int | date
MISSING_MARKERS: Final = ("TABLE_OR_VIEW_NOT_FOUND", "DELTA_MISSING_DELTA_TABLE", "is not a Delta table")
WAIT_MIN_S: Final = 5  # the API's wait_timeout is 5 to 50 seconds
WAIT_MAX_S: Final = 50
TRANSIENT: Final = (TooManyRequests, TemporarilyUnavailable, ResourceExhausted, DeadlineExceeded)  # a 503 to retry
JOB: Final = frozenset({"job"})  # DESCRIBE HISTORY's struct of the job that committed


class StatementError(RuntimeError):
    """The warehouse refused or failed a statement (its message, never a caller's value, is kept)."""


def _timestamp(text: str) -> datetime:
    return datetime.fromisoformat(text)  # ISO 8601; a trailing Z is UTC (Python 3.11+)


CONVERTERS: Final[Mapping[str, Callable[[str], Any]]] = {
    "LONG": int,
    "INT": int,
    "SHORT": int,
    "BYTE": int,
    "STRING": str,
    "CHAR": str,
    "DECIMAL": Decimal,
    "DATE": date.fromisoformat,
    "TIMESTAMP": _timestamp,
    "BOOLEAN": lambda text: {"true": True, "false": False}[text],
}
"""The column types the read path's tables use. FLOAT, DOUBLE, maps, arrays, structs and binaries are none of
them, so they fail a query rather than come back as strings or inexact numbers."""


INT_RANGE: Final = range(-(2**31), 2**31)


def parameter(name: str, value: Param) -> Any:
    """A named statement parameter, typed: an int is an INT when it fits one and a BIGINT otherwise, a date a DATE,
    a str a STRING. ``LIMIT`` takes only an INT (the page size, at most 1,001, always fits), and a BIGINT column
    compares with either."""
    from databricks.sdk.service.sql import StatementParameterListItem

    if isinstance(value, bool):  # an int subclass, and no read path value is one
        raise TypeError(f"parameter {name}: a bool is not a read path value")
    if isinstance(value, int):
        return StatementParameterListItem(name=name, value=str(value), type="INT" if value in INT_RANGE else "BIGINT")
    if isinstance(value, date):
        return StatementParameterListItem(name=name, value=value.isoformat(), type="DATE")
    return StatementParameterListItem(name=name, value=value, type="STRING")


def _struct(text: str) -> dict[str, Any]:
    """A STRUCT value, which JSON_ARRAY gives as a JSON object's text."""
    try:
        found = json.loads(text)
    except ValueError as exc:
        raise StatementError("a struct column's value isn't a JSON object") from exc
    if not isinstance(found, dict):
        raise StatementError("a struct column's value isn't a JSON object")
    return found


def convert(types: Sequence[str], names: Sequence[str], data: Iterable[Sequence[str | None]], keep: set[str] | None,
            structs: frozenset[str] = frozenset()) -> list[dict[str, Any]]:  # fmt: skip
    """JSON_ARRAY rows as dicts of typed values, by the result's column types; ``keep`` limits the columns read, and
    ``structs`` names the STRUCT columns a caller reads, as dicts (the writer check's ``job``; no read path table has
    one)."""
    wanted = [(i, n, t) for i, (n, t) in enumerate(zip(names, types, strict=True)) if keep is None or n in keep]
    converters: dict[str, Callable[[str], Any]] = {}
    for _, name, kind in wanted:
        if kind == "STRUCT" and name in structs:
            converters[name] = _struct
        elif kind in CONVERTERS:
            converters[name] = CONVERTERS[kind]
        else:
            raise StatementError(f"column {name} has type {kind}, which the read path doesn't read")
    return [
        {name: None if row[i] is None else converters[name](row[i]) for i, name, _ in wanted}  # type: ignore[arg-type]
        for row in data
    ]


class Warehouse:
    """One SQL warehouse, through the Statement Execution API. ``client`` may be a factory, as for the Jobs API: the
    app then starts while the workspace is unreachable, and builds the client on first use."""

    def __init__(
        self,
        client: WorkspaceClient | Callable[[], WorkspaceClient],
        warehouse_id: str,
        *,
        concurrency: int = 4,
        timeout_s: float = 30.0,
        slot_wait_s: float | None = None,
    ) -> None:
        if not warehouse_id or not warehouse_id.isalnum():
            raise ValueError("a SQL warehouse id is letters and digits")
        self._client = client if isinstance(client, WorkspaceClient) else None
        self._factory = None if isinstance(client, WorkspaceClient) else client
        self._lock = threading.Lock()
        self.warehouse_id = warehouse_id
        self._slots = threading.BoundedSemaphore(concurrency)
        self._slot_wait_s = timeout_s if slot_wait_s is None else slot_wait_s  # Stage 12a: a short wait, then busy
        self._timeout_s = timeout_s

    @property
    def client(self) -> WorkspaceClient:
        if self._client is None:
            with self._lock:
                if self._client is None and self._factory is not None:
                    self._client = self._factory()
        if self._client is None:
            raise QueryUnavailableError("no Databricks client")
        return self._client

    def rows(
        self,
        text: str,
        params: Mapping[str, Param],
        *,
        keep: set[str] | None = None,
        structs: frozenset[str] = frozenset(),
    ) -> list[dict[str, Any]]:
        """Run one statement and return its rows, typed. ``keep`` names the only columns to read (DESCRIBE HISTORY
        has map columns this module doesn't convert), and ``structs`` the STRUCT columns read as dicts."""
        if not self._slots.acquire(timeout=self._slot_wait_s):
            raise QueryBusyError("every SQL warehouse slot is taken")
        try:
            return self._run(text, params, keep, structs)
        finally:
            self._slots.release()

    def _run(
        self, text: str, params: Mapping[str, Param], keep: set[str] | None, structs: frozenset[str]
    ) -> list[dict[str, Any]]:
        from databricks.sdk.service.sql import Disposition, ExecuteStatementRequestOnWaitTimeout, Format, StatementState

        wait = min(max(round(self._timeout_s), WAIT_MIN_S), WAIT_MAX_S)
        try:
            api = self.client.statement_execution
            response = api.execute_statement(
                statement=text,
                warehouse_id=self.warehouse_id,
                parameters=[parameter(name, value) for name, value in params.items()],
                wait_timeout=f"{wait}s",
                on_wait_timeout=ExecuteStatementRequestOnWaitTimeout.CANCEL,
                format=Format.JSON_ARRAY,
                disposition=Disposition.INLINE,
            )
        except TRANSIENT as exc:  # throttled, starting or overloaded
            raise QueryUnavailableError(f"the SQL warehouse can't answer now: {type(exc).__name__}") from exc
        except DatabricksError:
            raise  # no permission, no such warehouse: a fault to fix, not to retry
        except OSError as exc:  # the network: the HTTP client's errors are OSErrors
            raise QueryUnavailableError(f"the SQL warehouse can't be reached: {type(exc).__name__}") from exc
        state = response.status.state if response.status else None
        if state in {StatementState.CANCELED, StatementState.CLOSED, StatementState.PENDING, StatementState.RUNNING}:
            raise QueryTimeoutError(f"the statement didn't finish within {wait} s")
        if state != StatementState.SUCCEEDED:
            message = response.status.error.message if response.status and response.status.error else str(state)
            if any(marker in (message or "") for marker in MISSING_MARKERS):
                raise TableMissingError(message)
            raise StatementError(f"the SQL warehouse refused the statement: {message}")
        manifest = response.manifest
        columns = manifest.schema.columns if manifest and manifest.schema and manifest.schema.columns else []
        names = [str(c.name) for c in columns]
        types = [c.type_name.value if c.type_name else "NULL" for c in columns]
        data: list[Sequence[str | None]] = list(response.result.data_array or []) if response.result else []
        chunk = response.result.next_chunk_index if response.result else None
        while chunk is not None:  # a large result comes in chunks
            more = api.get_statement_result_chunk_n(response.statement_id or "", chunk)
            data += list(more.data_array or [])
            chunk = more.next_chunk_index
        return convert(types, names, data, keep, structs)


def history_version(warehouse: Warehouse, identifier: str) -> int:
    """A Delta table's latest version, from ``DESCRIBE HISTORY`` on its Unity Catalog name (a resolver's)."""
    found = warehouse.rows(f"DESCRIBE HISTORY {identifier} LIMIT 1", {}, keep={"version"})
    if not found:
        raise TableMissingError(identifier)
    return int(found[0]["version"])


class WarehouseBackend:
    """The query engine's backend on a SQL warehouse: the rendered plan, with every caller value a parameter."""

    def __init__(self, warehouse: Warehouse, resolver: TableResolver) -> None:
        self._warehouse = warehouse
        self._resolver = resolver

    def current_version(self, table: QueryableTable) -> int | None:
        return history_version(self._warehouse, self._resolver.table(table.table))

    def fetch(self, plan: QueryPlan) -> list[Row]:
        rendered = render(plan, self._resolver.table(plan.table.table))
        rows: list[Row] = self._warehouse.rows(rendered.text, rendered.params)
        return rows


class WarehouseHistory:
    """The writer check's history reader (``close_platform.query.writers``) on a SQL warehouse: ``DESCRIBE HISTORY``
    on the table's Unity Catalog name, its newest commits first. The app reads it with SELECT on each table it checks,
    and reads nothing else of them (Stage 11a)."""

    def __init__(self, warehouse: Warehouse, resolver: TableResolver) -> None:
        self._warehouse = warehouse
        self._resolver = resolver

    def newest(self, table: LogicalTable, limit: int) -> list[Commit] | None:
        identifier = self._resolver.table(table)
        try:  # only a resolver's identifier and an integer are text
            found = self._warehouse.rows(
                f"DESCRIBE HISTORY {identifier} LIMIT {int(limit)}", {}, keep=set(HISTORY_COLUMNS), structs=JOB
            )
        except TableMissingError:
            return None
        return sorted((commit_of(table, row) for row in found), key=lambda c: c.version, reverse=True)


READ_TABLES: Final = (
    *sorted((t.table for t in QUERYABLE.values()), key=lambda t: t.key),
    Tables.REF_FX_RATES,
    Tables.REF_CALENDARS,
    Tables.REF_ENTITIES,
    Tables.PII_VAULT,
)
"""Every table the app reads on Databricks: the query engine's, and those of the rate, calendar and vault lookups. The
app gets SELECT on each, as a resource, and nothing else in the catalog (Stage 10c). It reads the vault only for
``pii.read``, which it checks and audits (Stage 11d)."""
RATE_KEYS_TYPE: Final = "ARRAY<STRUCT<from_currency: STRING, to_currency: STRING, rate_date: DATE, rate_type: STRING>>"


class WarehouseRates:
    """The FX rate lookup (``close_platform.query.rates``) on a SQL warehouse: one fixed statement at one pinned
    version of ``ref.fx_rates``. The typed keys go in as one JSON parameter, joined in SQL, so the statement's text
    never depends on them and its parameters stay one, however many keys."""

    def __init__(self, warehouse: Warehouse, resolver: TableResolver) -> None:
        self._warehouse = warehouse
        self._resolver = resolver

    def rates(self, keys: Iterable[RateKey]) -> dict[RateKey, Rate]:
        wanted = check_keys(keys)
        if not wanted:
            return {}
        identifier = self._resolver.table(Tables.REF_FX_RATES)
        try:
            version = history_version(self._warehouse, identifier)
        except TableMissingError:
            return {}
        payload = json.dumps(
            [
                {"from_currency": k.from_currency, "to_currency": k.to_currency, "rate_date": k.on.isoformat(),
                 "rate_type": k.rate_type}
                for k in sorted(wanted)
            ]
        )  # fmt: skip
        # Only module constants, a resolver's identifier and an integer version are text; the keys are a parameter.
        columns = ", ".join(f"r.`{c}`" for c in RATE_COLUMNS)
        text = (
            f"WITH wanted AS (SELECT inline(from_json(:keys, '{RATE_KEYS_TYPE}'))) "  # noqa: S608  # nosec B608
            f"SELECT {columns} FROM {identifier} VERSION AS OF {int(version)} AS r JOIN wanted AS w "
            "ON r.`from_currency` = w.from_currency AND r.`to_currency` = w.to_currency "
            "AND r.`rate_date` = w.rate_date AND r.`rate_type` = w.rate_type"
        )
        return latest(self._warehouse.rows(text, {"keys": payload}), wanted, version)


class WarehouseCalendars:
    """The business-calendar lookup (``close_platform.query.calendars``) on a SQL warehouse: the entity's calendar
    code, then that calendar's days in the range, each table read at one pinned version."""

    def __init__(self, warehouse: Warehouse, resolver: TableResolver) -> None:
        self._warehouse = warehouse
        self._resolver = resolver

    def calendar(self, entity_id: str, start: date, end: date) -> EntityCalendar | None:
        check_range(entity_id, start, end)
        entities = self._resolver.table(Tables.REF_ENTITIES)
        calendars = self._resolver.table(Tables.REF_CALENDARS)
        try:
            at_entities = history_version(self._warehouse, entities)
            version = history_version(self._warehouse, calendars)
        except TableMissingError:
            return None
        # Only a resolver's identifiers and integer versions are text; every value is a bound parameter.
        codes = self._warehouse.rows(
            f"SELECT `calendar_code` FROM {entities} VERSION AS OF {int(at_entities)} WHERE `entity_id` = :entity",  # noqa: S608
            {"entity": entity_id},
        )
        found = sorted({str(r["calendar_code"]) for r in codes if r["calendar_code"]})
        if len(found) != 1:
            return None  # no row, or rows that disagree: either way, no calendar to trust
        rows = self._warehouse.rows(
            f"SELECT `day`, `is_business_day` FROM {calendars} VERSION AS OF {int(version)} "  # noqa: S608
            "WHERE `calendar_code` = :code AND `day` BETWEEN :start AND :end",
            {"code": found[0], "start": start, "end": end},
        )
        return EntityCalendar(found[0], {r["day"]: bool(r["is_business_day"]) for r in rows}, version)


class WarehouseVault:
    """The vault lookup (``close_platform.query.vault``) on a SQL warehouse, at the current version always (an erased
    value must be gone from the next read). Tokens, scope and the searched value are parameters, never text."""

    def __init__(self, warehouse: Warehouse, resolver: TableResolver) -> None:
        self._warehouse = warehouse
        self._resolver = resolver

    def _read(self, where: str, params: Mapping[str, Param], limit: int) -> list[Revealed]:
        identifier = self._resolver.table(Tables.PII_VAULT)
        # Only a resolver's identifier, module constants and an integer limit are text.
        text = (
            f"SELECT v.`token`, v.`source_column`, v.`value` FROM {identifier} AS v "  # noqa: S608  # nosec B608
            f"WHERE v.`scope` = :scope AND {where} ORDER BY v.`token` LIMIT {int(limit)}"
        )
        try:
            return found_rows(self._warehouse.rows(text, params))
        except TableMissingError:
            return []

    def reveal(self, scope: str, tokens: Sequence[str]) -> list[Revealed]:
        wanted, at = check_tokens(tokens), check_scope(scope)
        if not wanted:
            return []
        where = "array_contains(from_json(:tokens, 'ARRAY<STRING>'), v.`token`)"
        return self._read(where, {"scope": at, "tokens": json.dumps(wanted)}, len(wanted))

    def search(self, scope: str, value: str) -> list[Revealed]:
        at, needle = check_scope(scope), check_search(value)
        return self._read("contains(v.`value`, :needle)", {"scope": at, "needle": needle}, MAX_FOUND)


class WarehouseTables:
    """The column lookup (``close_platform.query.tables``) on a SQL warehouse (Stage 15e-2): the information schema's
    columns of a registered table, which show the app's service principal only what it may read, and only for a
    Delta table, whose version a run pins."""

    def __init__(self, warehouse: Warehouse, resolver: TableResolver) -> None:
        self._warehouse = warehouse
        self._resolver = resolver

    def columns(self, name: str) -> list[TableColumn] | None:
        self._resolver.registered(name)  # a three-part name outside the install's own catalog, or a refusal
        catalog, schema, table = registered_parts(name)
        where = {"catalog": catalog, "schema": schema, "table": table}
        formats = self._warehouse.rows(
            "SELECT `data_source_format` FROM system.information_schema.tables "
            "WHERE `table_catalog` = :catalog AND `table_schema` = :schema AND `table_name` = :table",
            where,
        )
        if [str(r["data_source_format"] or "").upper() for r in formats] != ["DELTA"]:
            return None  # none the app may read, or one that isn't Delta
        rows = self._warehouse.rows(
            "SELECT `column_name`, `full_data_type`, `is_nullable` FROM system.information_schema.columns "
            "WHERE `table_catalog` = :catalog AND `table_schema` = :schema AND `table_name` = :table "
            "ORDER BY `ordinal_position`",
            where,
        )
        return checked(
            [
                TableColumn(str(r["column_name"]), str(r["full_data_type"]).lower(), str(r["is_nullable"]) == "YES")
                for r in rows
            ]
        )
