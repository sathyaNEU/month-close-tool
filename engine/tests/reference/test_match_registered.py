"""Stage 15e-2: a run reads a table registered from the workspace as it reads a landing table, its expressions bound
against the columns registered with it: the table's rows become items, a row changed is its item's next version, and
a run without the table's columns is refused."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from close_contracts.binding import registered_columns
from close_contracts.config.data_source import DataSource
from close_contracts.config.match_set import MatchSet
from close_contracts.templates import BY_ID
from close_datagen.world import CALENDARS
from close_engine.reference.match_run import RefusedError, SourceRows, State, plan_run

from .test_match_run import applied

TABLE = "finance.bank.statement_lines"
COLUMNS = registered_columns(
    [
        {"name": "entity_code", "type": "STRING"},
        {"name": "line_id", "type": "BIGINT"},
        {"name": "booked_on", "type": "DATE"},
        {"name": "amount", "type": "DECIMAL(18,2)"},
        {"name": "currency", "type": "STRING"},
        {"name": "rate", "type": "DOUBLE"},  # not offered: floating point
    ]
)
SOURCE = DataSource.model_validate(
    {
        "source_id": "bank_feed",
        "landing_table": TABLE,
        "identity_key": ["line_id"],
        "mapping": {
            "entity_id": {"col": "entity_code"},
            "currency": {"col": "currency"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
            "transaction_date": {"col": "booked_on"},
            "value_date": {"col": "booked_on"},
            "reference": {"fn": "cast_string", "args": [{"col": "line_id"}]},
        },
        "incremental": {"mode": "column", "column": "booked_on", "lookback_days": 3},
    }
)
AT = datetime(2026, 11, 2, 9, tzinfo=UTC)


def line(line_id: int, amount: str, *, entity: str = "US01") -> dict[str, Any]:
    return {
        "entity_code": entity,
        "line_id": line_id,
        "booked_on": date(2026, 11, 2),
        "amount": Decimal(amount),
        "currency": "USD",
        "rate": 1.0,
    }


def _match_set() -> MatchSet:
    """The bank template with the registered table's source on side b, its scope dropped."""
    template = BY_ID["t3_stripe_bank_bai2_us01"]
    sources = tuple(b.model_copy(update={"source_id": SOURCE.source_id, "scope": None}) if b.role.value == "b" else b
                    for b in template.sources)  # fmt: skip
    return template.model_copy(update={"match_set_id": "t3_bank_feed", "sources": sources})


def run(rows: list[dict[str, Any]], state: State, run_id: str, *, columns: Any = COLUMNS) -> Any:
    found = SourceRows(SOURCE, rows, 7, columns)
    return plan_run(_match_set(), "US01", [found], state, run_id=run_id, at=AT, as_of=AT.date(), calendars=CALENDARS)


def test_a_registered_tables_rows_become_items_bound_against_its_registered_columns() -> None:
    first = run([line(1, "10.00"), line(2, "25.50"), line(3, "1.00", entity="UK01")], State(), "r1")
    versions = {v["source_key"]: v for v in first.item_versions}
    assert sorted(versions) == ["[1]", "[2]"]  # US01's lines: the run is US01's
    assert {(v["data_source_id"], v["source_table"], v["source_version"]) for v in first.item_versions} == {
        (SOURCE.source_id, TABLE, 7)
    }
    assert versions["[2]"]["amount_minor"] == 2550
    state = applied(State(), first)
    again = run([line(1, "10.00"), line(2, "26.50")], state, "r2")
    assert [(v["source_key"], v["item_version"]) for v in again.item_versions] == [("[2]", 2)]  # line 2 changed


def test_a_run_without_the_registered_tables_columns_is_refused() -> None:
    with pytest.raises(RefusedError, match="is not registered"):
        run([line(1, "10.00")], State(), "r1", columns=None)
