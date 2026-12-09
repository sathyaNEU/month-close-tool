"""What the UI reads (Stage 9a): whoami's permissions, journal pages and the approvals inbox, the editor's setup,
the people directory, and every described response checked against its description."""

from __future__ import annotations

import base64
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from journalkit import (
    APPROVER_1,
    APPROVER_2,
    APPROVER_3,
    CONTROLLER,
    OUTSIDER,
    PREPARER,
    PREPARER_2,
    create,
    h,
    moved,
    open_period,
    set_up,
)
from pydantic import BaseModel
from sqlalchemy import Engine

from close_app import api_models
from close_contracts.samples.journal_workflow import SAMPLE_TEMPLATES

pytestmark = pytest.mark.pg
TWO_LEVELS = (("5020", "DR", 2_000_000), ("2410", "CR", 2_000_000))


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)
    open_period(engine)


def _ids(items: list[dict[str, Any]]) -> list[str]:
    return [i["journal_id"] for i in items]


def _awaiting(client: TestClient, user: str) -> list[str]:
    r = client.get("/api/v1/journals?awaiting=me", headers=h(user))
    assert r.status_code == 200, r.text
    return _ids(r.json()["items"])


def test_whoami_lists_the_actions_held_in_each_scope(client: TestClient, ready: None) -> None:
    me = client.get("/api/v1/whoami", headers=h(PREPARER)).json()
    assert me["permissions"] == {
        "US01": ["close.prepare", "config.read", "journal.prepare", "journal.read"],
    }
    boss = client.get("/api/v1/whoami", headers=h(APPROVER_2)).json()
    assert {"journal.approve.l1", "journal.approve.l2"} <= set(boss["permissions"]["US01"])
    assert "journal.approve.l3" not in boss["permissions"]["US01"]


def test_journal_list_pages_by_cursor_without_gaps_or_repeats(client: TestClient, ready: None) -> None:
    made = [create(client) for _ in range(5)]
    everything = client.get("/api/v1/journals", headers=h(PREPARER)).json()
    assert everything["next_cursor"] is None
    assert [j["number"] for j in everything["items"]] == sorted((j["number"] for j in made), reverse=True)
    seen: list[str] = []
    url = "/api/v1/journals?limit=2"
    while True:
        page = client.get(url, headers=h(PREPARER)).json()
        assert len(page["items"]) <= 2
        seen += _ids(page["items"])
        if page["next_cursor"] is None:
            break
        url = f"/api/v1/journals?limit=2&cursor={page['next_cursor']}"
    assert seen == _ids(everything["items"])
    exact = client.get("/api/v1/journals?limit=5", headers=h(PREPARER)).json()
    assert len(exact["items"]) == 5
    assert exact["next_cursor"] is None  # a full last page says so, rather than leading to an empty one


def test_a_cursor_works_only_for_its_own_list_and_caller(client: TestClient, ready: None) -> None:
    for _ in range(3):
        create(client)
    cursor = client.get("/api/v1/journals?limit=1", headers=h(PREPARER)).json()["next_cursor"]
    assert cursor is not None
    assert client.get(f"/api/v1/journals?limit=1&cursor={cursor}", headers=h(PREPARER)).status_code == 200
    for url, user in (
        (f"/api/v1/journals?limit=1&status=draft&cursor={cursor}", PREPARER),  # another list
        (f"/api/v1/journals?limit=1&cursor={cursor}", APPROVER_1),  # another person
        ("/api/v1/journals?cursor=not-a-cursor", PREPARER),
        ("/api/v1/journals?cursor=" + base64.urlsafe_b64encode(b"[1]").decode(), PREPARER),
    ):
        r = client.get(url, headers=h(user))
        assert r.status_code == 422, (url, r.text)
        assert r.json()["issues"][0]["code"] == "invalid_cursor"
    forged = base64.urlsafe_b64encode(json.dumps({"f": "0" * 24, "p": {"e": "US01", "n": 1}}).encode()).decode()
    assert client.get(f"/api/v1/journals?cursor={forged}", headers=h(PREPARER)).status_code == 422


def test_mine_keeps_the_callers_own_journals(client: TestClient, ready: None) -> None:
    own = create(client)
    theirs = create(client, user=PREPARER_2)
    assert _ids(client.get("/api/v1/journals?mine=true", headers=h(PREPARER)).json()["items"]) == [own["journal_id"]]
    assert _ids(client.get("/api/v1/journals?mine=true", headers=h(PREPARER_2)).json()["items"]) == [
        theirs["journal_id"]
    ]


