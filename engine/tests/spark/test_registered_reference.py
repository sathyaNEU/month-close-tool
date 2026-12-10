"""A matching run reading a table registered from the workspace, on a local lake (Gate 15e-2).

- **It reads the table at the version it pins**, as it reads a landing table: on the stack a registered table is a
  Delta table in the lake under ``external/<catalog>/<schema>/<table>``. A bank line in it copying one of the
  generator's Stripe payouts is matched with that payout, the table's version pinned in the run's metrics.
- **The snapshot carries the table's columns,** so the run never reads the app's registry; one without them is
  refused, and nothing is written.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

from close_contracts.canonical_json import content_sha256
from close_contracts.config.data_source import DataSource
from close_contracts.config.match_set import MatchSet
from close_contracts.resolver import PathTableResolver
from close_contracts.tables import LogicalTable, Tables
from close_contracts.templates import BY_ID
from close_engine.io.tables import read_table, registered_version
from close_engine.jobs import RESULT_PREFIX, match_reference

from .test_match_reference import AT, ENTITY, SOURCES, _lake

pytestmark = pytest.mark.spark

TABLE = "finance.bank.statement_lines"
COLUMNS: list[dict[str, Any]] = [
    {"name": "entity_code", "type": "string", "nullable": False},
    {"name": "line_id", "type": "bigint", "nullable": False},
    {"name": "credited_on", "type": "date", "nullable": False},
    {"name": "amount", "type": "decimal(18,2)", "nullable": False},
    {"name": "currency", "type": "string", "nullable": False},
    {"name": "payout", "type": "string", "nullable": True},
]
REGISTERED = DataSource.model_validate(
    {
        "source_id": "bank_feed",
        "landing_table": TABLE,
        "identity_key": ["line_id"],
        "mapping": {
            "entity_id": {"col": "entity_code"},
            "currency": {"col": "currency"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
            "transaction_date": {"col": "credited_on"},
            "value_date": {"col": "credited_on"},
            "reference": {"col": "payout"},
        },
        "incremental": {"mode": "column", "column": "credited_on", "lookback_days": 3},
    }
)
TEMPLATE = BY_ID["t3_stripe_bank_bai2_us01"]
MATCH_SET: MatchSet = TEMPLATE.model_copy(
    update={
        "match_set_id": "t3_stripe_bank_feed_us01",
        "sources": tuple(
            b.model_copy(update={"source_id": REGISTERED.source_id, "scope": None}) if b.role.value == "b" else b
            for b in TEMPLATE.sources
        ),
    }
)
SCHEMA = T.StructType(
    [
        T.StructField("entity_code", T.StringType(), False),
        T.StructField("line_id", T.LongType(), False),
        T.StructField("credited_on", T.DateType(), False),
        T.StructField("amount", T.DecimalType(18, 2), False),
        T.StructField("currency", T.StringType(), False),
        T.StructField("payout", T.StringType(), True),
    ]
)


def _resolver(root: Path) -> PathTableResolver:
    return PathTableResolver(lake_root=root.as_uri())


def _write_lines(spark: SparkSession, root: Path, rows: list[tuple[Any, ...]]) -> None:
    location = _resolver(root).registered_location(TABLE)
    spark.createDataFrame(rows, SCHEMA).write.format("delta").mode("overwrite").save(location)


def _snapshot(*, with_tables: bool = True) -> dict[str, Any]:
    specs = {"stripe_payouts": SOURCES["stripe_payouts"].model_dump(mode="json"),
             REGISTERED.source_id: REGISTERED.model_dump(mode="json")}  # fmt: skip
    content: dict[str, Any] = {
        "match_set": {"config_id": MATCH_SET.match_set_id, "version": 1, "spec": MATCH_SET.model_dump(mode="json")},
        "data_sources": [{"config_id": s, "version": 1, "spec": specs[s]} for s in sorted(specs)],
        "entity_id": ENTITY,
    }
    return content | ({"tables": {TABLE: COLUMNS}} if with_tables else {})


def _match(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], root: Path, content: dict[str, Any], run: str
) -> tuple[int, dict[str, Any]]:
    monkeypatch.setattr(match_reference, "read_snapshot", lambda _h, _lakebase=None: content)
    code = match_reference.main(
        [
            "--run-id", run, "--attempt", "1", "--lease-resource", f"match:{MATCH_SET.match_set_id}.{ENTITY}",
            "--fencing-token", "1", "--requested-at", AT.isoformat(), "--root-uri", root.as_uri(),
            "--match-set-id", MATCH_SET.match_set_id, "--entity-id", ENTITY, "--snapshot-hash", content_sha256(content),
        ]
    )  # fmt: skip
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(RESULT_PREFIX)]
    result: dict[str, Any] = json.loads(lines[-1][len(RESULT_PREFIX) :])
    return code, result


def _of(spark: SparkSession, root: Path, table: LogicalTable, **where: str) -> list[dict[str, Any]]:
    df = read_table(spark, _resolver(root), table)
    for column, value in where.items():
        df = df.where(F.col(column) == value)
    found: list[dict[str, Any]] = df.toArrow().to_pylist()
    return found


def test_a_run_reads_a_registered_table_at_its_pinned_version_and_matches_its_line(
    spark: SparkSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _lake(tmp_path)
    _write_lines(spark, root, [(ENTITY, 999, date(2026, 9, 30), Decimal("1.00"), "USD", "nothing")])
    code, first = _match(monkeypatch, capsys, root, _snapshot(), "1" * 32)  # the payouts, and a line matching none
    assert (code, first.get("refused")) == (0, None)
    payouts = _of(spark, root, Tables.MATCH_ITEMS, match_set_id=MATCH_SET.match_set_id, data_source_id="stripe_payouts")
    payout = next(p for p in sorted(payouts, key=lambda p: p["item_id"]) if p["reference_2"] and p["currency"] == "USD")
    _write_lines(
        spark,
        root,
        [
            (ENTITY, 999, date(2026, 9, 30), Decimal("1.00"), "USD", "nothing"),
            (
                ENTITY,
                1000,
                payout["value_date"],
                Decimal(payout["amount_minor"]).scaleb(-2),
                "USD",
                payout["reference_2"],
            ),
        ],
    )
    version = registered_version(spark, _resolver(root), TABLE)
    code, second = _match(monkeypatch, capsys, root, _snapshot(), "2" * 32)
    assert (code, second.get("refused")) == (0, None)
    lines = {i["source_key"]: i for i in _of(spark, root, Tables.MATCH_ITEMS, data_source_id=REGISTERED.source_id)}
    assert (lines["[1000]"]["status"], lines["[999]"]["status"]) == ("matched", "open")
    [group] = _of(spark, root, Tables.MATCH_GROUPS, group_id=lines["[1000]"]["group_id"])
    assert (group["rule_id"], group["status"]) == ("on_time", "active")
    pins = _of(spark, root, Tables.OPS_RUN_METRICS, run_id="2" * 32, metric=match_reference.PIN)
    assert {p["dimension"]: p["value"] for p in pins}[TABLE] == version  # pinned as a landing table is


def test_a_run_whose_snapshot_lacks_the_registered_tables_columns_is_refused(
    spark: SparkSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _lake(tmp_path)
    _write_lines(spark, root, [(ENTITY, 1, date(2026, 9, 30), Decimal("1.00"), "USD", None)])
    code, refused = _match(monkeypatch, capsys, root, _snapshot(with_tables=False), "3" * 32)
    assert code == 0
    assert "lacks the columns of finance.bank.statement_lines" in refused["refused"]
    assert _of(spark, root, Tables.MATCH_ITEMS, match_set_id=MATCH_SET.match_set_id) == []
