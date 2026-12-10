"""The narrow lookup of a registered table's columns (Stage 15e-2): a table already in Databricks, by its three-part
name, in; its columns out, as the workspace types them, or None when the app can't read it as a Delta table.

It is not a query spec: it reads a table's schema, never its rows. An administrator registers a table with it, and
its columns are what a data source reading the table is checked against.

- **On the stack,** which has no metastore, a registered table is a Delta table in the lake under
  ``external/<catalog>/<schema>/<table>`` (``PathTableResolver.registered_location``), read through the read path's
  session pool.
- **On Databricks** it is read through the SQL warehouse's information schema (``warehouse.WarehouseTables``), which
  shows the app's service principal only what it may read; a table that isn't Delta is refused, as a run pins its
  version.
- **Never the install's own:** the resolver refuses a name in the install's catalog, so no platform table, the vault
  included, can become a data source's input.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, Protocol

from close_contracts.resolver import PathTableResolver, TableResolver
from close_platform.query.history import is_missing

MAX_COLUMNS: Final = 500  # a registered table offers this many columns at most
SessionRunner = Callable[[Callable[[Any], Any]], Any]  # as the query engine's; pyspark is imported only when used


@dataclass(frozen=True)
class TableColumn:
    name: str
    type: str  # as the workspace names it, lower case: "string", "decimal(18,2)", "date"
    nullable: bool

    def plain(self) -> dict[str, Any]:
        return {"name": self.name, "type": self.type, "nullable": self.nullable}


class TableLookup(Protocol):
    def columns(self, name: str) -> list[TableColumn] | None:
        """The registered table's columns, in order; None when there is no Delta table by that name the app reads."""
        ...


def checked(found: list[TableColumn]) -> list[TableColumn]:
    if len(found) > MAX_COLUMNS:
        raise ValueError(f"the table has {len(found)} columns, more than the {MAX_COLUMNS} a registered table may have")
    return found


class DataFrameTables:
    """The column lookup over Spark Connect (the app on the stack) or a local session (tests)."""

    def __init__(self, run: SessionRunner, resolver: TableResolver) -> None:
        self._run = run
        self._resolver = resolver

    def columns(self, name: str) -> list[TableColumn] | None:
        identifier = self._resolver.registered(name)  # a three-part name outside the own catalog, or a refusal
        location = self._resolver.registered_location(name) if isinstance(self._resolver, PathTableResolver) else None

        def work(session: Any) -> list[TableColumn] | None:
            reader = session.read.format("delta")
            try:
                schema = (reader.load(location) if location is not None else reader.table(identifier)).schema
            except Exception as exc:  # pyspark's exceptions differ between classic and Connect
                if is_missing(exc):
                    return None
                raise
            return checked([TableColumn(f.name, f.dataType.simpleString().lower(), bool(f.nullable)) for f in schema])

        found: list[TableColumn] | None = self._run(work)
        return found
