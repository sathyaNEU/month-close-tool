"""Who wrote the engine's tables: the writer check (Stage 11a, ADR-0024).

Only the engine's jobs write the match and ledger tables (``close_contracts.table_schemas.ENGINE_WRITTEN``). Delta keeps
every commit in a table's history (for 400 days on these tables, migration V010), and this module reads that history
over a window and judges each commit:

- **On Databricks the platform records who committed** (``userName``). A commit is the jobs' when that is the jobs'
  identity: the install's service principal, or on the dev workspace the deploying user (``CLOSE_JOBS_IDENTITY``).
- **Locally Delta records no user.** The jobs service alone holds the lake's writer key, and every commit the engine
  makes carries its run's metadata (``userMetadata``: run id, attempt, fencing token, engine version). Without an
  identity to check against, a commit is the jobs' when it carries that metadata.
- **Maintenance that changes no data** (``OPTIMIZE``, ``VACUUM START``, ``VACUUM END``) passes whoever ran it, and
  is listed: Databricks' predictive optimization runs it as its own identity.

Anything else is an exception. A table whose history no longer reaches back to the window's start, or holds more
commits in the window than the check reads, is incomplete: the check can't vouch for what it can't read, so it fails.

The history comes from ``DESCRIBE HISTORY ... LIMIT n``, newest first, through any :class:`HistoryReader`: Spark
Connect locally (:class:`DataFrameHistory`), a SQL warehouse on Databricks (``warehouse.WarehouseHistory``), or rows
in memory for tests (:class:`ReferenceHistory`).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from close_contracts.resolver import TableResolver
from close_contracts.table_schemas import ENGINE_WRITTEN
from close_contracts.tables import LogicalTable
from close_platform.query.history import MissingTableError, describe_history

MAINTENANCE: Final = frozenset({"OPTIMIZE", "VACUUM START", "VACUUM END"})
"""Operations that rewrite or remove files without changing the table's data (``dataChange`` false)."""
PAGES: Final = (1_000, 20_000)
"""How many of a table's newest commits a check reads: the first page, and once more with the second if the window
holds more. A window with more commits than the second is incomplete."""
SHOWN: Final = 50  # the exceptions a summary lists by table and version; the pack lists every commit


@dataclass(frozen=True)
class Commit:
    """One commit in a Delta table's history, as ``DESCRIBE HISTORY`` gives it."""

    table: str  # the logical table's key, ledger.journal_lines
    version: int
    at: datetime  # UTC
    operation: str
    user_name: str | None = None  # who committed, where the platform records it (Databricks)
    metadata: str | None = None  # the commit's userMetadata, as recorded
    job_run: str | None = None  # the job run that committed, where the platform records it


@dataclass(frozen=True)
class Verdict:
    commit: Commit
    by: str  # who committed, as far as the history says: a user name, or the engine run its metadata names
    allowed: bool
    why: str


@dataclass(frozen=True)
class TableResult:
    table: str
    verdicts: tuple[Verdict, ...]  # the commits in the window, oldest first
    complete: bool  # the history read covers the whole window
    reason: str = ""  # why it isn't complete

    @property
    def exceptions(self) -> tuple[Verdict, ...]:
        return tuple(v for v in self.verdicts if not v.allowed)


@dataclass(frozen=True)
class WriterCheck:
    since: datetime
    until: datetime
    identity: str | None  # the jobs' identity commits were checked against; None: the engine's run metadata
    tables: tuple[TableResult, ...] = field(default_factory=tuple)

    @property
    def exceptions(self) -> tuple[Verdict, ...]:
        return tuple(v for t in self.tables for v in t.exceptions)

    @property
    def incomplete(self) -> tuple[TableResult, ...]:
        return tuple(t for t in self.tables if not t.complete)

    @property
    def passed(self) -> bool:
        return not self.exceptions and not self.incomplete

    def summary(self) -> dict[str, Any]:
        """The check as JSON: what it read, what it found, and the first exceptions by table and version."""
        return {
            "passed": self.passed,
            "since": self.since.isoformat(),
            "until": self.until.isoformat(),
            "checked_against": self.identity if self.identity is not None else "the engine's run metadata",
            "tables": len(self.tables),
            "commits": sum(len(t.verdicts) for t in self.tables),
            "maintenance": sum(1 for t in self.tables for v in t.verdicts if v.why == MAINTENANCE_WHY),
            "exceptions": [_listed(v) for v in self.exceptions[:SHOWN]],
            "exception_count": len(self.exceptions),
            "incomplete": [{"table": t.table, "reason": t.reason} for t in self.incomplete],
        }

    def rows(self) -> list[tuple[Any, ...]]:
        """Every commit in the window, one row each, for the evidence pack (:data:`ROW_COLUMNS`)."""
        return [
            (v.commit.table, v.commit.version, v.commit.at, v.commit.operation, v.by, v.commit.job_run,
             v.commit.metadata, v.allowed, v.why)
            for t in self.tables
            for v in t.verdicts
        ]  # fmt: skip


def _listed(v: Verdict) -> dict[str, Any]:
    c = v.commit
    return {"table": c.table, "version": c.version, "at": c.at.isoformat(), "operation": c.operation, "by": v.by,
            "why": v.why}  # fmt: skip


ROW_COLUMNS: Final = (
    "table", "version", "committed_at", "operation", "committed_by", "job_run", "commit_metadata", "allowed", "why"
)  # fmt: skip
JOBS_WHY: Final = "the jobs' identity"
RUN_WHY: Final = "an engine run's commit"
MAINTENANCE_WHY: Final = "maintenance: no data changed"
OTHER_WHY: Final = "not the jobs' identity"
UNNAMED_WHY: Final = "names no engine run"


