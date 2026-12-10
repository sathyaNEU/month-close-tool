"""Reconciliations supported by a match set (Gate 15e-3).

- **The supporting balance** is the profile's side's items open at the period's end, in the reconciliation's entity
  and currency: dated on or before it, and still unmatched, or matched by a match that cleared after it. Items dated
  after it, voided, on the other side, in another entity, or cleared by its end aren't counted; items in another
  currency are counted apart. A profile may negate the total to its account's sign.
- **One version:** a refresh pins the version of ``match.items`` it reads, and the reconciliation's list of the items
  it counted is read again at that version, however the match set has moved since.
- **It can't be typed in,** and a balance that moved sends a signed-off reconciliation back to open.
- **Before the match set has run** in the entity, there is no supporting balance; and a reconciliation not supported
  by a match set lists no matching items.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import AUDITOR, CONTROLLER, OUTSIDER, PERIOD, PREPARER, activate, h, open_period, set_up
from sqlalchemy import Engine, text
from test_matching_results import readable
from test_reconciliations import PEOPLE, RC, gl

from close_app import api_models
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import MatchingSupport, ReconProfile, ReconProfiles
from close_contracts.queryable import MATCH_ITEMS
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
MS = "t3_stripe_bank_bai2_us01"
PROFILES = ReconProfiles(
    profiles_id="matching_reconciliations",
    name="Reconciliations from matching",
    profiles=(
        ReconProfile(profile_id="clearing", name="PSP clearing", account="1110", supporting="match_set",
                     matching=MatchingSupport(match_set_id=MS, side="a"), **PEOPLE),
        ReconProfile(profile_id="payable", name="Owed to the bank", account="2010", supporting="match_set",
                     matching=MatchingSupport(match_set_id=MS, side="a", negate=True), **PEOPLE),
        ReconProfile(profile_id="cash", name="Cash", account="1010", **PEOPLE),
    ),
)  # fmt: skip


def item(item_id: str, status: str, on: str, amount: int, **more: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "match_set_id": MS, "item_id": item_id, "entity_id": "US01", "data_source_id": "stripe_payouts", "role": "a",
        "item_version": 1, "status": status, "group_id": "g-" + item_id if status == "matched" else None,
        "suggestion_group_id": None, "updated_run_id": "r1", "updated_at": datetime(2026, 10, 5, tzinfo=UTC),
        "currency": "USD", "amount_minor": amount, "transaction_date": date.fromisoformat(on), "value_date": None,
        "reference": f"po_{item_id}", "cleared_on": None,
    }  # fmt: skip
    for k, v in more.items():
        row[k] = date.fromisoformat(v) if k == "cleared_on" and v is not None else v
    return row


ITEMS = [
    item("a1", "open", "2026-09-20", 1_000),
    item("a2", "matched", "2026-09-25", 2_000, cleared_on="2026-10-02"),  # cleared after the period's end: counted
    item("a3", "matched", "2026-09-10", 500, cleared_on="2026-09-12"),  # cleared within it
    item("a4", "open", "2026-10-05", 700),  # after the period's end
    item("a5", "voided", "2026-09-15", 300),
    item("a6", "in_transit", "2026-09-29", 300, currency="EUR"),  # another currency: counted apart
    item("a7", "held", "2026-09-05", 50),
    item("a8", "matched", "2026-09-01", 80),  # matched before V015: no clearing date, so cleared
    item("b1", "open", "2026-09-21", 999, role="b", data_source_id="bai2_bank"),  # the other side
    item("u1", "open", "2026-09-21", 400, entity_id="UK01"),  # another entity
]


def matching_run(engine: Engine, entity: str = "US01") -> None:
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO config_snapshots (snapshot_hash, purpose, configuration_hash, entity_id, content, "
                "created_by) VALUES (:h, 'matching', :h, :e, '{}'::jsonb, 't') ON CONFLICT DO NOTHING"
            ),
            {"h": "e" * 64, "e": entity},
        )
        tx.execute(
            text(
                "INSERT INTO matching_runs (run_id, match_set_id, match_set_version, entity_id, requested_by, "
                "snapshot_hash, configuration_hash, status, items, matched, suggested, in_transit, open, digest, "
                "totals, settled_at) VALUES (:id, :ms, 1, :e, 't', :h, :h, 'succeeded', 10, 3, 0, 1, 6, :h, "
                "'{}'::jsonb, clock_timestamp())"
            ),
            {"id": uuid.uuid4(), "ms": MS, "e": entity, "h": "e" * 64},
        )


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> ReferenceBackend:
    set_up(engine)
    for period in (PERIOD, "2026-10"):
        open_period(engine, period=period)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(lake)
    lake.load(MATCH_ITEMS.key, readable(MATCH_ITEMS, ITEMS))
    return lake


def refresh(client: TestClient, profile_id: str) -> dict[str, Any]:
    r = client.post(f"{RC}/US01/{PERIOD}/{profile_id}:refresh", headers=h(PREPARER))
    assert r.status_code == 200, r.text
    out: dict[str, Any] = described(api_models.Reconciliation, r.json())
    return out


def listed(client: TestClient, profile_id: str, section: str, user: str = AUDITOR) -> list[str]:
    ids: list[str] = []
    url = f"{RC}/US01/{PERIOD}/{profile_id}/matching-items?section={section}"
    body: dict[str, Any] = {"next_cursor": None}
    while True:
        cursor = body["next_cursor"]
        r = client.get(url + (f"&cursor={cursor}" if cursor else ""), headers=h(user))
        assert r.status_code == 200, r.text
        body = described(api_models.ReconMatchingItemPage, r.json())
        ids += [i["item_id"] for i in body["items"]]
        if not body["next_cursor"]:
            return ids


def test_the_supporting_balance_is_the_sides_items_open_at_the_periods_end(
    client: TestClient, engine: Engine, ready: ReferenceBackend
) -> None:
    assert client.post(RC, json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER)).status_code == 201
    before = refresh(client, "clearing")
    assert before["supporting_minor"] is None  # the match set hasn't run in US01
    assert before["matching_support"] == {"match_set_id": MS, "side": "a", "negate": False}
    matching_run(engine)
    found = refresh(client, "clearing")
    assert found["supporting_minor"] == 1_000 + 2_000 + 50
    read = found["matching_read"]
    assert (read["version"], read["open_items"], read["open_minor"]) == (0, 2, 1_050)
    assert (read["cleared_items"], read["cleared_minor"], read["other_currencies"]) == (1, 2_000, {"EUR": 1})
    assert read["period_end"] == "2026-09-30"
    assert "3 items open at 2026-09-30; 1 in other currencies left out" in found["supporting_note"]
    assert refresh(client, "payable")["supporting_minor"] == -3_050  # negated to the account's sign
    assert listed(client, "clearing", "open") == ["a7", "a1"]  # the oldest first
    assert listed(client, "clearing", "cleared") == ["a2"]
    page = client.get(f"{RC}/US01/{PERIOD}/clearing/matching-items", headers=h(AUDITOR)).json()["items"]
    assert [(i["item_id"], i["age_days"]) for i in page] == [("a7", 25), ("a1", 10)]


def test_the_list_is_read_at_the_version_the_refresh_read(
    client: TestClient, engine: Engine, ready: ReferenceBackend
) -> None:
    client.post(RC, json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER))
    matching_run(engine)
    refresh(client, "clearing")
    moved = [r for r in ITEMS if r["item_id"] != "a1"]
    moved.append(item("a1", "matched", "2026-09-20", 1_000, cleared_on="2026-10-03"))
    ready.load(MATCH_ITEMS.key, readable(MATCH_ITEMS, moved))  # the next run matched a1 after the period's end
    assert listed(client, "clearing", "open") == ["a7", "a1"]  # still the version the refresh read
    again = refresh(client, "clearing")
    assert (again["supporting_minor"], again["matching_read"]["version"]) == (3_050, 1)  # a1 open at the end still
    assert listed(client, "clearing", "open") == ["a7"]
    assert listed(client, "clearing", "cleared") == ["a1", "a2"]  # the oldest first


def test_it_cant_be_typed_in_and_only_a_match_sets_reconciliation_lists_items(
    client: TestClient, engine: Engine, ready: ReferenceBackend
) -> None:
    client.post(RC, json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER))
    matching_run(engine)
    refresh(client, "clearing")
    typed = client.post(f"{RC}/US01/{PERIOD}/clearing:support", json={"supporting_minor": 1, "note": "x"},
                        headers=h(PREPARER))  # fmt: skip
    assert typed.status_code == 409, typed.text
    other = client.get(f"{RC}/US01/{PERIOD}/cash/matching-items", headers=h(AUDITOR))
    assert (other.status_code, other.json()) == (200, {"items": [], "next_cursor": None, "version": None})
    assert client.get(f"{RC}/US01/{PERIOD}/clearing/matching-items", headers=h(OUTSIDER)).status_code == 404  # unseen
    bad = client.get(f"{RC}/US01/{PERIOD}/clearing/matching-items?section=all", headers=h(AUDITOR))
    assert bad.status_code == 422
