"""The supporting-balances stand-in on a local lake (Gate 8c-2).

- **It equals the reference, through Delta.** The generator's ``tiny`` rows (seed 11) are written to a lake, and the
  job's balances for US01 equal the reference run on the same rows read back in memory, so timestamps, decimal text
  and big integers survive the round trip.
- **Every period, every source:** from the first period with data to the one the run names, each source once.
- **Its inputs' digest** is reported, and the same lake gives the same digest.
- **A refusal is a result:** an entity the reference data doesn't know ends the run refused, with nothing computed.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pyspark.sql import SparkSession

from close_contracts.personal import TEST_KEY
from close_contracts.resolver import PathTableResolver
from close_datagen.job import run as generate_lake
from close_engine.io.tables import read_table
from close_engine.jobs import RESULT_PREFIX, supporting_reference
from close_engine.reference.supporting import INPUTS, SOURCES_COMPUTED, compute
from close_engine.runctx import RunContext

pytestmark = pytest.mark.spark
GENERATOR_RUN = "8" * 32


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("supporting-lake")
    ctx = RunContext(
        run_id=GENERATOR_RUN,
        attempt=1,
        lease_resource="datagen:lake",
        fencing_token=1,
        requested_at=datetime(2026, 9, 28, tzinfo=UTC),
        root_uri=root.as_uri(),
        request_id=None,
    )
    outcome = generate_lake(ctx, "tiny", 11, TEST_KEY)
    assert outcome["ok"], outcome
    return root


def _run(capsys: pytest.CaptureFixture[str], root: Path, entity: str, through: str) -> tuple[int, dict[str, Any]]:
    code = supporting_reference.main(
        [
            "--run-id", "9" * 32, "--attempt", "1", "--lease-resource", f"supporting:{entity}", "--fencing-token", "1",
            "--requested-at", "2026-09-30T09:00:00+00:00", "--root-uri", root.as_uri(), "--entity-id", entity,
            "--through", through,
        ]
    )  # fmt: skip
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(RESULT_PREFIX)]
    assert len(lines) == 1
    result: dict[str, Any] = json.loads(lines[0][len(RESULT_PREFIX) :])
    return code, result


def test_the_job_equals_the_reference_on_the_lakes_rows(
    spark: SparkSession, lake: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, result = _run(capsys, lake, "US01", "2026-10")
    assert code == 0, result
    assert "refused" not in result, result
    resolver = PathTableResolver(lake_root=lake.as_uri())
    tables = {
        key: read_table(spark, resolver, supporting_reference.BY_KEY[key]).toArrow().to_pylist() for key in INPUTS
    }
    expected = [
        {"period": b.period, "source": b.source, "currency": b.currency, "balance_minor": b.balance_minor,
         "components": dict(b.components)}
        for b in compute(tables, "US01", "2026-10")
    ]  # fmt: skip
    assert result["balances"] == expected
    periods = sorted({b["period"] for b in result["balances"]})
    assert periods[-1] == "2026-10"
    assert len(result["balances"]) == len(periods) * len(SOURCES_COMPUTED)
    assert {b["currency"] for b in result["balances"]} == {"USD"}
    assert any(b["balance_minor"] != 0 for b in result["balances"])  # the sample lake has subledger activity
    _, again = _run(capsys, lake, "US01", "2026-10")
    assert again["inputs_digest"] == result["inputs_digest"]


def test_an_entity_the_reference_data_doesnt_know_is_refused(lake: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, result = _run(capsys, lake, "ZZ99", "2026-10")
    assert code == 0
    assert result["refused"] == "ZZ99 is not in ref.entities"
    assert "balances" not in result