def test_awaiting_me_lists_what_the_caller_may_approve_now(client: TestClient, engine: Engine, ready: None) -> None:
    one = moved(client, create(client), "submit", PREPARER)  # one level
    two = moved(client, create(client, lines=TWO_LEVELS), "submit", PREPARER)  # two levels, at level 1
    draft = create(client)
    assert draft["status"] == "draft"
    assert set(_awaiting(client, APPROVER_1)) == {one["journal_id"], two["journal_id"]}
    assert set(_awaiting(client, APPROVER_2)) == {one["journal_id"], two["journal_id"]}  # an L2 approves level 1 too
    assert _awaiting(client, PREPARER) == []  # no authority at all: an empty inbox, not a refusal
    two = moved(client, two, "approve", APPROVER_2)  # now at level 2
    assert _awaiting(client, APPROVER_1) == [one["journal_id"]]  # level 2 is beyond an L1 approver
    assert set(_awaiting(client, APPROVER_3)) == {one["journal_id"], two["journal_id"]}
    assert _awaiting(client, APPROVER_2) == [one["journal_id"]]  # one level each: APPROVER_2 approved level 1
    from journalkit import assign  # the preparer who can also approve never sees their own journal

    assign(engine, APPROVER_1, "journal_preparer", "US01")
    own = moved(client, create(client, user=APPROVER_1), "submit", APPROVER_1)
    assert own["journal_id"] not in _awaiting(client, APPROVER_1)
    assert own["journal_id"] in _awaiting(client, APPROVER_2)
    batch = client.post(
        "/api/v1/journal-batches", json={"entity_id": "US01", "description": "Batch"}, headers=h(PREPARER)
    )
    assert batch.status_code == 201, batch.text
    member = create(client)
    added = client.post(
        f"/api/v1/journal-batches/{batch.json()['batch_id']}/journals",
        json={"journal_id": member["journal_id"]},
        headers=h(PREPARER, batch.json()["etag"]),
    )
    assert added.status_code == 200, added.text
    b = added.json()
    submitted = client.post(f"/api/v1/journal-batches/{b['batch_id']}:submit", headers=h(PREPARER, b["etag"]))
    assert submitted.status_code == 200, submitted.text
    assert member["journal_id"] not in _awaiting(client, APPROVER_3)  # a batch's journals are approved as a batch


def test_awaiting_me_follows_delegations(client: TestClient, ready: None) -> None:
    window = {"starts_on": "2026-01-01", "ends_on": "2027-12-31"}
    given = client.post(
        "/api/v1/delegations", json={"delegate": PREPARER_2, "entity_ids": ["US01"], **window}, headers=h(APPROVER_1)
    )
    assert given.status_code == 201, given.text
    j = moved(client, create(client), "submit", PREPARER)
    own = moved(client, create(client, user=PREPARER_2), "submit", PREPARER_2)
    inbox = _awaiting(client, PREPARER_2)
    assert j["journal_id"] in inbox  # standing in for APPROVER_1
    assert own["journal_id"] not in inbox  # a delegate is still the preparer
    assert client.get("/api/v1/journals?awaiting=you", headers=h(PREPARER_2)).status_code == 422


def test_journal_setup_gives_an_editor_the_active_configuration(client: TestClient, ready: None) -> None:
    r = client.get("/api/v1/journal-setup?entity_id=US01", headers=h(PREPARER))
    assert r.status_code == 200, r.text
    setup = r.json()
    assert setup["entity"]["functional_currency"] == "USD"
    assert [t["template"]["template_id"] for t in setup["templates"]] == sorted(t.template_id for t in SAMPLE_TEMPLATES)
    assert {a["code"] for a in setup["chart"]["accounts"]} >= {"5020", "2410"}
    assert setup["currency_exponents"]["USD"] == 2
    assert setup["currency_exponents"]["JPY"] == 0
    assert client.get("/api/v1/journal-setup?entity_id=EU01", headers=h(PREPARER)).status_code == 404
    assert client.get("/api/v1/journal-setup?entity_id=US01", headers=h(OUTSIDER)).status_code == 404


