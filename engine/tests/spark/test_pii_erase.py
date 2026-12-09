"""Erasing people from the vault (Stage 11d): their rows go in every scope, the books keep their tokens, the files
that held the values go at the vacuum after the vault's retention, and the log never held a value."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pyspark.sql import SparkSession

from close_contracts.personal import TEST_KEY, token
from close_contracts.resolver import PathTableResolver
from close_contracts.table_schemas import REGISTRY
from close_contracts.tables import Tables
from close_datagen.job import run as generate_lake
from close_engine.io.tables import read_table
from close_engine.jobs import RESULT_PREFIX
from close_engine.jobs.pii_erase import main
from close_engine.runctx import RunContext

pytestmark = pytest.mark.spark
BY_KEY = {t.key: t for t in REGISTRY}


def _ctx(root: Path) -> RunContext:
    return RunContext("pii-lake", 1, "datagen:lake", 1, datetime(2026, 9, 28, tzinfo=UTC), root.as_uri(), None)


@pytest.fixture
def lake(spark: SparkSession, tmp_path: Path) -> Path:
    assert generate_lake(_ctx(tmp_path), "tiny", 11, TEST_KEY)["ok"]
    return tmp_path


def _erase(capsys: pytest.CaptureFixture[str], root: Path, tokens: list[str], token_no: int = 5) -> dict[str, Any]:
    code = main(
        ["--run-id", "e" * 32, "--attempt", "1", "--lease-resource", "pii:vault", "--fencing-token", str(token_no),
         "--requested-at", "2026-12-09T10:00:00+00:00", "--root-uri", root.as_uri(), "--tokens", ",".join(tokens)]
    )  # fmt: skip
    assert code == 0
    (line,) = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(RESULT_PREFIX)]
    result: dict[str, Any] = json.loads(line[len(RESULT_PREFIX) :])
    return result


def _vault(spark: SparkSession, root: Path) -> dict[tuple[str, str], str]:
    rows = read_table(spark, PathTableResolver(lake_root=root.as_uri()), Tables.PII_VAULT).collect()
    return {(r["token"], r["scope"]): r["value"] for r in rows}


def test_an_erasure_deletes_a_persons_values_everywhere_and_leaves_their_tokens_in_the_books(
    spark: SparkSession, lake: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    resolver = PathTableResolver(lake_root=lake.as_uri())
    before = _vault(spark, lake)
    seller = next(t for (t, scope), v in before.items() if scope == "US01" and v.startswith("SUS01"))
    value = before[(seller, "US01")]
    payouts = [t for (t, _), v in before.items() if v.startswith(("pmt-", "PP-")) and value in v]
    erased = [seller, *payouts]
    orders = read_table(spark, resolver, BY_KEY["landing.orders"]).where(f"seller_id = '{seller}'").count()
    result = _erase(capsys, lake, erased)
    assert (result["fenced"], result["tokens"]) == (False, len(set(erased)))
    after = _vault(spark, lake)
    assert result["deleted_rows"] == len(before) - len(after) > 0
    assert not [k for k in after if k[0] in erased]  # in every scope
    assert not [v for v in after.values() if value in v]  # nothing of theirs is left to reveal
    assert read_table(spark, resolver, BY_KEY["landing.orders"]).where(f"seller_id = '{seller}'").count() == orders
    assert _erase(capsys, lake, erased)["deleted_rows"] == 0  # a second erasure finds nothing


def test_the_value_leaves_storage_at_the_vacuum_and_the_log_never_held_it(
    spark: SparkSession, lake: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The delete rewrites the files that held the value (no deletion vectors); the replaced files go at a vacuum past
    the retention, here forced to now; and the log's statistics never name a value."""
    from delta.tables import DeltaTable

    location = PathTableResolver(lake_root=lake.as_uri()).location(Tables.PII_VAULT)
    folder = Path(location.removeprefix("file://").removeprefix("file:"))
    before = _vault(spark, lake)
    seller = next(v for (_, scope), v in before.items() if scope == "US01" and v.startswith("SUS01"))
    theirs = sorted({t for (t, _), v in before.items() if seller in v})  # their id, and every reference carrying it
    marker = seller.encode()

    def files_holding() -> list[Path]:
        return [p for p in folder.rglob("*.parquet") if marker in _plain_text(spark, p)]

    assert files_holding()
    _erase(capsys, lake, theirs)
    assert not [p for p in folder.joinpath("_delta_log").glob("*.json") if marker in p.read_bytes()]
    assert files_holding()  # the replaced files stay for time travel until the retention has passed
    spark.conf.set("spark.databricks.delta.retentionDurationCheck.enabled", "false")
    try:
        DeltaTable.forPath(spark, location).vacuum(0)
    finally:
        spark.conf.set("spark.databricks.delta.retentionDurationCheck.enabled", "true")
    assert files_holding() == []


def _plain_text(spark: SparkSession, path: Path) -> bytes:
    """A parquet file's values as text: compressed pages hide bytes, so the file is read, not grepped."""
    rows = spark.read.parquet(str(path)).collect()
    return "\n".join(str(v) for r in rows for v in r).encode()


def test_tokens_that_are_not_tokens_are_refused_before_anything_runs(lake: Path) -> None:
    contract = ["--run-id", "e" * 32, "--attempt", "1", "--lease-resource", "pii:vault", "--fencing-token", "1",
                "--requested-at", "2026-12-09T10:00:00+00:00", "--root-uri", lake.as_uri()]  # fmt: skip
    for bad in ("", "SUS01000001", "pii_" + "g" * 32, ",".join(token(TEST_KEY, str(n)) for n in range(101))):
        with pytest.raises(SystemExit) as exc:
            main([*contract, "--tokens", bad])
        assert exc.value.code == 2


def test_a_fenced_erasure_deletes_nothing(spark: SparkSession, lake: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = _vault(spark, lake)
    seller = next(t for (t, _), v in before.items() if v.startswith("SUS01"))
    assert _erase(capsys, lake, [seller], token_no=9)["fenced"] is False  # a later attempt claims the vault first...
    again = _vault(spark, lake)
    late = next(t for (t, _), v in again.items() if v.startswith("SUS01"))
    result = _erase(capsys, lake, [late], token_no=3)  # ...so an earlier one is fenced out
    assert (result["fenced"], result.get("deleted_rows")) == (True, None)
    assert _vault(spark, lake) == again
