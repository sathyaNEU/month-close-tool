"""Python rows to Delta: the contract's Spark types, DataFrames built from rows, and insert-only MERGE.

Moved here from the generator (Stage 7b) so the posting job shares them; ``close_datagen.writer`` re-exports them.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from functools import reduce
from typing import Any, Final

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (
    BooleanType,
    DataType,
    DateType,
    DecimalType,
    IntegerType,
    LongType,
    MapType,
    StringType,
    StructField,
    StructType,
    TimestampType,
)

from close_contracts.resolver import TableResolver
from close_contracts.table_schemas import TableSchema
from close_engine.io.tables import delta_table
from close_engine.session import on_databricks

_SIMPLE: Final[dict[str, DataType]] = {
    "string": StringType(),
    "bigint": LongType(),
    "int": IntegerType(),
    "boolean": BooleanType(),
    "date": DateType(),
    "timestamp": TimestampType(),
    "map<string,string>": MapType(StringType(), StringType()),
    "map<string,bigint>": MapType(StringType(), LongType()),
}
COMMIT_METADATA_CONF: Final = "spark.databricks.delta.commitInfo.userMetadata"


def spark_type(name: str) -> DataType:
    if name.startswith("decimal("):
        digits, scale = name.removeprefix("decimal(").removesuffix(")").split(",")
        return DecimalType(int(digits), int(scale))
    return _SIMPLE[name]


def struct_of(schema: TableSchema) -> StructType:
    return StructType([StructField(c.name, spark_type(c.type), c.nullable) for c in schema.columns])


def frame(spark: SparkSession, schema: TableSchema, rows: list[dict[str, Any]]) -> DataFrame:
    names = [c.name for c in schema.columns]
    return spark.createDataFrame([tuple(row.get(n) for n in names) for row in rows], struct_of(schema))


def record_commit_metadata(spark: SparkSession, metadata: str, environ: Mapping[str, str] = os.environ) -> bool:
    """Record ``metadata`` as the next commit's ``userMetadata``, as a session setting: a MERGE takes no writer option.

    Serverless compute refuses that setting (Stage 10b, ADR-0021). There the commit carries no ``userMetadata``, and
    what links it to its run is the run id every row carries and the commit version the run reports. Any other
    refusal fails the run. Returns whether it was recorded."""
    try:
        spark.conf.set(COMMIT_METADATA_CONF, metadata)
    except Exception as exc:  # pyspark's errors differ by connector: CONFIG_NOT_AVAILABLE on serverless
        if "CONFIG_NOT_AVAILABLE" in str(exc) and on_databricks(environ):
            return False
        raise
    return True


@contextmanager
def commit_metadata(spark: SparkSession, metadata: str | None) -> Iterator[bool]:
    """Every commit inside carries ``metadata`` as its ``userMetadata`` where the compute allows it
    (:func:`record_commit_metadata`), and the setting is cleared after. Yields whether it was recorded; with no
    metadata, nothing is recorded and it yields True."""
    recorded = metadata is not None and record_commit_metadata(spark, metadata)
    try:
        yield recorded or metadata is None
    finally:
        if recorded:
            spark.conf.unset(COMMIT_METADATA_CONF)


def insert_missing(
    spark: SparkSession,
    resolver: TableResolver,
    schema: TableSchema,
    rows: list[dict[str, Any]],
    *,
    within: Column | None = None,
    metadata: str | None = None,
) -> bool:
    """Insert-only MERGE on the natural key: rows already present are left alone, so a rerun writes nothing twice.

    ``within`` narrows the target (a partition predicate, ADR-0002 feature 14), and ``metadata`` is recorded as the
    commit's ``userMetadata`` where the compute allows it (:func:`record_commit_metadata`). Returns False only when
    metadata was given and couldn't be recorded."""
    if not schema.natural_key:
        raise ValueError(f"{schema.table.key} has no natural key")
    condition = reduce(lambda a, b: a & b, [F.col(f"t.{k}") == F.col(f"s.{k}") for k in schema.natural_key])
    if within is not None:
        condition = condition & within
    source = frame(spark, schema, rows).alias("s")
    with commit_metadata(spark, metadata) as recorded:
        target = delta_table(spark, resolver, schema.table).alias("t")
        target.merge(source, condition).whenNotMatchedInsertAll().execute()
    return recorded


def upsert(
    spark: SparkSession,
    resolver: TableResolver,
    schema: TableSchema,
    rows: list[dict[str, Any]],
    *,
    within: Column | None = None,
    metadata: str | None = None,
) -> bool:
    """MERGE on the natural key for current-state tables (Stage 15a): a row present is updated only where a value
    differs, and a missing one is inserted, so a retry that writes what is already there commits no change.

    ``within`` and ``metadata`` as for :func:`insert_missing`. Returns False only when metadata was given and couldn't
    be recorded."""
    if not schema.natural_key:
        raise ValueError(f"{schema.table.key} has no natural key")
    condition = reduce(lambda a, b: a & b, [F.col(f"t.{k}") == F.col(f"s.{k}") for k in schema.natural_key])
    if within is not None:
        condition = condition & within
    others = [c.name for c in schema.columns if c.name not in schema.natural_key]
    differs = reduce(lambda a, b: a | b, [~F.col(f"t.{c}").eqNullSafe(F.col(f"s.{c}")) for c in others])
    source = frame(spark, schema, rows).alias("s")
    with commit_metadata(spark, metadata) as recorded:
        target = delta_table(spark, resolver, schema.table).alias("t")
        target.merge(source, condition).whenMatchedUpdateAll(condition=differs).whenNotMatchedInsertAll().execute()
    return recorded
