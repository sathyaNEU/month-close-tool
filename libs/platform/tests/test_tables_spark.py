"""The registered table's column lookup on real local Delta tables (Stage 15e-2): on the stack a registered table is a
Delta table in the lake under ``external/<catalog>/<schema>/<table>``, and its columns come back in order, typed as
the workspace names them. A table not there is None; a name that isn't three parts is refused before any read."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from pyspark.sql import SparkSession
from pyspark.sql.types import (
    ArrayType,
    BooleanType,
    DateType,
    DecimalType,
    DoubleType,
    IntegerType,
    LongType,
    StringType,
    StructField,
    StructType,
    TimestampType,
)

from close_contracts.binding import registered_columns
from close_contracts.dsl.ast import DslType
from close_contracts.resolver import CatalogTableResolver, PathTableResolver, ResolverError
from close_platform.query.tables import DataFrameTables, TableColumn

pytestmark = pytest.mark.spark
NAME = "erp_ext.sales.settlement_lines"
CATALOG = CatalogTableResolver(catalog="close_dev", evidence_root="/Volumes/close_dev/ops/evidence")
SCHEMA = StructType(
    [
        StructField("line_id", StringType(), False),
        StructField("amount", DecimalType(18, 2), True),
        StructField("booked_on", DateType(), True),
        StructField("posted_at", TimestampType(), True),
        StructField("quantity", IntegerType(), True),
        StructField("batch", LongType(), True),
        StructField("settled", BooleanType(), True),
        StructField("rate", DoubleType(), True),
        StructField("tags", ArrayType(StringType()), True),
    ]
)


@pytest.fixture(scope="module")
def spark() -> SparkSession:
    from close_engine.session import LocalSparkOptions, build_local_session

    active = SparkSession.getActiveSession()
    return active or build_local_session(
        LocalSparkOptions(app_name="close-tables-tests", master="local[2]", driver_memory="1g", shuffle_partitions=2)
    )


def test_a_registered_tables_columns_come_back_in_order_as_the_workspace_types_them(
    spark: SparkSession, tmp_path: Path
) -> None:
    resolver = PathTableResolver(lake_root=tmp_path.as_uri())
    row = ("L1", Decimal("12.50"), date(2026, 9, 30), datetime(2026, 9, 30, 12, tzinfo=UTC), 3, 7, True, 1.5, ["a"])
    location = resolver.registered_location(NAME)
    columns = ", ".join(f"{f.name} {f.dataType.simpleString()}{'' if f.nullable else ' NOT NULL'}" for f in SCHEMA)
    spark.sql(f"CREATE TABLE delta.`{location}` ({columns}) USING delta")  # a DataFrame's write makes all nullable
    spark.createDataFrame([row], SCHEMA).write.format("delta").mode("append").save(location)
    lookup = DataFrameTables(lambda work: work(spark), resolver)
    found = lookup.columns(NAME)
    assert found == [
        TableColumn("line_id", "string", False),
        TableColumn("amount", "decimal(18,2)", True),
        TableColumn("booked_on", "date", True),
        TableColumn("posted_at", "timestamp", True),
        TableColumn("quantity", "int", True),
        TableColumn("batch", "bigint", True),
        TableColumn("settled", "boolean", True),
        TableColumn("rate", "double", True),
        TableColumn("tags", "array<string>", True),
    ]
    assert registered_columns(c.plain() for c in found) == {  # floating point and arrays: no DSL type
        "line_id": DslType.STRING,
        "amount": DslType.DECIMAL,
        "booked_on": DslType.DATE,
        "posted_at": DslType.TIMESTAMP,
        "quantity": DslType.BIGINT,
        "batch": DslType.BIGINT,
        "settled": DslType.BOOLEAN,
    }
    assert lookup.columns("erp_ext.sales.nothing_here") is None  # no Delta table by that name


def test_a_name_that_isnt_a_registered_table_is_refused_before_any_read(tmp_path: Path) -> None:
    def never(_work: object) -> None:
        raise AssertionError("no read for a refused name")

    for resolver in (PathTableResolver(lake_root=tmp_path.as_uri()), CATALOG):
        lookup = DataFrameTables(never, resolver)
        for name in ("sales.lines", "Erp.sales.lines", "erp.sales.lines; drop", "erp.sales.lines.extra", "`a`.b.c"):
            with pytest.raises(ResolverError):
                lookup.columns(name)
    platform = DataFrameTables(never, CATALOG)
    with pytest.raises(ResolverError, match="own catalog"):
        platform.columns("close_dev.pii.vault")  # the install's own tables are never a data source's input