class HistoryReader(Protocol):
    def newest(self, table: LogicalTable, limit: int) -> list[Commit] | None:
        """The table's newest ``limit`` commits, newest first; None if there is no such table."""
        ...


def engine_run(metadata: str | None) -> str | None:
    """The run an engine commit's ``userMetadata`` names (``RunContext.commit_metadata``), or None if it names none."""
    if not metadata:
        return None
    try:
        found = json.loads(metadata)
    except ValueError:
        return None
    if not isinstance(found, dict):
        return None
    run, attempt, token, version = (found.get(k) for k in ("run_id", "attempt", "fencing_token", "engine_version"))
    if isinstance(run, str) and run and isinstance(version, str) and type(attempt) is int and type(token) is int:
        return run
    return None


def judge(commit: Commit, identity: str | None) -> Verdict:
    """Whether the jobs made ``commit``: by the identity the platform recorded, or locally by its run metadata."""
    run = engine_run(commit.metadata)
    if identity is not None:
        by = commit.user_name or "unknown"
        if commit.user_name == identity:
            return Verdict(commit, by, True, JOBS_WHY)
    else:
        by = commit.user_name or (f"run {run}" if run else "unknown")
        if run is not None and commit.user_name is None:
            return Verdict(commit, by, True, RUN_WHY)
    if commit.operation in MAINTENANCE:
        return Verdict(commit, by, True, MAINTENANCE_WHY)
    return Verdict(commit, by, False, OTHER_WHY if identity is not None or commit.user_name else UNNAMED_WHY)


def window_of(reader: HistoryReader, table: LogicalTable, since: datetime) -> tuple[list[Commit], bool, str]:
    """The table's commits from ``since`` on, oldest first, and whether the history read covers the whole window.

    It is covered when the history read reaches a commit before the window (history is cleaned up oldest first, so
    everything after it is kept), or holds the table's first commit."""
    for limit in PAGES:
        commits = reader.newest(table, limit)
        if commits is None:
            return [], False, "no such table"
        inside = [c for c in commits if c.at >= since]
        if len(inside) < len(commits) or len(commits) < limit:  # reached before the window, or read it all
            covered = len(inside) < len(commits) or (bool(commits) and commits[-1].version == 0) or not commits
            reason = "" if covered else f"its history starts at version {commits[-1].version}, after the window starts"
            return sorted(inside, key=lambda c: c.version), covered, reason
    return sorted(inside, key=lambda c: c.version), False, f"more than {PAGES[-1]} commits in the window"


def check(
    reader: HistoryReader,
    *,
    since: datetime,
    until: datetime,
    identity: str | None,
    tables: Sequence[LogicalTable] = ENGINE_WRITTEN,
) -> WriterCheck:
    """Read each table's commits from ``since`` and judge them (``until`` is when the check read)."""
    results = []
    for table in tables:
        commits, complete, reason = window_of(reader, table, since)
        results.append(TableResult(table.key, tuple(judge(c, identity) for c in commits), complete, reason))
    return WriterCheck(since, until, identity, tuple(results))


def utc(value: datetime) -> datetime:
    """A history timestamp in UTC (a naive one is UTC: the read path pins the session time zone to UTC)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def commit_of(table: LogicalTable, row: Mapping[str, Any]) -> Commit:
    """A ``DESCRIBE HISTORY`` row as a :class:`Commit`; ``job`` is the platform's struct of the job that committed."""
    job = row.get("job")
    job_run = None
    if isinstance(job, Mapping):
        found = job.get("jobRunId") or job.get("runId")
        job_run = None if found in (None, "") else str(found)
    return Commit(
        table=table.key,
        version=int(row["version"]),
        at=utc(row["timestamp"]),
        operation=str(row["operation"]),
        user_name=row.get("userName") or None,
        metadata=row.get("userMetadata") or None,
        job_run=job_run,
    )


SessionRunner = Callable[[Callable[[Any], Any]], Any]  # as the query engine's; pyspark is imported only when used


class DataFrameHistory:
    """The history over Spark Connect (the local read path's session pool)."""

    def __init__(self, run: SessionRunner, resolver: TableResolver) -> None:
        self._run = run
        self._resolver = resolver

    def newest(self, table: LogicalTable, limit: int) -> list[Commit] | None:
        def work(session: Any) -> list[dict[str, Any]]:
            return describe_history(session, self._resolver, table, limit)

        try:
            rows: list[dict[str, Any]] = self._run(work)
        except MissingTableError:
            return None
        return sorted((commit_of(table, r) for r in rows), key=lambda c: c.version, reverse=True)


class ReferenceHistory:
    """Histories in memory, for tests: each table's commits in any order; a table with none listed doesn't exist."""

    def __init__(self, commits: Iterable[Commit] = ()) -> None:
        self._tables: dict[str, list[Commit]] = {}
        self.add(*commits)

    def add(self, *commits: Commit) -> None:
        for c in commits:
            self._tables.setdefault(c.table, []).append(c)

    def create(self, tables: Iterable[LogicalTable], at: datetime, metadata: str | None) -> None:
        """Version 0 of each table, as the migrations make it."""
        self.add(*(Commit(t.key, 0, at, "CREATE TABLE", metadata=metadata) for t in tables))

    def newest(self, table: LogicalTable, limit: int) -> list[Commit] | None:
        found = self._tables.get(table.key)
        if found is None:
            return None
        return sorted(found, key=lambda c: c.version, reverse=True)[:limit]
