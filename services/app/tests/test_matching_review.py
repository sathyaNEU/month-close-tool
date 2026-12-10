"""Reason codes, comments and exceptions on matching results in the control plane (Gate 15b-3).

- **Reason codes** are the match set's: a command that must give one gives one of its codes for its kind, and any
  code given is one of them; a match set without codes takes any slug.
- **Comments** on an item or a group the results have: written by those who command or approve matching in the
  entity, read by its readers, the oldest first, never edited; audited.
- **Exceptions:** a run's settling keeps the items it found open past the threshold, one per item (leaving out what
  isn't well formed), and resolves those of the items it matched or voided; a person's resolution of an unchanged
  item stands, and one the run cleared opens again when the item is found again. A person assigns an exception to
  someone who commands matching in its entity, marks it investigating, resolves it with a resolution, and opens it
  again; each step is audited.
"""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import AUDITOR, activate, h
from sqlalchemy import Engine, text
from test_matching_commands import (
    A1,
    A2,
    A3,
    B3,
    G3,
    MATCHER,
    OTHER_MATCHER,
    REVIEWER,
    US_SET,
    body,
    command,
    ready,  # noqa: F401 (the fixture: the results and the people)
    running,
    settle,
)

from close_app.context import AppContext
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.match_set import ManualMatch, ReasonCode
from close_contracts.templates import BY_ID
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay

pytestmark = [pytest.mark.pg, pytest.mark.usefixtures("ready")]
COMMENTS = f"/api/v1/matching/sets/{US_SET}/comments"
EXCEPTIONS = "/api/v1/matching/exceptions"


def _codes(engine: Engine, **changes: Any) -> None:
    """The match set's active version, with ``changes``: as a new version 2 that is active now."""
    spec = BY_ID[US_SET].model_copy(update={"manual_match": ManualMatch(max_difference_minor=10**9), **changes})
    with engine.begin() as tx:
        tx.execute(text("UPDATE config_versions SET status = 'retired' WHERE kind = 'match_set' AND config_id = :c"),
                   {"c": US_SET})  # fmt: skip
    activate(engine, ConfigKind.MATCH_SET, US_SET, spec, version=2)


def _events(engine: Engine, target: str) -> list[tuple[str, str]]:
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT actor, action FROM audit_events WHERE target = :t AND outcome = 'ok' ORDER BY seq"),
            {"t": target},
        ).all()
    return [(str(a), str(b)) for a, b in found]


def test_a_command_gives_one_of_the_match_sets_reason_codes(client: TestClient, engine: Engine) -> None:
    free = command(client, body("release", A1, reason_code="any_slug_at_all"))
    assert free.status_code == 201, free.text  # without codes of its own, a match set takes any slug

    _codes(
        engine,
        reason_codes=(
            ReasonCode(code="wrong_pair", label="Not the same payment", kinds=("unmatch", "reject")),
            ReasonCode(code="timing", label="A timing difference", kinds=("manual_match",)),
        ),
        reason_required=("unmatch",),
    )
    refusals = [
        (body("unmatch", A3, B3, group=G3), "unmatch gives one of"),
        (body("unmatch", A3, B3, group=G3, reason_code="timing"), "timing is not one of"),
        (body("unmatch", A3, B3, group=G3, reason_code="made_up"), "made_up is not one of"),
    ]
    for payload, detail in refusals:
        r = command(client, payload)
        assert r.status_code == 422, (payload, r.text)
        assert detail in r.json()["detail"]
    ok = command(client, body("unmatch", A3, B3, group=G3, reason_code="wrong_pair"))
    assert ok.status_code == 201, ok.text
    assert command(client, body("release", A2)).status_code == 201  # a release needs no reason, and gives none


def test_comments_on_an_item_or_a_group_written_by_those_who_work_on_matching(
    client: TestClient, engine: Engine
) -> None:
    on_item = {"entity_id": "US01", "item_id": A1, "body": "Asked the bank for the remittance advice."}
    made = client.post(COMMENTS, json=on_item, headers=h(MATCHER))
    assert made.status_code == 201, made.text
    assert (made.json()["author"], made.json()["item_id"], made.json()["group_id"]) == (MATCHER, A1, None)
    by_approver = client.post(COMMENTS, json=on_item | {"body": "Chase them by Friday."}, headers=h(REVIEWER))
    assert by_approver.status_code == 201, by_approver.text
    on_group = {"entity_id": "US01", "group_id": G3, "body": "A clean pair."}
    assert client.post(COMMENTS, json=on_group, headers=h(OTHER_MATCHER)).status_code == 201

    listed = client.get(f"{COMMENTS}?entity_id=US01&item_id={A1}", headers=h(AUDITOR))
    assert listed.status_code == 200, listed.text
    assert [c["body"] for c in listed.json()["items"]] == [on_item["body"], "Chase them by Friday."]
    group = client.get(f"{COMMENTS}?entity_id=US01&group_id={G3}", headers=h(AUDITOR)).json()["items"]
    assert [c["body"] for c in group] == ["A clean pair."]
    assert _events(engine, f"matching_item:{US_SET}.{A1}") == [(MATCHER, "matching.comment"),
                                                               (REVIEWER, "matching.comment")]  # fmt: skip

    assert client.post(COMMENTS, json=on_item, headers=h(AUDITOR)).status_code == 403  # a reader writes none
    assign(engine, "eu-only", "match_preparer", "EU01")
    assert client.post(COMMENTS, json=on_item, headers=h("eu-only")).status_code == 404
    missing = client.post(COMMENTS, json=on_item | {"item_id": "f" * 32}, headers=h(MATCHER))
    assert missing.status_code == 404  # an item the results don't have
    both = client.post(COMMENTS, json=on_item | {"group_id": G3}, headers=h(MATCHER))
    assert both.status_code == 422
    assert client.post(COMMENTS, json=on_item | {"body": ""}, headers=h(MATCHER)).status_code == 422
    assert client.get(f"{COMMENTS}?entity_id=US01", headers=h(AUDITOR)).status_code == 422
    with engine.connect() as conn:
        conn.execute(text("SET ROLE close_app"))
        with pytest.raises(Exception, match="permission denied"):
            conn.execute(text("UPDATE matching_comments SET body = 'changed'"))


