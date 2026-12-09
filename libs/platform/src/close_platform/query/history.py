"""The read path's only SQL: ``DESCRIBE HISTORY``, for a Delta table's latest version and its newest commits.

There is no DataFrame API for it over Spark Connect (``DeltaTable`` needs the JVM), so this module is
the second allow-listed ``spark.sql`` gateway (lint rule SB011). The identifier comes from a
TableResolver, which only renders validated logical tables, and nothing else is interpolated but an integer.
"""

from __future__ import annotations

from typing import Any, Final

from close_contracts.resolver import TableResolver
from close_contracts.tables import LogicalTable

_MISSING_MARKERS = ("DELTA_MISSING_DELTA_TABLE", "PATH_NOT_FOUND", "TABLE_OR_VIEW_NOT_FOUND", "is not a Delta table")


class MissingTableError(LookupError):
    pass


def is_missing(exc: Exception) -> bool:
    """Whether a read failed because its table isn't there (pyspark's exceptions differ between classic and Connect)."""
    return any(marker in str(exc) for marker in _MISSING_MARKERS)


def latest_version(session: Any, resolver: TableResolver, table: LogicalTable) -> int:
    identifier = resolver.table(table)
    try:
        arrow = session.sql(f"DESCRIBE HISTORY {identifier} LIMIT 1").select("version").toArrow()
    except Exception as exc:  # pyspark raises AnalysisException subclasses that differ between classic and Connect
        if is_missing(exc):
            raise MissingTableError(table.key) from exc
        raise
    versions = arrow.column("version").to_pylist()
    if not versions:
        raise MissingTableError(table.key)
    return int(versions[0])


HISTORY_COLUMNS: Final = ("version", "timestamp", "operation", "userName", "userMetadata", "job")


def describe_history(session: Any, resolver: TableResolver, table: LogicalTable, limit: int) -> list[dict[str, Any]]:
    """A table's newest ``limit`` commits as rows of :data:`HISTORY_COLUMNS` (the writer check, Stage 11a)."""
    identifier = resolver.table(table)
    try:
        arrow = session.sql(f"DESCRIBE HISTORY {identifier} LIMIT {int(limit)}").select(*HISTORY_COLUMNS).toArrow()
    except Exception as exc:  # as latest_version's
        if is_missing(exc):
            raise MissingTableError(table.key) from exc
        raise
    rows: list[dict[str, Any]] = arrow.to_pylist()
    return rows
