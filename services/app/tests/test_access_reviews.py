"""Access reviews (Stage 11a, ADR-0024): every assignment in scope becomes an item, decided by someone accountable in
its scope and never by its own user; closing revokes exactly what was marked, and only once everything is decided."""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import AUDITOR, CONTROLLER, OUTSIDER, PREPARER, h, set_up
from sqlalchemy import Engine, text

pytestmark = pytest.mark.pg

ADMIN, ADMIN_2, EU_CONTROLLER = "7091", "7092", "7093"
URL = "/api/v1/access-reviews"


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)  # journalkit's roles in US01, and an EU01 preparer
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assign(engine, ADMIN_2, "platform_admin", "GLOBAL")
    assign(engine, EU_CONTROLLER, "controller", "EU01")


def open_review(client: TestClient, scopes: list[str], user: str = ADMIN) -> Any:
    return client.post(URL, json={"scopes": scopes, "due_on": "2026-12-31"}, headers=h(user))


def item_of(review: dict[str, Any], user_id: str, scope: str = "US01") -> dict[str, Any]:
    return next(i for i in review["items"] if i["user_id"] == user_id and i["scope"] == scope)


def decide(client: TestClient, review: dict[str, Any], item: dict[str, Any], user: str, decision: str,
           reason: str | None = None) -> Any:  # fmt: skip
    url = f"{URL}/{review['review_id']}/items/{item['assignment_id']}:decide"
    return client.post(url, json={"decision": decision, "reason": reason}, headers=h(user))


def active(engine: Engine, user_id: str, scope: str) -> bool:
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT 1 FROM role_assignments WHERE user_id = :u AND scope = :s AND revoked_at IS NULL"),
            {"u": user_id, "s": scope},
        ).first()
    return found is not None


def test_a_review_lists_every_assignment_in_scope_and_only_an_admin_opens_one_at_a_time(
    client: TestClient, engine: Engine, ready: None
) -> None:
    assert open_review(client, ["US01"], user=CONTROLLER).status_code == 403
    r = open_review(client, ["US01", "GLOBAL"])
    assert r.status_code == 201, r.text
    review = r.json()
    with engine.connect() as conn:
        expected = conn.execute(
            text("SELECT count(*) FROM role_assignments WHERE revoked_at IS NULL AND scope IN ('US01', 'GLOBAL')")
        ).scalar_one()
    assert review["item_count"] == expected == len(review["items"])  # the admin sees every item
    assert {i["scope"] for i in review["items"]} == {"US01", "GLOBAL"}  # nothing of EU01
    assert review["undecided"] == expected
    assert open_review(client, ["EU01"]).status_code == 409  # one open review at a time
    listed = client.get(URL, headers=h(AUDITOR)).json()["items"]
    assert [x["review_id"] for x in listed] == [review["review_id"]]


def test_reviewers_decide_their_scope_never_their_own_access_and_a_revocation_needs_a_reason(
    client: TestClient, ready: None
) -> None:
    review = open_review(client, ["US01", "GLOBAL", "EU01"]).json()
    seen = client.get(f"{URL}/{review['review_id']}", headers=h(CONTROLLER)).json()
    mine = item_of(seen, CONTROLLER)
    assert mine["may_decide"] is False  # one's own access
    assert decide(client, review, mine, CONTROLLER, "keep").status_code == 409  # separation of duties
    preparer = item_of(seen, PREPARER)
    assert preparer["may_decide"] is True
    assert decide(client, review, preparer, CONTROLLER, "revoke").status_code == 422  # no reason
    r = decide(client, review, preparer, CONTROLLER, "revoke", "left the team")
    assert r.status_code == 200, r.text
    assert item_of(r.json(), PREPARER)["decision"] == "revoke"
    admin_item = item_of(review, ADMIN_2, "GLOBAL")
    assert decide(client, review, admin_item, CONTROLLER, "keep").status_code == 403  # GLOBAL isn't theirs
    assert decide(client, review, admin_item, ADMIN, "keep").status_code == 200  # another admin's access
    eu = client.get(f"{URL}/{review['review_id']}", headers=h(EU_CONTROLLER)).json()
    assert {i["scope"] for i in eu["items"]} == {"EU01"}  # each reviewer sees their own scope
    assert decide(client, review, item_of(review, OUTSIDER, "EU01"), CONTROLLER, "keep").status_code == 403


def test_closing_revokes_exactly_what_was_marked_and_waits_for_every_decision(
    client: TestClient, engine: Engine, ready: None
) -> None:
    review = open_review(client, ["US01", "GLOBAL"]).json()
    close = f"{URL}/{review['review_id']}:close"
    assert client.post(close, headers=h(ADMIN)).status_code == 409  # undecided items
    for item in review["items"]:
        if item["scope"] == "GLOBAL":
            decider = ADMIN_2 if item["user_id"] == ADMIN else ADMIN  # never one's own
        elif item["user_id"] == CONTROLLER:
            continue  # the controller's own access: left for another US01 controller, below
        else:
            decider = CONTROLLER
        decision, reason = ("revoke", "no longer approves") if item["user_id"] == AUDITOR else ("keep", None)
        assert decide(client, review, item, decider, decision, reason).status_code == 200, item
    undecided = client.get(f"{URL}/{review['review_id']}", headers=h(ADMIN)).json()["undecided"]
    assert undecided == 1  # the controller's own: only another US01 reviewer may decide it
    assign(engine, "7094", "controller", "US01")
    controller_item = item_of(review, CONTROLLER)
    assert decide(client, review, controller_item, "7094", "keep").status_code == 200
    r = client.post(close, headers=h(ADMIN))
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["revoked"]) == ("closed", 1)
    assert not active(engine, AUDITOR, "US01")
    assert active(engine, PREPARER, "US01")
    assert active(engine, CONTROLLER, "US01")
    with engine.connect() as conn:
        revoked = conn.execute(
            text("SELECT actor, payload FROM audit_events WHERE action = 'access.revoke' ORDER BY seq DESC LIMIT 1")
        ).one()
    assert revoked.actor == CONTROLLER  # recorded as the reviewer who decided it
    assert revoked.payload["reason"] == "no longer approves"
    assert decide(client, review, item_of(review, PREPARER), CONTROLLER, "revoke", "late").status_code == 409
    assert open_review(client, ["EU01"]).status_code == 201  # closed: another can open
