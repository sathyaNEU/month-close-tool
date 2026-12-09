"""The writer check on real local Delta tables (Stage 11a), through the gateway the app reads over Spark Connect, here
on a local session: the engine's commits name their runs, as a writer option or as the session setting its MERGEs
use, and a commit made outside the engine is found. A table that doesn't exist yet is incomplete."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pyspark.sql import SparkSession

from close_contracts.resolver import PathTableResolver
from close_contracts.tables import Tables
from close_engine.io.rows import commit_metadata
from close_platform.query.writers import DataFrameHistory, check

pytestmark = pytest.mark.spark
RUN = json.dumps({"run_id": "e" * 32, "attempt": 1, "fencing_token": 3, "engine_version": "0.11.0"}, sort_keys=True)


@pytest.fixture(scope="module")
def spark() -> SparkSession:
    from close_engine.session import LocalSparkOptions, build_local_session

    active = SparkSession.getActiveSession()
    return active or build_local_session(
        LocalSparkOptions(app_name="close-writers-tests", master="local[2]", driver_memory="1g", shuffle_partitions=2)
    )


def test_the_engines_commits_pass_and_one_made_outside_it_is_found(spark: SparkSession, tmp_path: Path) -> None:
    since = datetime.now(UTC) - timedelta(minutes=5)
    resolver = PathTableResolver(lake_root=tmp_path.as_uri())
    path = resolver.location(Tables.LEDGER_JOURNAL_LINES)
    rows = spark.createDataFrame([("a", 1)], "k string, v bigint")
    rows.write.format("delta").option("userMetadata", RUN).save(path)  # version 0: as the engine's writers do
    with commit_metadata(spark, RUN):  # version 1: as its MERGEs do, by the session setting
        rows.write.format("delta").mode("append").save(path)
    rows.write.format("delta").mode("append").save(path)  # version 2: the writer key, outside the engine
    reader = DataFrameHistory(lambda work: work(spark), resolver)
    found = check(
        reader,
        since=since,
        until=datetime.now(UTC),
        identity=None,
        tables=[Tables.LEDGER_JOURNAL_LINES, Tables.LEDGER_JOURNAL_POSTINGS],
    )
    lines, postings = found.tables
    assert [(v.commit.version, v.allowed, v.by) for v in lines.verdicts] == [
        (0, True, f"run {'e' * 32}"),
        (1, True, f"run {'e' * 32}"),
        (2, False, "unknown"),
    ]
    assert lines.complete  # the table's first commit is in the history read
    # OSS Delta records neither who committed nor a job
    assert all(v.commit.user_name is None and v.commit.job_run is None for v in lines.verdicts)
    assert all(since <= v.commit.at <= found.until and v.commit.at.tzinfo == UTC for v in lines.verdicts)
    assert (postings.complete, postings.reason) == (False, "no such table")
    assert [e.commit.version for e in found.exceptions] == [2]
    assert spark.conf.get("spark.databricks.delta.commitInfo.userMetadata", None) is None  # the setting was cleared
