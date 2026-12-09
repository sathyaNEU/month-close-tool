"""The writer check's verdicts and coverage (Stage 11a), on histories in memory.

A commit is the jobs' by the identity the platform recorded, or locally by the engine run its metadata names.
Maintenance passes whoever ran it, anything else is an exception, and a history that doesn't reach the window's start
can't be vouched for."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from close_contracts.table_schemas import ENGINE_WRITTEN
from close_contracts.tables import Tables
from close_platform.query import writers
from close_platform.query.writers import (
    MAINTENANCE_WHY,
    OTHER_WHY,
    ROW_COLUMNS,
    RUN_WHY,
    UNNAMED_WHY,
    Commit,
    ReferenceHistory,
    check,
    engine_run,
    judge,
)

SINCE = datetime(2026, 11, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 4, 9, 30, tzinfo=UTC)
LINES = Tables.LEDGER_JOURNAL_LINES
JOBS = "0b8a2f3c-jobs-principal"


def run_metadata(run: str = "a" * 32, *, token: int = 7) -> str:
    return json.dumps({"run_id": run, "attempt": 1, "fencing_token": token, "engine_version": "0.11.0"})


def commit(version: int, at: datetime, operation: str = "MERGE", **kw: str | None) -> Commit:
    return Commit(LINES.key, version, at, operation, **kw)


def created(at: datetime = SINCE - timedelta(days=40)) -> ReferenceHistory:
    """Every engine table created by the migrations, 40 days before the window."""
    history = ReferenceHistory()
    history.create(ENGINE_WRITTEN, at, run_metadata("d" * 32, token=1))
    return history


def test_locally_the_engines_runs_pass_and_a_commit_naming_no_run_is_an_exception() -> None:
    history = created()
    day = SINCE + timedelta(days=3)
    history.add(
        commit(1, day, metadata=run_metadata()),
        commit(2, day + timedelta(hours=1)),  # no metadata: someone with the writer key, outside the engine
        commit(3, day + timedelta(hours=2), metadata='{"run_id": "b", "attempt": "1"}'),  # not the engine's shape
        commit(4, day + timedelta(hours=3), "OPTIMIZE"),  # maintenance: no data changed
        commit(5, day + timedelta(hours=4), metadata="not json"),
    )
    found = check(history, since=SINCE, until=NOW, identity=None)
    assert len(found.tables) == len(ENGINE_WRITTEN) == 14
    (lines,) = (t for t in found.tables if t.table == LINES.key)
    assert [(v.commit.version, v.allowed, v.why) for v in lines.verdicts] == [
        (1, True, RUN_WHY),
        (2, False, UNNAMED_WHY),
        (3, False, UNNAMED_WHY),
        (4, True, MAINTENANCE_WHY),
        (5, False, UNNAMED_WHY),
    ]
    assert lines.verdicts[0].by == f"run {'a' * 32}"
    assert [v.commit.version for v in found.exceptions] == [2, 3, 5]
    assert not found.passed
    assert all(t.complete for t in found.tables)  # every history reaches back before the window


def test_on_databricks_only_the_jobs_identity_passes_whatever_the_metadata_says() -> None:
    history = created()
    day = SINCE + timedelta(days=3)
    history.add(
        commit(1, day, user_name=JOBS, job_run="912"),  # serverless records no metadata; the platform says who
        commit(2, day, user_name="someone@example.com", metadata=run_metadata()),  # metadata proves nothing here
        commit(3, day, "VACUUM START", user_name="predictive-optimization"),
        commit(4, day, "RESTORE", user_name="someone@example.com"),  # a restore changes data
    )
    found = check(history, since=SINCE, until=NOW, identity=JOBS, tables=[LINES])
    (lines,) = found.tables
    assert [(v.commit.version, v.allowed, v.by, v.why) for v in lines.verdicts] == [
        (1, True, JOBS, writers.JOBS_WHY),
        (2, False, "someone@example.com", OTHER_WHY),
        (3, True, "predictive-optimization", MAINTENANCE_WHY),
        (4, False, "someone@example.com", OTHER_WHY),
    ]
    summary = found.summary()
    assert summary["checked_against"] == JOBS
    assert (summary["commits"], summary["maintenance"], summary["exception_count"]) == (4, 1, 2)
    assert [(e["version"], e["operation"], e["by"]) for e in summary["exceptions"]] == [
        (2, "MERGE", "someone@example.com"),
        (4, "RESTORE", "someone@example.com"),
    ]


def test_a_period_written_only_by_the_jobs_passes() -> None:
    history = created()
    history.add(commit(1, SINCE - timedelta(days=1)))  # names no run, but before the window: an earlier period's
    history.add(*(commit(v, SINCE + timedelta(days=v), metadata=run_metadata(f"{v:032x}")) for v in range(2, 7)))
    found = check(history, since=SINCE, until=NOW, identity=None)
    assert found.passed
    summary = found.summary()
    assert summary["passed"] is True
    assert summary["checked_against"] == "the engine's run metadata"
    assert summary["commits"] == 5  # the tables were created, and version 1 made, before the window
    assert summary["exceptions"] == []
    assert summary["incomplete"] == []


def test_the_window_starts_at_since_inclusive_and_commits_before_it_are_not_judged() -> None:
    history = ReferenceHistory([commit(0, SINCE - timedelta(seconds=1)), commit(1, SINCE, metadata=run_metadata())])
    found = check(history, since=SINCE, until=NOW, identity=None, tables=[LINES])
    (lines,) = found.tables
    assert [v.commit.version for v in lines.verdicts] == [1]  # version 0, unnamed, is outside the window
    assert lines.complete
    assert found.passed


def test_a_history_cleaned_up_into_the_window_is_incomplete_and_fails() -> None:
    kept = ReferenceHistory(commit(v, SINCE + timedelta(days=v), metadata=run_metadata()) for v in range(5, 9))
    found = check(kept, since=SINCE, until=NOW, identity=None, tables=[LINES])
    (lines,) = found.tables
    assert not lines.complete
    assert lines.reason == "its history starts at version 5, after the window starts"
    assert not found.passed
    assert not found.exceptions
    assert found.summary()["incomplete"] == [{"table": LINES.key, "reason": lines.reason}]


def test_a_table_made_inside_the_window_is_complete_from_its_first_commit() -> None:
    history = ReferenceHistory([commit(0, SINCE + timedelta(days=2), "CREATE TABLE", metadata=run_metadata())])
    found = check(history, since=SINCE, until=NOW, identity=None, tables=[LINES])
    assert found.tables[0].complete
    assert found.passed


def test_a_missing_table_is_incomplete() -> None:
    found = check(ReferenceHistory(), since=SINCE, until=NOW, identity=None, tables=[LINES])
    assert [(t.table, t.complete, t.reason) for t in found.tables] == [(LINES.key, False, "no such table")]
    assert not found.passed


def test_a_window_busier_than_the_check_reads_is_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(writers, "PAGES", (2, 3))
    history = ReferenceHistory(commit(v, SINCE + timedelta(hours=v), metadata=run_metadata()) for v in range(0, 6))
    history.add(commit(6, SINCE + timedelta(hours=6), metadata=run_metadata()))
    (busy,) = check(history, since=SINCE, until=NOW, identity=None, tables=[LINES]).tables
    assert (busy.complete, busy.reason) == (False, "more than 3 commits in the window")
    assert [v.commit.version for v in busy.verdicts] == [4, 5, 6]  # the newest it read, oldest first
    quiet = ReferenceHistory(commit(v, SINCE - timedelta(days=1) + timedelta(hours=v * 12), metadata=run_metadata())
                             for v in range(0, 4))  # fmt: skip
    (read,) = check(quiet, since=SINCE, until=NOW, identity=None, tables=[LINES]).tables
    assert read.complete  # the second, larger page reached a commit before the window
    assert [v.commit.version for v in read.verdicts] == [2, 3]


def test_the_pack_gets_every_commit_in_the_window_as_a_row() -> None:
    history = created()
    day = SINCE + timedelta(days=1)
    history.add(commit(1, day, metadata=run_metadata()), commit(2, day, user_name="someone@example.com"))
    rows = check(history, since=SINCE, until=NOW, identity=None, tables=[LINES]).rows()
    assert len(ROW_COLUMNS) == 9
    assert rows == [
        (LINES.key, 1, day, "MERGE", f"run {'a' * 32}", None, run_metadata(), True, RUN_WHY),
        (LINES.key, 2, day, "MERGE", "someone@example.com", None, None, False, OTHER_WHY),
    ]


def test_an_engine_run_is_read_only_from_the_engines_own_metadata_shape() -> None:
    assert engine_run(run_metadata("r1")) == "r1"
    shapes = [
        '{"run_id": "r", "attempt": 1, "fencing_token": "7", "engine_version": "x"}',  # a token as text
        '{"run_id": "", "attempt": 1, "fencing_token": 7, "engine_version": "x"}',  # no run
        '{"run_id": "r", "attempt": true, "fencing_token": 7, "engine_version": "x"}',  # a bool is no attempt
    ]
    for bad in (None, "", "[]", "{}", "nope", *shapes):
        assert engine_run(bad) is None, bad
    unknown = judge(commit(1, SINCE), None)
    assert (unknown.by, unknown.allowed) == ("unknown", False)
    assert judge(commit(1, SINCE, user_name="x", metadata=run_metadata()), None).why == OTHER_WHY  # not OSS Delta's
