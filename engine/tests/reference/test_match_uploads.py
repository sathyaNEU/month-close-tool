"""Uploaded rows as a matching run reads them (Gate 15e-1), in pure Python.

- **Typed by the file layout:** text as it is, an amount as an exact decimal, a date, a whole number; an empty value
  is null. Only the source's rows are read.
- **The latest upload of an identity wins,** by when it was uploaded, then the upload, then the line; and the entity
  comes first in each row's identity, so two entities' rows never share an item.
- **Through a run:** an upload source's rows become items, and a row uploaded again with another amount is a
  correction, a new version of its item.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from close_contracts.config.data_source import DataSource
from close_contracts.config.match_set import MatchSet
from close_contracts.templates import BY_ID
from close_datagen.world import CALENDARS
from close_engine.reference.match_run import SourceRows, State, plan_run
from close_engine.reference.uploads import keyed, upload_rows

from .test_match_run import applied

SOURCE = DataSource.model_validate(
    {
        "source_id": "card_settlements",
        "kind": "upload",
        "landing_table": "landing.matching_uploads",
        "file_columns": [
            {"name": "settlement_id", "header": "Settlement ID", "type": "text", "required": True},
            {"name": "settled_on", "header": "Settled on", "type": "date", "required": True},
            {"name": "amount", "header": "Amount", "type": "amount", "required": True},
            {"name": "currency", "header": "Currency", "type": "text", "required": True},
            {"name": "lines", "header": "Lines", "type": "integer"},
        ],
        "identity_key": ["settlement_id"],
        "mapping": {
            "entity_id": {"col": "entity_id"},
            "currency": {"col": "currency"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
            "transaction_date": {"col": "settled_on"},
            "reference": {"col": "settlement_id"},
        },
    }
)
AT = datetime(2026, 11, 2, 9, tzinfo=UTC)


def row(upload: str, line: int, values: dict[str, Any], *, entity: str = "US01", at: datetime = AT,
        source: str = SOURCE.source_id) -> dict[str, Any]:  # fmt: skip
    return {
        "source_id": source,
        "entity_id": entity,
        "upload_id": upload,
        "row_number": line,
        "uploaded_at": at,
        "row_values": json.dumps(values, sort_keys=True),
    }


def values(key: str, amount: str = "10.00", *, lines: str | None = None) -> dict[str, Any]:
    return {"settlement_id": key, "settled_on": "2026-11-02", "amount": amount, "currency": "USD", "lines": lines}


def test_rows_are_typed_by_the_layout_and_the_latest_upload_of_an_identity_wins() -> None:
    later = datetime(2026, 11, 3, tzinfo=UTC)
    rows = [
        row("u1", 2, values("S-1", "1250.00", lines="3")),
        row("u1", 3, values("S-2")),
        row("u2", 2, values("S-1", "1250.50"), at=later),  # the same key uploaded again: this one is its row
        row("u2", 3, values("S-2"), entity="EU01", at=later),  # the same key in another entity: a row of its own
        row("u9", 2, values("S-1", "99.00"), source="another_source"),  # another source's: not read
    ]
    found = upload_rows(SOURCE, rows)
    assert found == [
        {"entity_id": "EU01", "settlement_id": "S-2", "settled_on": date(2026, 11, 2), "amount": Decimal("10.00"),
         "currency": "USD", "lines": None},
        {"entity_id": "US01", "settlement_id": "S-1", "settled_on": date(2026, 11, 2), "amount": Decimal("1250.50"),
         "currency": "USD", "lines": None},
        {"entity_id": "US01", "settlement_id": "S-2", "settled_on": date(2026, 11, 2), "amount": Decimal("10.00"),
         "currency": "USD", "lines": None},
    ]  # fmt: skip
    assert upload_rows(SOURCE, rows[:1])[0]["lines"] == 3
    assert keyed(SOURCE).identity_key == ("entity_id", "settlement_id")
    assert keyed(keyed(SOURCE)) == keyed(SOURCE)
    table_source = BY_ID["t3_stripe_bank_bai2_us01"].sources[0]
    assert table_source.source_id == "stripe_payouts"  # a table source keeps its own key (see keyed's first line)


def _match_set() -> MatchSet:
    """The bank template with the upload source on side b, its scope dropped."""
    template = BY_ID["t3_stripe_bank_bai2_us01"]
    sources = tuple(b.model_copy(update={"source_id": SOURCE.source_id, "scope": None}) if b.role.value == "b" else b
                    for b in template.sources)  # fmt: skip
    return template.model_copy(update={"match_set_id": "t3_card_settlements", "sources": sources})


def test_a_runs_upload_source_rows_become_items_and_a_row_uploaded_again_is_a_correction() -> None:
    match_set = _match_set()

    def run(rows: list[dict[str, Any]], state: State, run_id: str) -> Any:
        typed = SourceRows(keyed(SOURCE), upload_rows(SOURCE, rows), 1)
        return plan_run(match_set, "US01", [typed], state, run_id=run_id, at=AT, as_of=AT.date(), calendars=CALENDARS)

    first = run([row("u1", 2, values("S-1")), row("u1", 3, values("S-2"))], State(), "r1")
    versions = {v["source_key"]: v for v in first.item_versions}
    assert sorted(versions) == ['["US01","S-1"]', '["US01","S-2"]']  # the entity first in each identity
    assert {v["data_source_id"] for v in first.item_versions} == {SOURCE.source_id}
    state = applied(State(), first)

    again = run(
        [row("u1", 2, values("S-1")), row("u1", 3, values("S-2")),
         row("u2", 2, values("S-1", "11.00"), at=datetime(2026, 11, 4, tzinfo=UTC))],
        state,
        "r2",
    )  # fmt: skip
    corrected = [v for v in again.item_versions if v["source_key"] == '["US01","S-1"]']
    assert [v["item_version"] for v in corrected] == [2]  # S-1 uploaded again with another amount: version 2
    assert all(v["source_key"] != '["US01","S-2"]' for v in again.item_versions)  # unchanged: nothing new
