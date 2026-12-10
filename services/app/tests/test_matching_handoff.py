"""Picked items handed on from matching (Gate 15e-3).

- **To a reconciliation:** the picks become one reconciling item of their total on a reconciliation of the period, its
  reference naming them and its day the earliest of theirs, by its preparer; each pick is linked to it.
- **To a journal:** a draft from a journal template with a line per pick to the account named and one balancing line,
  in the picks' currency, its source ``matching``; each pick is linked to it.
- **Never twice:** an item linked to a listed reconciling item, or to a journal not cancelled, is refused for another
  until that one lets it go; and a reconciliation whose supporting balance is the match set's items takes none of them.
- **The picks are checked:** at the version seen, not voided, in one currency, found in the entity; the person must
  read matching there and may do the step; each is audited and replays under its key.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, date, datetime
from typing import Any

import pytest
from apptestkit import assign, described
from fastapi.testclient import TestClient
from journalkit import CONTROLLER, PERIOD, PREPARER, activate, h, open_period, set_up
from sqlalchemy import Engine, text
from test_matching_results import readable
from test_reconciliations import PEOPLE, RC, gl

from close_app import api_models
from close_app.errors import Problem
from close_app.identity import Principal
from close_app.matching import handoff
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import MatchingSupport, ReconProfile, ReconProfiles
from close_contracts.queryable import MATCH_ITEMS
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
MS = "t3_stripe_bank_bai2_us01"
BASE = f"/api/v1/matching/sets/{MS}"
NO_MATCHING = "7499"  # a journal preparer in US01 who doesn't read matching
PROFILES = ReconProfiles(
    profiles_id="handoff_reconciliations",
    name="Hand-off reconciliations",
    profiles=(
        ReconProfile(profile_id="clearing", name="PSP clearing", account="1110", **PEOPLE),
        ReconProfile(
            profile_id="in_transit",
            name="Payouts in transit",
            account="1120",
            supporting="match_set",
            matching=MatchingSupport(match_set_id=MS, side="a"),
            **PEOPLE,
        ),
    ),
)


def item(item_id: str, status: str, on: str, amount: int, **more: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "match_set_id": MS, "item_id": item_id, "entity_id": "US01", "data_source_id": "stripe_payouts", "role": "a",
        "item_version": 1, "status": status, "group_id": None, "suggestion_group_id": None, "updated_run_id": "r1",
        "updated_at": datetime(2026, 10, 5, tzinfo=UTC), "currency": "USD", "amount_minor": amount,
        "transaction_date": date.fromisoformat(on), "value_date": None, "reference": f"po_{item_id}",
        "cleared_on": None,
    }  # fmt: skip
    return row | more


ITEMS = [
    item("a1", "open", "2026-09-20", 1_000),
    item("a2", "open", "2026-09-12", 2_000, item_version=2),
    item("a3", "voided", "2026-09-15", 300),
    item("a4", "open", "2026-09-16", 400, currency="EUR"),
    item("a5", "open", "2026-09-18", -250),
]


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> None:
    set_up(engine)
    open_period(engine, period=PERIOD)
    assign(engine, PREPARER, "match_preparer", "US01")  # reads matching where they prepare
    assign(engine, NO_MATCHING, "journal_preparer", "US01")
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(lake)
    lake.load(MATCH_ITEMS.key, readable(MATCH_ITEMS, ITEMS))


def picks(*ids: str) -> list[dict[str, Any]]:
    versions = {r["item_id"]: r["item_version"] for r in ITEMS}
    return [{"item_id": i, "item_version": versions[i]} for i in ids]


def to_recon(client: TestClient, *ids: str, user: str = PREPARER, **more: Any) -> Any:
    body = {"entity_id": "US01", "period": PERIOD, "profile_id": "clearing", "kind": "timing",
            "description": "Payouts in transit at the month's end", "expected_clear_on": "2026-10-05",
            "items": picks(*ids)} | more  # fmt: skip
    return client.post(f"{BASE}/to-reconciliation", json=body, headers=h(user))


def to_journal(client: TestClient, *ids: str, user: str = PREPARER, **more: Any) -> Any:
    body = {"entity_id": "US01", "template_id": "sample_standard_journal", "accounting_date": "2026-09-30",
            "description": "Payout fees written off", "account": "6030", "offset_account": "1110",
            "offset_dimensions": {"psp": "stripe"}, "items": picks(*ids)} | more  # fmt: skip
    return client.post(f"{BASE}/to-journal", json=body, headers=h(user))


def links(client: TestClient, item_id: str) -> list[dict[str, Any]]:
    r = client.get(f"{BASE}/items/{item_id}/links?entity_id=US01", headers=h(PREPARER))
    assert r.status_code == 200, r.text
    found: list[dict[str, Any]] = described(api_models.MatchingItemLinks, r.json())["items"]
    return found


def test_picked_items_become_one_reconciling_item_linked_to_them(
    client: TestClient, engine: Engine, ready: None
) -> None:
    assert client.post(RC, json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER)).status_code == 201
    made = to_recon(client, "a1", "a2", "a5")
    assert made.status_code == 201, made.text
    out = described(api_models.MatchingToReconciliation, made.json())
    assert (out["items"], out["amount_minor"]) == (3, 1_000 + 2_000 - 250)
    assert (out["reconciliation"]["item_count"], out["reconciliation"]["items_minor"]) == (1, 2_750)
    detail = client.get(f"{RC}/US01/{PERIOD}/clearing", headers=h(CONTROLLER)).json()
    [listed] = [i for i in detail["items"] if not i["removed"]]
    assert (listed["kind"], listed["arose_on"], listed["reference"]) == ("timing", "2026-09-12", "po_a1, po_a2, po_a5")
    assert [(link["kind"], link["live"], link["profile_id"]) for link in links(client, "a1")] == [
        ("reconciliation", True, "clearing")
    ]
    again = to_recon(client, "a1")
    assert again.status_code == 409, again.text
    assert "handed on already" in again.text
    removed = client.post(f"{RC}/US01/{PERIOD}/clearing/items/{out['recon_item_id']}:remove", headers=h(PREPARER))
    assert removed.status_code == 200, removed.text
    assert links(client, "a1")[0]["live"] is False
    assert to_recon(client, "a1").status_code == 201  # the item was let go
    twice = to_recon(client, "a5", profile_id="in_transit")
    assert twice.status_code == 422, twice.text  # its supporting balance counts the match set's items
    assert "counts the match set's items already" in twice.text
    audited = text("SELECT payload FROM audit_events WHERE action = 'matching.to_reconciliation' ORDER BY seq")
    with engine.connect() as conn:
        actions = conn.execute(audited).scalars().all()
    assert [a["items"] for a in actions] == [["a1", "a2", "a5"], ["a1"]]


def test_picked_items_become_a_draft_journal_with_a_line_each_and_one_balancing_line(
    client: TestClient, ready: None
) -> None:
    made = to_journal(client, "a1", "a5")
    assert made.status_code == 201, made.text
    journal = made.json()
    assert (journal["status"], journal["source"]) == ("draft", "matching")
    lines = [(ln["account"], ln["side"], ln["amount_minor"]) for ln in journal["lines"]]
    assert lines == [("6030", "DR", 1_000), ("6030", "CR", 250), ("1110", "CR", 750)]
    assert [(link["kind"], link["ref"], link["detail"]) for link in links(client, "a5")] == [
        ("journal", journal["journal_id"], "draft")
    ]
    assert to_journal(client, "a1").status_code == 409  # held by the draft
    etag = client.get(f"/api/v1/journals/{journal['journal_id']}", headers=h(PREPARER)).headers["ETag"]
    cancelled = client.post(f"/api/v1/journals/{journal['journal_id']}:cancel", headers=h(PREPARER, etag))
    assert cancelled.status_code == 200, cancelled.text
    assert to_journal(client, "a1").status_code == 201  # a cancelled journal lets it go
    same = to_journal(client, "a2", account="1110")
    assert same.status_code == 422  # the two accounts are one


def test_the_picks_are_checked_and_so_is_who_hands_them_on(client: TestClient, ready: None) -> None:
    moved = to_journal(client, "a1", items=[{"item_id": "a1", "item_version": 2}])
    assert moved.status_code == 409  # a1 is at version 1, not the version named
    assert to_journal(client, "a3").status_code == 409  # voided
    assert to_journal(client, "a1", "a4").status_code == 422  # USD and EUR
    assert to_journal(client, items=[{"item_id": "nope", "item_version": 1}]).status_code == 404
    many = [{"item_id": f"x{i}", "item_version": 1} for i in range(101)]
    assert to_journal(client, items=many).status_code == 422
    assert to_journal(client, "a1", user=NO_MATCHING).status_code in {403, 404}  # doesn't read matching
    assert to_recon(client, "a1", user=CONTROLLER).status_code in {403, 404}  # not the reconciliation's preparer


def test_two_hand_offs_of_one_item_at_once_link_it_once(client: TestClient, engine: Engine, ready: None) -> None:
    """Hand-offs of a match set's items in an entity take turns: the second waits for the first to commit, then finds
    the item held. Without the turn, each found it free before the other committed, and both linked it."""
    assert client.post(RC, json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER)).status_code == 201
    preparer = Principal(PREPARER, "p@x", "p", frozenset({"US01"}))
    picked = handoff.Picked(MS, "US01", (ITEMS[0],), "USD")
    linked = threading.Event()

    def hand_on(description: str) -> None:
        with engine.begin() as tx:
            handoff.to_reconciliation(
                tx, picked, period=PERIOD, profile_id="clearing", kind="timing", description=description,
                expected_clear_on=date(2026, 10, 5), p=preparer, request_id=None,
            )  # fmt: skip
            if description == "first":
                linked.set()
                time.sleep(0.5)  # the second waits for its turn here; it used to find the item free now

    first = threading.Thread(target=hand_on, args=("first",))
    first.start()
    assert linked.wait(10)
    with pytest.raises(Problem) as refused:
        hand_on("second")
    first.join(10)
    assert (refused.value.status, refused.value.title) == (409, "An item is handed on already")
    held = text("SELECT count(*) FROM reconciliation_item_matches WHERE match_set_id = :ms AND match_item_id = 'a1'")
    with engine.connect() as conn:
        assert conn.execute(held, {"ms": MS}).scalar_one() == 1