def _found(*items: tuple[str, int], cleared: list[str] | None = None) -> dict[str, Any]:
    """What a run reports: the items open past the threshold, and the items it matched or voided."""
    return {
        "exception_items": [
            {"item_id": i, "item_version": v, "role": "a", "currency": "USD", "amount_minor": 1000,
             "transaction_date": f"2026-07-{n + 1:02d}", "reference": f"po_{i}"}
            for n, (i, v) in enumerate(items)
        ],
        "cleared_items": cleared or [],
    }  # fmt: skip


def _run(client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay,
         report: dict[str, Any]) -> None:  # fmt: skip
    started = client.post("/api/v1/matching/runs", json={"match_set_id": US_SET, "entity_id": "US01"},
                          headers=h(MATCHER))  # fmt: skip
    assert started.status_code == 202, started.text
    [run] = running(engine)
    settle(relay, ctx, fake, run, [], extra=report)


def _exceptions(client: TestClient, query: str = "", user: str = MATCHER) -> list[dict[str, Any]]:
    r = client.get(f"{EXCEPTIONS}?entity_id=US01{query}", headers=h(user))
    assert r.status_code == 200, r.text
    items: list[dict[str, Any]] = r.json()["items"]
    return items


def test_exceptions_are_kept_from_each_run_and_worked_on_by_people(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay
) -> None:
    report = _found(("it-old", 1), ("it-new", 1))
    report["exception_items"] += [{"item_id": "it-bad", "item_version": 0}, "not an item"]  # left out, and logged
    _run(client, engine, ctx, fake, relay, report)
    found = _exceptions(client)
    assert [(e["item_id"], e["status"], e["owner"]) for e in found] == [
        ("it-old", "open", None),
        ("it-new", "open", None),
    ]
    old = f"{EXCEPTIONS}/{found[0]['exception_id']}"
    assert client.get(old, headers=h(AUDITOR)).status_code == 200

    assert client.post(old + ":assign", json={"owner": AUDITOR}, headers=h(MATCHER)).status_code == 422  # can't work it
    mine = client.post(old + ":assign", json={"owner": "me"}, headers=h(MATCHER))
    assert (mine.status_code, mine.json()["owner"]) == (200, MATCHER), mine.text
    assert client.post(old + ":investigate", headers=h(MATCHER)).json()["status"] == "investigating"
    assert client.post(old + ":assign", json={"owner": OTHER_MATCHER}, headers=h(REVIEWER)).status_code == 403
    assert [e["item_id"] for e in _exceptions(client, "&owner=me")] == ["it-old"]
    assert [e["item_id"] for e in _exceptions(client, "&unassigned=true")] == ["it-new"]
    assert client.post(old + ":resolve", json={"resolution": ""}, headers=h(MATCHER)).status_code == 422
    done = client.post(old + ":resolve", json={"resolution": "Written off in the ERP, JE 4410"}, headers=h(MATCHER))
    assert (done.json()["status"], done.json()["resolved_by"]) == ("resolved", MATCHER)
    assert client.post(old + ":resolve", json={"resolution": "again"}, headers=h(MATCHER)).status_code == 409

    # The next run finds both still open: the resolution of the unchanged item stands; the other is kept as it was.
    # It also matched it-new, and it-new's exception is resolved by the run.
    _run(client, engine, ctx, fake, relay, _found(("it-old", 1), cleared=["it-new"]))
    after = {e["item_id"]: e for e in _exceptions(client)}
    assert (after["it-old"]["status"], after["it-old"]["resolution"]) == ("resolved", "Written off in the ERP, JE 4410")
    assert (after["it-new"]["status"], after["it-new"]["resolved_by"]) == ("resolved", "system:matching")

    # it-new open again, found again: the run's resolution doesn't stand. it-old corrected (version 2): nor does a
    # person's.
    _run(client, engine, ctx, fake, relay, _found(("it-old", 2), ("it-new", 1)))
    again = {e["item_id"]: e for e in _exceptions(client)}
    assert {i: (e["status"], e["resolution"]) for i, e in again.items()} == {
        "it-old": ("open", None),
        "it-new": ("open", None),
    }
    assert again["it-old"]["owner"] == MATCHER  # the person who knew it keeps it
    reopened = client.post(old + ":resolve", json={"resolution": "Matched by hand"}, headers=h(MATCHER))
    assert reopened.status_code == 200
    assert client.post(old + ":reopen", headers=h(MATCHER)).json()["status"] == "open"
    assert [a for _, a in _events(engine, f"matching_exception:{found[0]['exception_id']}")] == [
        "matching.exception.assign",
        "matching.exception.investigate",
        "matching.exception.resolve",
        "matching.exception.resolve",
        "matching.exception.reopen",
    ]
    assert client.get(f"{EXCEPTIONS}?entity_id=US01", headers=h("nobody")).status_code in {403, 404}
