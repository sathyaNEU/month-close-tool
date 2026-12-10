"""A match set's results through the read path (Stage 15b), over the rows a matching run's plan writes.

- **Items:** a page at a time, each with its current version's fields, dates as ISO dates; filtered by status, side,
  currency, dates, amounts and the start of the reference; sorted; the first page with the totals of all the filter
  finds, by currency.
- **Groups:** the latest changed first, by status; a group with its members, each with its item as it is now.
- **History:** an item's moves, in the order the runs made them.
- **Who reads:** ``matching.read`` in the entity; nothing of another entity, and no group or item of it, is visible.
"""

from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import PREPARER, h, set_up
from sqlalchemy import Engine

from close_contracts.default_sources import DEFAULT_SOURCES
from close_contracts.personal import TEST_KEY, Tokenizer
from close_contracts.query import QueryableTable
from close_contracts.queryable import MATCH_GROUP_ITEMS, MATCH_GROUPS, MATCH_ITEM_STATE_LOG, MATCH_ITEMS
from close_contracts.templates import BY_ID
from close_datagen.generate import generate
from close_datagen.profiles import PROFILES
from close_datagen.world import CALENDARS
from close_engine.reference.match_run import Plan, SourceRows, State, plan_run
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
MATCHER, REVIEWER, EU_MATCHER = "7401", "7402", "7403"
US_SET = "t3_stripe_bank_bai2_us01"  # Stripe payouts to BAI2 credits in US01: three automatic pairs on tiny
SOURCES = {s.source_id: s for s in DEFAULT_SOURCES}
AT = datetime(2026, 10, 1, 9, tzinfo=UTC)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
BASE = f"/api/v1/matching/sets/{US_SET}"


def _plan() -> Plan:
    match_set = BY_ID[US_SET]
    landing = copy.deepcopy(generate(11, PROFILES["tiny"], "results", tokenizer=Tokenizer(TEST_KEY)).rows)
    sources = [
        SourceRows(SOURCES[b.source_id], landing.get(SOURCES[b.source_id].landing_table, []), 7)
        for b in match_set.sources
    ]
    return plan_run(
        match_set, "US01", sources, State(), run_id="r1", at=AT, as_of=date(2026, 10, 1), calendars=CALENDARS
    )


PLAN = _plan()


