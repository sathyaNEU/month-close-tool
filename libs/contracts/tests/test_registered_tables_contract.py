"""Stage 15e-2: a data source reading a table already in Databricks, registered by its three-part name. Its expressions
are typechecked against the columns registered with it, typed as the DSL reads the workspace's types; the resolvers
name it in Unity Catalog, or in the lake on the stack, and never as one of the install's own tables."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from close_contracts.binding import bind, registered_columns, registered_type, source_columns
from close_contracts.config.data_source import DataSource, is_registered
from close_contracts.dsl.ast import DslType
from close_contracts.dsl.typecheck import DslTypeError
from close_contracts.resolver import CatalogTableResolver, PathTableResolver, ResolverError, registered_parts

TABLE = "finance.bank.statement_lines"
COLUMNS: list[dict[str, Any]] = [
    {"name": "entity_code", "type": "STRING", "nullable": False},
    {"name": "line_id", "type": "BIGINT", "nullable": False},
    {"name": "booked_on", "type": "DATE", "nullable": False},
    {"name": "amount", "type": "DECIMAL(18,2)", "nullable": False},
    {"name": "currency", "type": "string", "nullable": False},
    {"name": "rate", "type": "DOUBLE", "nullable": True},  # floating point: never offered
    {"name": "tags", "type": "ARRAY<STRING>", "nullable": True},
]


def spec(**change: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "source_id": "bank_feed",
        "landing_table": TABLE,
        "identity_key": ["line_id"],
        "mapping": {
            "entity_id": {"col": "entity_code"},
            "currency": {"col": "currency"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
            "transaction_date": {"col": "booked_on"},
        },
        "incremental": {"mode": "column", "column": "booked_on", "lookback_days": 3},
    }
    return base | change


def test_a_source_names_a_registered_table_and_binds_against_its_registered_columns() -> None:
    source = DataSource.model_validate(spec())
    assert (source.kind, is_registered(source.landing_table), is_registered("landing.orders")) == ("table", True, False)
    columns = registered_columns(COLUMNS)
    assert columns == {
        "entity_code": DslType.STRING,
        "line_id": DslType.BIGINT,
        "booked_on": DslType.DATE,
        "amount": DslType.DECIMAL,
        "currency": DslType.STRING,
    }
    assert source_columns(source) is None  # without its registered columns, nothing to bind against
    with pytest.raises(DslTypeError, match="is not registered"):
        bind(source)
    assert bind(source, columns).filter is None
    with pytest.raises(DslTypeError):  # the floating-point column isn't offered
        bind(DataSource.model_validate(spec(mapping=spec()["mapping"] | {"number_1": {"col": "rate"}})), columns)
    with pytest.raises(DslTypeError):  # a date from an amount
        bind(
            DataSource.model_validate(spec(mapping=spec()["mapping"] | {"transaction_date": {"col": "amount"}})),
            columns,
        )


@pytest.mark.parametrize(
    ("given", "wanted"),
    [
        ("STRING", DslType.STRING),
        ("decimal(38,6)", DslType.DECIMAL),
        ("INT", DslType.BIGINT),
        ("smallint", DslType.BIGINT),
        ("tinyint", DslType.BIGINT),
        ("TIMESTAMP_NTZ", DslType.TIMESTAMP),
        (" date ", DslType.DATE),
        ("boolean", DslType.BOOLEAN),
        ("double", None),
        ("float", None),
        ("map<string,string>", None),
        ("struct<a:int>", None),
    ],
)
def test_the_workspaces_types_as_the_dsl_reads_them(given: str, wanted: DslType | None) -> None:
    assert registered_type(given) == wanted


@pytest.mark.parametrize("name", ["landing.orders.x.y", "finance.bank", "Finance.bank.lines", "a.b.c;drop", "a..b"])
def test_only_a_three_part_name_is_a_registered_table(name: str) -> None:
    with pytest.raises(ValidationError):
        DataSource.model_validate(spec(landing_table=name))
    with pytest.raises(ResolverError):
        registered_parts(name)


def test_the_resolvers_name_a_registered_table_in_the_lake_or_in_unity_catalog_never_in_the_install() -> None:
    local = PathTableResolver(lake_root="s3a://close-lake/local")
    assert local.registered_location(TABLE) == "s3a://close-lake/local/external/finance/bank/statement_lines"
    assert local.registered(TABLE) == "delta.`s3a://close-lake/local/external/finance/bank/statement_lines`"
    workspace = CatalogTableResolver(catalog="close_prod", evidence_root="/Volumes/close_prod/ops/evidence")
    assert workspace.registered(TABLE) == "`finance`.`bank`.`statement_lines`"
    with pytest.raises(ResolverError, match="the install's own catalog"):
        workspace.registered("close_prod.match.items")
    with pytest.raises(ResolverError, match=r"expected catalog\.schema\.table"):
        local.registered("finance.bank")
