"""Stage 15e-1: an upload data source's contract. Its file layout names the columns its identity key, mapping and
filter read (beside ``entity_id``, the upload's entity), each typed as the layout says; and only an upload source
reads ``landing.matching_uploads``, where every upload source's rows land."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from close_contracts.binding import bind, source_columns
from close_contracts.config.data_source import UPLOADS, DataSource
from close_contracts.dsl.ast import DslType
from close_contracts.dsl.typecheck import DslTypeError

LAYOUT: list[dict[str, Any]] = [
    {"name": "settlement_id", "header": "Settlement ID", "type": "text", "required": True},
    {"name": "settled_on", "header": "Settled on", "type": "date", "required": True},
    {"name": "amount", "header": "Amount", "type": "amount", "required": True},
    {"name": "currency", "header": "Currency", "type": "text", "required": True},
    {"name": "lines", "header": "Lines", "type": "integer"},
]


def spec(**change: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "source_id": "card_settlements",
        "kind": "upload",
        "landing_table": UPLOADS,
        "file_columns": LAYOUT,
        "identity_key": ["settlement_id"],
        "mapping": {
            "entity_id": {"col": "entity_id"},
            "currency": {"col": "currency"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
            "transaction_date": {"col": "settled_on"},
            "reference": {"col": "settlement_id"},
        },
    }
    return base | change


def test_an_upload_source_reads_its_layout_typed_and_the_uploads_entity() -> None:
    source = DataSource.model_validate(spec())
    assert source.kind == "upload"
    assert source_columns(source) == {
        "entity_id": DslType.STRING,
        "settlement_id": DslType.STRING,
        "settled_on": DslType.DATE,
        "amount": DslType.DECIMAL,
        "currency": DslType.STRING,
        "lines": DslType.BIGINT,
    }
    bound = bind(source)  # the mapping types against the layout, as a table source's does against its table
    assert bound.filter is None
    assert DataSource.model_validate(
        spec(filter={"fn": "gt", "args": [{"col": "lines"}, {"lit": "0", "type": "bigint"}]})
    ).filter
    with pytest.raises(DslTypeError):  # a date from an amount: the layout's types are checked
        bind(DataSource.model_validate(spec(mapping=spec()["mapping"] | {"transaction_date": {"col": "amount"}})))
    with pytest.raises(DslTypeError):  # a column the layout doesn't have
        bind(DataSource.model_validate(spec(mapping=spec()["mapping"] | {"description": {"col": "memo"}})))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"kind": "table", "landing_table": "landing.stripe_payouts"}, "only an upload source"),
        ({"kind": "table", "file_columns": []}, "only an upload source"),  # a table source can't read the uploads
        ({"landing_table": "landing.stripe_payouts"}, "an upload source's rows land in"),
        ({"file_columns": [], "identity_key": ["x"]}, "declares its file's columns"),
        ({"file_columns": [*LAYOUT, LAYOUT[0] | {"header": "Other"}]}, "column names are distinct"),
        ({"file_columns": [*LAYOUT, {"name": "entity_id", "header": "Entity", "type": "text"}]}, "none is entity_id"),
        ({"file_columns": [*LAYOUT, {"name": "other", "header": " settlement ID ", "type": "text"}]}, "headers are"),
        ({"file_columns": [*LAYOUT, {"name": "blank", "header": "   ", "type": "text"}]}, "none is blank"),
        ({"identity_key": ["settlement_id", "memo"]}, "the identity key names the file's columns"),
        ({"file_columns": [LAYOUT[0] | {"type": "money"}]}, "literal_error"),
        ({"file_columns": [LAYOUT[0] | {"name": "Settlement ID"}]}, "string_pattern_mismatch"),
        ({"file_columns": [LAYOUT[0] | {"header": "h" * 121}]}, "string_too_long"),
        ({"file_columns": [LAYOUT[0] | {"name": f"c{i}"} for i in range(61)]}, "too_long"),
    ],
)
def test_a_layout_that_cant_be_read_is_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError) as refused:
        DataSource.model_validate(spec(**change))
    found = str(refused.value) + " ".join(e["type"] for e in refused.value.errors())
    assert message in found


def test_a_table_source_is_unchanged() -> None:
    plain = {"landing_table": "landing.stripe_payouts", "identity_key": ["payout_id"], "file_columns": []}
    table = DataSource.model_validate(spec(kind="table", mapping={"entity_id": {"col": "entity_id"}}, **plain))
    assert table.kind == "table"
    assert table.file_columns == ()
    assert DataSource.model_validate(table.model_dump(exclude={"kind"})).kind == "table"  # the default: a table