def readable(table: QueryableTable, rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Rows as the read path reads them: dates as ISO strings, timestamps as microseconds since the epoch."""
    out = []
    for row in rows:
        shown: dict[str, Any] = {}
        for c in table.columns:
            value = row.get(c.name)
            if value is not None and c.stored == "date":
                value = value.isoformat()
            elif value is not None and c.stored == "timestamp":
                value = (value - EPOCH) // timedelta(microseconds=1)
            shown[c.name] = value
        out.append(shown)
    return out


@pytest.fixture
def results(engine: Engine, lake: ReferenceBackend) -> Plan:
    set_up(engine)
    assign(engine, MATCHER, "match_preparer", "US01")
    assign(engine, REVIEWER, "match_approver", "US01")
    assign(engine, EU_MATCHER, "match_preparer", "EU01")
    lake.load(MATCH_ITEMS.key, readable(MATCH_ITEMS, PLAN.items))
    lake.load(MATCH_GROUPS.key, readable(MATCH_GROUPS, PLAN.groups))
    lake.load(MATCH_GROUP_ITEMS.key, readable(MATCH_GROUP_ITEMS, PLAN.group_items))
    lake.load(MATCH_ITEM_STATE_LOG.key, readable(MATCH_ITEM_STATE_LOG, PLAN.state_log))
    return PLAN


def _every(client: TestClient, url: str, user: str = MATCHER) -> tuple[list[dict[str, Any]], Any]:
    """Every row of a listing, following its cursors, and the first page's totals."""
    rows: list[dict[str, Any]] = []
    first = client.get(url, headers=h(user))
    assert first.status_code == 200, first.text
    body = first.json()
    rows.extend(body["items"])
    while body["next_cursor"]:
        page = client.get(f"{url}&cursor={body['next_cursor']}", headers=h(user))
        assert page.status_code == 200, page.text
        body = page.json()
        assert body.get("totals") is None  # an item list's totals come with its first page only
        rows.extend(body["items"])
    return rows, first.json().get("totals")


def test_a_match_sets_items_a_page_at_a_time_with_the_totals_of_all_the_filter_finds(
    client: TestClient, results: Plan
) -> None:
    rows, totals = _every(client, f"{BASE}/items?entity_id=US01&page_size=4")
    assert sorted(r["item_id"] for r in rows) == sorted(r["item_id"] for r in results.items)
    assert [r["transaction_date"] for r in rows] == sorted(r["transaction_date"] for r in rows)  # the default order
    by_currency = Counter(r["currency"] for r in results.items)
    amounts = Counter[str]()
    for r in results.items:
        amounts[r["currency"]] += r["amount_minor"]
    assert totals == [{"currency": c, "items": by_currency[c], "amount_minor": amounts[c]} for c in sorted(by_currency)]
    one = next(r for r in rows if r["status"] == "matched")
    planned = next(r for r in results.items if r["item_id"] == one["item_id"])
    assert one["transaction_date"] == planned["transaction_date"].isoformat()
    assert one["amount_minor"] == planned["amount_minor"]
    assert one["source_key"] == planned["source_key"]
    assert one["updated_at"] == AT.isoformat()
    assert one["group_id"] == planned["group_id"]


def test_items_are_filtered_and_sorted_as_asked(client: TestClient, results: Plan) -> None:
    matched, _ = _every(client, f"{BASE}/items?entity_id=US01&status=matched")
    assert matched
    assert {r["item_id"] for r in matched} == {r["item_id"] for r in results.items if r["status"] == "matched"}
    side_b, _ = _every(client, f"{BASE}/items?entity_id=US01&role=b&status=open&status=matched")
    assert {r["item_id"] for r in side_b} == {
        r["item_id"] for r in results.items if r["role"] == "b" and r["status"] in {"open", "matched"}
    }
    first = min(r["transaction_date"] for r in results.items)
    on_first, _ = _every(client, f"{BASE}/items?entity_id=US01&from_date={first}&to_date={first}")
    assert on_first
    assert {r["transaction_date"] for r in on_first} == {first.isoformat()}
    largest = max(r["amount_minor"] for r in results.items)
    biggest, totals = _every(client, f"{BASE}/items?entity_id=US01&min_amount={largest}&max_amount={largest}")
    assert {r["amount_minor"] for r in biggest} == {largest}
    assert sum(t["items"] for t in totals) == len(biggest)
    reference = next(r["reference"] for r in results.items if r["reference"])
    found, _ = _every(client, f"{BASE}/items?entity_id=US01&reference={reference[:6]}")
    assert found
    assert all(r["reference"].startswith(reference[:6]) for r in found)
    by_amount, _ = _every(client, f"{BASE}/items?entity_id=US01&sort=amount_minor&descending=true")
    assert [r["amount_minor"] for r in by_amount] == sorted((r["amount_minor"] for r in by_amount), reverse=True)


def test_groups_the_latest_changed_first_and_a_group_with_its_members(client: TestClient, results: Plan) -> None:
    rows, _ = _every(client, f"{BASE}/groups?entity_id=US01&status=active")
    assert {g["group_id"] for g in rows} == {g["group_id"] for g in results.groups if g["status"] == "active"}
    assert all(g["entity_id"] == "US01" and g["item_count"] >= 2 for g in rows)
    found = client.get(f"{BASE}/groups/{rows[0]['group_id']}?entity_id=US01", headers=h(REVIEWER))
    assert found.status_code == 200, found.text
    detail = found.json()
    assert detail["group"]["group_id"] == rows[0]["group_id"]
    assert len(detail["members"]) == detail["group"]["item_count"]
    for member in detail["members"]:
        assert member["item"]["group_id"] == rows[0]["group_id"]
        assert member["item"]["status"] == "matched"
        assert member["amount_minor"] == member["item"]["amount_minor"]


def test_an_items_history_in_the_order_the_runs_made_its_moves(client: TestClient, results: Plan) -> None:
    item = next(r for r in results.items if r["status"] == "matched")
    found = client.get(f"{BASE}/items/{item['item_id']}/history?entity_id=US01", headers=h(MATCHER))
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["item"]["item_id"] == item["item_id"]
    planned = [
        (m["from_status"], m["to_status"], m["reason"]) for m in results.state_log if m["item_id"] == item["item_id"]
    ]
    assert [(m["from_status"], m["to_status"], m["reason"]) for m in body["moves"]] == planned
    assert all(m["at"] == AT.isoformat() for m in body["moves"])


def test_results_need_matching_read_in_the_entity_and_show_nothing_of_another(
    client: TestClient, results: Plan
) -> None:
    item = results.items[0]["item_id"]
    group = results.groups[0]["group_id"]
    for url in (
        f"{BASE}/items?entity_id=US01",
        f"{BASE}/groups?entity_id=US01",
        f"{BASE}/groups/{group}?entity_id=US01",
        f"{BASE}/items/{item}/history?entity_id=US01",
    ):
        assert client.get(url, headers=h(EU_MATCHER)).status_code == 404, url  # US01 isn't theirs
        assert client.get(url, headers=h(PREPARER)).status_code == 403, url  # a journal preparer reads no matching
    eu, _ = _every(client, f"{BASE}/items?entity_id=EU01", user=EU_MATCHER)
    assert eu == []  # the match set's US01 items aren't EU01's
    assert client.get(f"{BASE}/groups/{group}?entity_id=EU01", headers=h(EU_MATCHER)).status_code == 404
    assert client.get(f"{BASE}/items/{item}/history?entity_id=EU01", headers=h(EU_MATCHER)).status_code == 404
    assert client.get(f"{BASE}/groups/nope?entity_id=US01", headers=h(MATCHER)).status_code == 404
