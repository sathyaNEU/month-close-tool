"""The matching workspace in the control plane (Gate 15d): batches of commands, saved views, and the library's counts.

- **A batch of commands** names the items of the groups it acts on as one read gives them, is checked against one read
  of the results, and is made together or not at all: a command that doesn't hold refuses the batch, which names each
  such command and why, and nothing is recorded. An item named by
  two commands of a batch is a 422. A batch that is made starts one run; each command in it is what a single command
  is, and an audit event of its own. It needs ``matching.command``, and a replay answers as the first time did.
- **Saved views** are their owners': a name of one's own, at most 50 per person, match set and entity. A shared view
  is read by everyone who reads the match set's results in the entity, and sharing needs ``matching.command`` or
  ``matching.approve``. Only the owner changes or removes a view, with its ETag; each step is audited.
- **The library** counts what waits for people in each entity the caller reads: open exceptions, and commands waiting
  for a second person.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from journalkit import AUDITOR, OUTSIDER, h
from sqlalchemy import Engine, text
from test_matching_commands import (
    A1,
    A2,
    A3,
    B2,
    B3,
    G1,
    G2,
    G3,
    MATCHER,
    OTHER_MATCHER,
    REVIEWER,
    US_SET,
    _lake_rows,
    body,
    command,
    ready,  # noqa: F401 (the fixture: the results and the people)
    running,
)
from test_matching_review import _events, _found, _run

from close_app.context import AppContext
from close_app.matching import views
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.query.reference import ReferenceBackend

pytestmark = [pytest.mark.pg, pytest.mark.usefixtures("ready")]
BATCH = f"/api/v1/matching/sets/{US_SET}/commands:batch"
VIEWS = f"/api/v1/matching/sets/{US_SET}/views"
SPEC: dict[str, Any] = {
    "sides": [
        {"role": "a", "statuses": ["open", "held"], "columns": ["transaction_date", "reference", "amount_minor"]},
        {"role": "b", "currency": "USD", "sort": "amount_minor", "descending": True},
    ]
}


def _one(kind: str, *items: str, group: str | None = None, **more: Any) -> dict[str, Any]:
    made = body(kind, *items, group=group, **more)
    del made["entity_id"]
    return dict(made)


def _commands(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM matching_commands")).scalar_one())


def test_a_batch_of_commands_is_made_together_or_not_at_all(
    client: TestClient, engine: Engine, lake: ReferenceBackend
) -> None:
    for table, rows in _lake_rows(held=[G1], pending=[G2, G3]).items():  # two suggestions waiting, a pair held
        lake.load(table, rows)
    members = f"/api/v1/matching/sets/{US_SET}/members?entity_id=US01&group_id={G2}&group_id={G3}&group_id=nope"
    found = client.get(members, headers=h(MATCHER))
    assert found.status_code == 200, found.text
    named = [(m["group_id"], m["role"], m["item_id"], m["item_version"]) for m in found.json()["items"]]
    assert named == [(G2, "a", A2, 1), (G2, "b", B2, 1), (G3, "a", A3, 1), (G3, "b", B3, 1)]  # what the batch names
    many = "&".join(f"group_id=g{n}" for n in range(101))
    too_many_groups = client.get(f"/api/v1/matching/sets/{US_SET}/members?entity_id=US01&{many}", headers=h(MATCHER))
    assert too_many_groups.status_code == 422
    good = [
        _one("confirm", A2, B2, group=G2, comment="same payout"),
        _one("reject", A3, B3, group=G3, comment="not the same payout"),
        _one("release", A1),
    ]
    stale = [good[0], _one("reject", A3, B3, group=G3, versions={B3: 2}), good[2]]
    refused = client.post(BATCH, json={"entity_id": "US01", "commands": stale}, headers=h(MATCHER))
    assert refused.status_code == 409, refused.text
    assert [(r["index"], r["status"]) for r in refused.json()["refusals"]] == [(1, 409)]
    assert "is at version 1 now, not 2" in refused.json()["refusals"][0]["detail"]
    assert (_commands(engine), running(engine)) == (0, [])  # nothing of the batch is made

    twice = [*good, _one("hold", A2)]
    assert client.post(BATCH, json={"entity_id": "US01", "commands": twice}, headers=h(MATCHER)).status_code == 422
    too_many = {"entity_id": "US01", "commands": [_one("release", A1)] * 101}
    assert client.post(BATCH, json=too_many, headers=h(MATCHER)).status_code == 422
    assert client.post(BATCH, json={"entity_id": "US01", "commands": good}, headers=h(REVIEWER)).status_code == 403

    headers = h(MATCHER)
    made = client.post(BATCH, json={"entity_id": "US01", "commands": good}, headers=headers)
    assert made.status_code == 201, made.text
    items = made.json()["items"]
    assert [(c["kind"], c["group_id"]) for c in items] == [("confirm", G2), ("reject", G3), ("release", None)]
    [run] = running(engine)  # one run for the batch, which takes each of its commands
    assert {(c["status"], c["run_id"]) for c in items} == {("in_run", str(run["run_id"]))}
    again = client.post(BATCH, json={"entity_id": "US01", "commands": good}, headers=headers)
    assert (again.status_code, again.content) == (201, made.content)
    assert _commands(engine) == 3
    for c in items:
        assert _events(engine, f"matching_command:{c['command_id']}") == [(MATCHER, "matching.command")]


def test_a_view_is_its_owners_and_a_shared_one_is_read_in_the_entity(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def save(user: str, name: str, *, shared: bool = False, spec: Any = SPEC, entity: str = "US01") -> Any:
        return client.post(VIEWS, json={"entity_id": entity, "name": name, "shared": shared, "spec": spec},
                           headers=h(user))  # fmt: skip

    def names(user: str) -> list[str]:
        r = client.get(f"{VIEWS}?entity_id=US01", headers=h(user))
        assert r.status_code == 200, r.text
        return [f"{v['owner']}:{v['name']}" for v in r.json()["items"]]

    mine = save(MATCHER, "Big bank lines")
    assert mine.status_code == 201, mine.text
    view = mine.json()
    assert (view["owner"], view["shared"], view["spec"]["sides"][1]["sort"]) == (MATCHER, False, "amount_minor")
    assert view["spec"]["sides"][1]["statuses"] == ["open", "held"]  # what a side lists unless it says
    assert save(MATCHER, "Big bank lines").status_code == 409  # a name of one's own
    assert save(OTHER_MATCHER, "Big bank lines", shared=True).status_code == 201  # another person's may share it
    assert save(AUDITOR, "Audit sample").status_code == 201  # a reader keeps views of their own...
    assert save(AUDITOR, "For everyone", shared=True).status_code == 403  # ...but shares none
    assert save(OUTSIDER, "Elsewhere").status_code in {403, 404}
    assert sorted(names(MATCHER)) == [f"{MATCHER}:Big bank lines", f"{OTHER_MATCHER}:Big bank lines"]
    assert names(AUDITOR) == [f"{AUDITOR}:Audit sample", f"{OTHER_MATCHER}:Big bank lines"]  # by name
    twice = {"sides": [{"role": "a"}, {"role": "a"}]}
    assert save(MATCHER, "Twice", spec=twice).status_code == 422
    unknown = {"sides": [{"role": "a", "columns": ["entity_id"]}]}
    assert save(MATCHER, "Unknown", spec=unknown).status_code == 422

    url = f"/api/v1/matching/views/{view['view_id']}"
    change = {"name": "Bank lines over 1,000", "shared": True, "spec": SPEC}
    assert client.put(url, json=change, headers=h(MATCHER)).status_code == 428
    assert client.put(url, json=change, headers=h(MATCHER, '"9"')).status_code == 412
    changed = client.put(url, json=change, headers=h(MATCHER, view["etag"]))
    assert changed.status_code == 200, changed.text
    assert (changed.json()["name"], changed.json()["shared"]) == ("Bank lines over 1,000", True)
    assert changed.headers["ETag"] == changed.json()["etag"] != view["etag"]
    assert client.put(url, json=change, headers=h(OTHER_MATCHER, changed.json()["etag"])).status_code == 403
    assert f"{MATCHER}:Bank lines over 1,000" in names(AUDITOR)  # shared now
    theirs = client.get(f"{VIEWS}?entity_id=US01", headers=h(AUDITOR)).json()["items"]
    audit_view = next(v for v in theirs if v["owner"] == AUDITOR)
    hidden = f"/api/v1/matching/views/{audit_view['view_id']}"
    assert client.put(hidden, json=change, headers=h(MATCHER, audit_view["etag"])).status_code == 404

    removed = client.post(url + ":remove", headers=h(MATCHER, changed.json()["etag"]))
    assert (removed.status_code, removed.json()) == (200, {"view_id": view["view_id"], "removed": True})
    assert f"{MATCHER}:Bank lines over 1,000" not in names(MATCHER)
    assert _events(engine, f"matching_view:{view['view_id']}") == [
        (MATCHER, "matching.view.save"),
        (MATCHER, "matching.view.change"),
        (MATCHER, "matching.view.remove"),
    ]

    monkeypatch.setattr(views, "PER_PERSON", 2)
    assert save(MATCHER, "First").status_code == 201
    assert save(MATCHER, "Second").status_code == 201
    too_many = save(MATCHER, "Third")
    assert (too_many.status_code, too_many.json()["title"]) == (409, "Too many views")


def test_the_library_counts_what_waits_for_people(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay
) -> None:
    _run(client, engine, ctx, fake, relay, _found(("it-old", 1), ("it-new", 1), cleared=[]))
    waiting = command(client, body("manual_match", A1, B2))  # it leaves a difference: a second person approves it
    assert (waiting.status_code, waiting.json()["status"]) == (201, "awaiting_approval"), waiting.text

    def card(user: str) -> dict[str, Any]:
        library = client.get("/api/v1/matching/sets", headers=h(user))
        assert library.status_code == 200, library.text
        found: dict[str, Any] = next(c for c in library.json()["items"] if c["match_set_id"] == US_SET)
        return found

    assert card(MATCHER)["waiting"] == [{"entity_id": "US01", "open_exceptions": 2, "awaiting_approval": 1}]
    assert card(AUDITOR)["waiting"] == card(MATCHER)["waiting"]  # a reader of matching in US01 sees them
    assert card(MATCHER)["last_runs"][0]["status"] == "succeeded"