def test_people_names_colleagues_and_hides_strangers(client: TestClient, ready: None) -> None:
    client.get("/api/v1/whoami", headers=h(PREPARER) | {"X-Forwarded-Preferred-Username": "Pat Preparer"})
    client.get("/api/v1/whoami", headers=h(OUTSIDER))
    seen = client.get(f"/api/v1/people?ids={PREPARER},{OUTSIDER},nobody", headers=h(APPROVER_1)).json()["items"]
    assert seen == [
        {"user_id": PREPARER, "email": f"{PREPARER}@x", "display_name": "Pat Preparer"}
    ]  # EU01 is not theirs
    client.get("/api/v1/whoami", headers=h(PREPARER) | {"X-Forwarded-Preferred-Username": "Pat P."})
    renamed = client.get(f"/api/v1/people?ids={PREPARER}", headers=h(CONTROLLER)).json()["items"]
    assert renamed[0]["display_name"] == "Pat P."  # the latest name the proxy sent
    themself = client.get(f"/api/v1/people?ids={OUTSIDER}", headers=h(OUTSIDER)).json()["items"]
    assert [p["user_id"] for p in themself] == [OUTSIDER]
    assert client.get("/api/v1/people?ids=,", headers=h(PREPARER)).status_code == 422
    many = ",".join(str(i) for i in range(201))
    assert client.get(f"/api/v1/people?ids={many}", headers=h(PREPARER)).status_code == 422


def _check(model: type[BaseModel], body: Any) -> None:
    model.model_validate(body, strict=False)


def test_every_described_route_answers_as_described(client: TestClient, ready: None) -> None:
    """Real answers, validated against the models in close_app.api_models with unknown fields refused."""
    j = moved(client, create(client), "submit", PREPARER)
    j = moved(client, j, "approve", APPROVER_1)
    url = f"/api/v1/journals/{j['journal_id']}"
    holder = create(client)
    attached = client.post(
        f"/api/v1/journals/{holder['journal_id']}/attachments",
        json={"file_name": "a.txt", "content_type": "text/plain", "content_base64": base64.b64encode(b"x").decode()},
        headers=h(PREPARER),
    )
    assert attached.status_code == 201, attached.text
    checks: list[tuple[type[BaseModel], Any]] = [
        (api_models.WhoAmI, client.get("/api/v1/whoami", headers=h(PREPARER)).json()),
        (api_models.JournalList, client.get("/api/v1/journals?limit=1", headers=h(PREPARER)).json()),
        (api_models.JournalList, client.get("/api/v1/journals?awaiting=me", headers=h(APPROVER_2)).json()),
        (api_models.Journal, client.get(url, headers=h(PREPARER)).json()),
        (api_models.Journal, j),
        (api_models.History, client.get(url + "/history", headers=h(PREPARER)).json()),
        (api_models.JournalSetup, client.get("/api/v1/journal-setup?entity_id=US01", headers=h(PREPARER)).json()),
        (api_models.PeriodList, client.get("/api/v1/periods", headers=h(PREPARER)).json()),
        (api_models.NotificationList, client.get("/api/v1/notifications", headers=h(PREPARER)).json()),
        (api_models.PersonList, client.get(f"/api/v1/people?ids={PREPARER}", headers=h(PREPARER)).json()),
    ]
    listing = client.get(f"/api/v1/journals/{holder['journal_id']}/attachments", headers=h(PREPARER))
    checks.append((api_models.AttachmentList, listing.json()))
    for model, answer in checks:
        _check(model, answer)
    assert listing.json()["items"], "an attachment was listed"


def _actions(client: TestClient, journal: dict[str, Any], user: str) -> list[str]:
    r = client.get(f"/api/v1/journals/{journal['journal_id']}", headers=h(user))
    assert r.status_code == 200, r.text
    actions: list[str] = r.json()["allowed_actions"]
    return actions


def test_a_journal_says_what_the_caller_may_do_to_it_now(client: TestClient, engine: Engine, ready: None) -> None:
    open_period(engine, period="2026-10")  # a reversal goes into the next period
    draft = create(client)
    assert _actions(client, draft, PREPARER) == ["edit", "attach", "submit", "cancel"]
    assert _actions(client, draft, CONTROLLER) == ["cancel"]  # the controller cancels anyone's draft
    assert _actions(client, draft, APPROVER_1) == []
    pending = moved(client, draft, "submit", PREPARER)
    assert pending["allowed_actions"] == ["recall"]  # the steps answer with it too
    assert _actions(client, pending, APPROVER_1) == ["approve", "reject"]
    approved = moved(client, pending, "approve", APPROVER_1)
    assert _actions(client, approved, PREPARER) == ["reverse"]
    reversal = client.post(f"/api/v1/journals/{approved['journal_id']}:reverse", headers=h(PREPARER))
    assert reversal.status_code == 201, reversal.text
    assert _actions(client, approved, PREPARER) == []  # it has a live reversal
    two = moved(client, moved(client, create(client, lines=TWO_LEVELS), "submit", PREPARER), "approve", APPROVER_2)
    assert _actions(client, two, APPROVER_2) == []  # one level each
    assert _actions(client, two, APPROVER_1) == []  # level 2 is beyond them
    assert _actions(client, two, APPROVER_3) == ["approve", "reject"]
