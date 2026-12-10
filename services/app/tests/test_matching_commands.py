"""People's commands on matching results in the control plane (Gate 15b-2).

- **Checked against the results as they are now:** each item the match set's, at the version the person saw, in a
  state the command takes; a command on a group naming every item of a group in a state it takes. A match by hand
  is held to the match set's limits (difference and currency). A command naming an item an open command names is
  refused. A replayed request answers as it did the first time.
- **Separation of duties:** ``matching.command`` makes commands; a match by hand that leaves a difference, and
  unmatching a confirmed group, wait for a second person with ``matching.approve``, never the one who asked. The
  person who asked may cancel a command until a run takes it.
- **Runs:** a command ready to apply starts a run of its match set and entity, whose snapshot holds it; with a run
  in progress it waits, and the run's settling starts the next. Settling records each command's outcome as the job
  reported it, and a run that failed gives its commands back to the queue. Every step is an audit event.
"""

from __future__ import annotations

import copy
import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import AUDITOR, CONTROLLER, activate, h, set_up
from sqlalchemy import Engine, text
from test_matching import _active, result_of, submitted
from test_matching_results import PLAN, readable

from close_app.context import AppContext
from close_app.matching import runs
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.match_set import ManualMatch
from close_contracts.default_sources import DEFAULT_SOURCES
from close_contracts.enums import JobStatus
from close_contracts.matching_commands import manual_difference
from close_contracts.queryable import MATCH_GROUP_ITEMS, MATCH_GROUPS, MATCH_ITEM_STATE_LOG, MATCH_ITEMS
from close_contracts.templates import BY_ID
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
MATCHER, OTHER_MATCHER, REVIEWER = "7501", "7502", "7503"
US_SET = "t3_stripe_bank_bai2_us01"
SOURCES = {s.source_id: s for s in DEFAULT_SOURCES}
COMMANDS = f"/api/v1/matching/sets/{US_SET}/commands"


def _pairs() -> list[tuple[str, str, str]]:
    """The plan's three matches, as (group, payout, bank line), by group id."""
    members: dict[str, dict[str, str]] = {}
    for r in PLAN.group_items:
        members.setdefault(r["group_id"], {})[r["role"]] = r["item_id"]
    return [(g, m["a"], m["b"]) for g, m in sorted(members.items())]


PAIRS = _pairs()
(G1, A1, B1), (G2, A2, B2), (G3, A3, B3) = PAIRS  # payouts (a) and bank lines (b): G1 and G2 unmatched, G3 live
AMOUNT = {r["item_id"]: int(r["amount_minor"]) for r in PLAN.items}
LIMIT = abs(manual_difference([("a", AMOUNT[A1]), ("b", AMOUNT[B2])]))  # a cross match is just within it


def _lake_rows(held: Sequence[str], pending: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    """The plan's results with some matches unmatched (their items held) and some shown as suggestions instead."""
    items, groups = copy.deepcopy(PLAN.items), copy.deepcopy(PLAN.groups)
    for row in groups:
        if row["group_id"] in held:
            row["status"] = "unmatched"
        elif row["group_id"] in pending:
            row["status"], row["match_type"] = "pending", "suggested"
    for row in items:
        if row["group_id"] in held:
            row["status"], row["group_id"] = "held", None
        elif row["group_id"] in pending:
            row["status"], row["suggestion_group_id"], row["group_id"] = "suggested", row["group_id"], None
    return {
        MATCH_ITEMS.key: readable(MATCH_ITEMS, items),
        MATCH_GROUPS.key: readable(MATCH_GROUPS, groups),
        MATCH_GROUP_ITEMS.key: readable(MATCH_GROUP_ITEMS, PLAN.group_items),
        MATCH_ITEM_STATE_LOG.key: readable(MATCH_ITEM_STATE_LOG, PLAN.state_log),
    }


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> None:
    """The match set active, with matches by hand allowed up to ``LIMIT``; its first two matches unmatched (their
    items held), its third live; and the people."""
    set_up(engine)
    match_set = BY_ID[US_SET].model_copy(update={"manual_match": ManualMatch(max_difference_minor=LIMIT)})
    for binding in match_set.sources:
        if binding.source_id not in _active(engine):
            activate(engine, ConfigKind.DATA_SOURCE, binding.source_id, SOURCES[binding.source_id])
    activate(engine, ConfigKind.MATCH_SET, US_SET, match_set)
    for table, rows in _lake_rows(held=[G1, G2], pending=[]).items():
        lake.load(table, rows)
    assign(engine, MATCHER, "match_preparer", "US01")
    assign(engine, OTHER_MATCHER, "match_preparer", "US01")
    assign(engine, REVIEWER, "match_approver", "US01")


def body(kind: str, *items: str, group: str | None = None, versions: dict[str, int] | None = None, **more: Any) -> Any:
    return {
        "entity_id": "US01",
        "kind": kind,
        **({"group_id": group} if group else {}),
        "items": [{"item_id": i, "item_version": (versions or {}).get(i, 1)} for i in items],
        **more,
    }


def command(client: TestClient, payload: Any, user: str = MATCHER, headers: dict[str, str] | None = None) -> Any:
    return client.post(COMMANDS, json=payload, headers=headers or h(user))


def row(engine: Engine, command_id: str) -> dict[str, Any]:
    with engine.connect() as conn:
        return dict(
            conn.execute(text("SELECT * FROM matching_commands WHERE command_id = :id"), {"id": command_id})
            .mappings()
            .one()
        )


def _events(engine: Engine, target: str) -> list[tuple[str, str]]:
    """What was done to the target, in order (refusals are audited too, and left out here)."""
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT actor, action FROM audit_events WHERE target = :t AND outcome = 'ok' ORDER BY seq"),
            {"t": target},
        ).all()
    return [(str(a), str(b)) for a, b in found]


def _refusals(engine: Engine, target: str) -> list[tuple[str, str]]:
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT actor, action FROM audit_events WHERE target = :t AND outcome <> 'ok' ORDER BY seq"),
            {"t": target},
        ).all()
    return [(str(a), str(b)) for a, b in found]


def running(engine: Engine) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        found = conn.execute(text("SELECT * FROM matching_runs WHERE status = 'running' ORDER BY requested_at"))
        return [dict(r) for r in found.mappings()]


def settle(
    relay: Relay,
    ctx: AppContext,
    fake: FakeComputeBackend,
    run: dict[str, Any],
    outcomes: list[dict[str, Any]] | None,
    status: JobStatus = JobStatus.SUCCEEDED,
    extra: dict[str, Any] | None = None,
) -> None:
    """The job reports its result; the app settles the run, then starts the next for commands waiting."""
    ext, _ = submitted(relay, fake, str(run["run_id"]))
    result = None if outcomes is None else result_of(run, command_outcomes=outcomes, **(extra or {}))
    fake.advance(ext, status, result=result)
    assert ctx.coordinator.poll() == 1
    assert runs.reconcile(ctx.engine, ctx.coordinator) == 1


def test_an_unmatch_starts_a_run_that_takes_it_and_its_outcome_is_recorded_when_the_run_settles(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    group, payout, line = G3, A3, B3
    made = command(client, body("unmatch", payout, line, group=group, reason_code="wrong_pair", comment="see ticket"))
    assert made.status_code == 201, made.text
    cmd = made.json()
    assert (cmd["status"], cmd["needs_approval"], cmd["kind"], cmd["group_id"]) == ("in_run", False, "unmatch", group)
    assert cmd["items"] == [{"item_id": payout, "item_version": 1}, {"item_id": line, "item_version": 1}]
    [run] = running(engine)
    assert (str(run["run_id"]), run["requested_by"]) == (cmd["run_id"], MATCHER)
    with engine.connect() as conn:
        snapshot = conn.execute(
            text("SELECT content FROM config_snapshots WHERE snapshot_hash = :h"), {"h": run["snapshot_hash"]}
        ).scalar_one()
    assert snapshot["commands"] == [
        {
            "command_id": cmd["command_id"],
            "command": {
                "kind": "unmatch",
                "match_set_id": US_SET,
                "entity_id": "US01",
                "group_id": group,
                "items": cmd["items"],
                "reason_code": "wrong_pair",
                "comment": "see ticket",
            },
        }
    ]
    assert run["configuration_hash"] == runs.configuration_hash(snapshot)  # the commands aren't configuration

    settle(relay, ctx, fake, run, [{"command_id": cmd["command_id"], "kind": "unmatch", "outcome": "applied",
                                    "reason": None, "group_id": group}])  # fmt: skip
    done = row(engine, cmd["command_id"])
    assert (done["status"], done["outcome_group_id"], done["outcome_reason"]) == ("applied", group, None)
    assert done["settled_at"] is not None
    assert _events(engine, f"matching_command:{cmd['command_id']}") == [
        (MATCHER, "matching.command"),
        ("system:matching", "matching.command.applied"),
    ]
    assert running(engine) == []  # nothing else waits
    got = client.get(f"/api/v1/matching/commands/{cmd['command_id']}", headers=h(AUDITOR))
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "applied"


def test_a_command_waits_for_the_run_in_progress_and_its_settling_starts_the_next(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    first = client.post("/api/v1/matching/runs", json={"match_set_id": US_SET, "entity_id": "US01"}, headers=h(MATCHER))
    assert first.status_code == 202, first.text
    group, payout, line = G3, A3, B3
    made = command(client, body("unmatch", payout, line, group=group))
    assert made.status_code == 201, made.text
    assert (made.json()["status"], made.json()["run_id"]) == ("queued", None)

    [run] = running(engine)
    settle(relay, ctx, fake, run, [])
    [following] = running(engine)
    assert following["requested_by"] == "system:matching"
    taken = row(engine, made.json()["command_id"])
    assert (taken["status"], taken["run_id"]) == ("in_run", following["run_id"])
    started = _events(engine, f"matching_run:{following['run_id']}")
    assert started == [("system:matching", "matching.start")]


def test_a_run_that_fails_gives_its_commands_back_and_the_next_run_takes_them_with_the_new_ones(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    group, payout, line = G3, A3, B3
    unmatch = command(client, body("unmatch", payout, line, group=group)).json()
    [run] = running(engine)
    settle(relay, ctx, fake, run, None, status=JobStatus.FAILED)
    back = row(engine, unmatch["command_id"])
    assert (back["status"], back["run_id"]) == ("queued", run["run_id"])  # the run that tried it
    assert running(engine) == []  # a command a run gave back waits for the next run: it doesn't start one

    release = command(client, body("release", A1))
    assert release.status_code == 201, release.text
    [following] = running(engine)
    for command_id in (unmatch["command_id"], release.json()["command_id"]):
        assert row(engine, command_id)["run_id"] == following["run_id"]
    settle(relay, ctx, fake, following, [
        {"command_id": unmatch["command_id"], "outcome": "refused", "reason": "item x is at version 2 now, not 1",
         "group_id": group},
        {"command_id": release.json()["command_id"], "outcome": "applied", "reason": None, "group_id": None},
    ])  # fmt: skip
    refused = row(engine, unmatch["command_id"])
    assert (refused["status"], refused["outcome_reason"]) == ("refused", "item x is at version 2 now, not 1")
    assert row(engine, release.json()["command_id"])["status"] == "applied"


def test_a_match_by_hand_that_balances_goes_to_the_next_run_and_a_difference_waits_for_a_second_person(
    client: TestClient, engine: Engine, ready: None
) -> None:
    balanced = command(client, body("manual_match", A1, B1))
    assert balanced.status_code == 201, balanced.text
    made = balanced.json()
    assert (made["status"], made["needs_approval"], made["currency"], made["difference_minor"]) == (
        "in_run", False, "USD", 0,
    )  # fmt: skip

    across = command(client, body("manual_match", A2, B2, reason_code="timing_difference"))  # balances too
    assert across.json()["needs_approval"] is False
    assert across.json()["status"] == "queued"  # the run in progress has the first; the next takes this one


def test_a_second_person_approves_or_declines_and_the_person_who_asked_may_cancel(
    client: TestClient, engine: Engine, ready: None
) -> None:
    difference = manual_difference([("a", AMOUNT[A1]), ("b", AMOUNT[B2])])
    made = command(client, body("manual_match", A1, B2, reason_code="timing_difference"))
    assert made.status_code == 201, made.text
    cmd = made.json()
    assert (cmd["status"], cmd["needs_approval"], cmd["difference_minor"]) == ("awaiting_approval", True, difference)
    assert running(engine) == []  # it waits for a second person before any run

    url = f"/api/v1/matching/commands/{cmd['command_id']}"
    assert client.post(url + ":approve", json={}, headers=h(MATCHER)).status_code == 403  # a preparer doesn't approve
    assign(engine, MATCHER, "match_approver", "US01")
    own = client.post(url + ":approve", json={"comment": "mine"}, headers=h(MATCHER))
    assert own.status_code == 409, own.text
    assert "can't approve their own command" in own.json()["detail"]
    other = client.post(url + ":cancel", headers=h(OTHER_MATCHER))
    assert other.status_code == 409, other.text  # only the person who asked cancels

    approved = client.post(url + ":approve", json={"comment": "agreed with treasury"}, headers=h(REVIEWER))
    assert approved.status_code == 200, approved.text
    assert (approved.json()["decided_by"], approved.json()["decision_comment"]) == (REVIEWER, "agreed with treasury")
    assert approved.json()["status"] == "in_run"
    [run] = running(engine)
    assert run["requested_by"] == REVIEWER
    assert client.post(url + ":decline", json={"comment": "no"}, headers=h(REVIEWER)).status_code == 409
    assert client.post(url + ":cancel", headers=h(MATCHER)).status_code == 409  # a run has taken it
    assert _events(engine, f"matching_command:{cmd['command_id']}") == [
        (MATCHER, "matching.command"),
        (REVIEWER, "matching.command.approve"),
    ]
    assert _refusals(engine, f"matching_command:{cmd['command_id']}") == [  # each refusal is on the record too
        (MATCHER, "matching.approve"),
        (MATCHER, "matching.approve"),
        (OTHER_MATCHER, "matching.command"),
    ]

    declined = command(client, body("manual_match", A2, B1)).json()
    unsaid = client.post(f"/api/v1/matching/commands/{declined['command_id']}:decline", json={}, headers=h(REVIEWER))
    assert unsaid.status_code == 422, unsaid.text  # declined with a comment saying why
    no = client.post(f"/api/v1/matching/commands/{declined['command_id']}:decline", json={"comment": "wrong items"},
                     headers=h(REVIEWER))  # fmt: skip
    assert no.status_code == 200, no.text
    assert (no.json()["status"], no.json()["decision_comment"]) == ("declined", "wrong items")
    assert len(running(engine)) == 1  # a declined command starts nothing

    withdrawn = command(client, body("manual_match", A2, B1)).json()  # its items are free again
    gone = client.post(f"/api/v1/matching/commands/{withdrawn['command_id']}:cancel", headers=h(MATCHER))
    assert gone.status_code == 200, gone.text
    assert gone.json()["status"] == "cancelled"
    assert _events(engine, f"matching_command:{withdrawn['command_id']}") == [
        (MATCHER, "matching.command"),
        (MATCHER, "matching.command.cancel"),
    ]


def test_a_command_is_checked_against_the_results_as_they_are_now(
    client: TestClient, engine: Engine, ready: None
) -> None:
    group, payout, line = G3, A3, B3
    held = A1
    refusals = [
        (body("unmatch", payout, line, group=group, versions={line: 2}), 409, f"item {line} is at version 1 now"),
        (body("confirm", payout, line, group=group), 409, "confirm takes a group that is pending"),
        (body("unmatch", payout, group=group), 409, "has 2 items and the command names 1"),
        (body("unmatch", payout, line, group="no_such_group"), 409, "isn't a group of"),
        (body("hold", payout), 409, "hold takes items that are in_transit or open"),
        (body("release", "f" * 32), 409, "isn't an item of"),
        (body("manual_match", held), 422, "two items or more"),
        (body("hold", held, group=group), 422, "acts on items, not on a group"),
    ]
    for payload, status, detail in refusals:
        r = command(client, payload)
        assert r.status_code == status, (payload, r.text)
        assert detail in str(r.json().get("detail")) + str(r.json().get("issues")), (detail, r.json())

    first = command(client, body("unmatch", payout, line, group=group))
    assert first.status_code == 201, first.text
    clash = command(client, body("unmatch", payout, line, group=group))
    assert clash.status_code == 409, clash.text
    assert clash.json()["title"] == "An item has a command waiting"

    key = h(MATCHER)
    once = command(client, body("release", held), headers=key)
    assert once.status_code == 201, once.text
    replayed = command(client, body("release", held), headers=key)  # the same request again: the same answer
    assert (replayed.status_code, replayed.json()) == (201, once.json())


def test_a_match_by_hand_beyond_the_match_sets_limits_is_refused(
    client: TestClient, engine: Engine, ready: None
) -> None:
    sides = {A1: "a", A2: "a", B1: "b", B2: "b"}
    beyond = next(
        items
        for items in ((A1, A2, B1), (A1, A2, B2), (A1, B1, B2), (A2, B1, B2))
        if abs(manual_difference([(sides[i], AMOUNT[i]) for i in items])) > LIMIT
    )
    r = command(client, body("manual_match", *beyond))
    assert r.status_code == 422, r.text
    assert f"matches by hand up to {LIMIT}" in r.json()["detail"]


def test_who_may_command_decide_and_read(client: TestClient, engine: Engine, ready: None) -> None:
    group, payout, line = G3, A3, B3
    for user in (REVIEWER, AUDITOR):
        assert command(client, body("unmatch", payout, line, group=group), user=user).status_code == 403
    assign(engine, "eu-preparer", "match_preparer", "EU01")
    assert command(client, body("unmatch", payout, line, group=group), user="eu-preparer").status_code == 404
    made = command(client, body("unmatch", payout, line, group=group), user=CONTROLLER)
    assert made.status_code == 201, made.text
    listed = client.get("/api/v1/matching/commands?entity_id=US01&status=in_run", headers=h(REVIEWER))
    assert listed.status_code == 200, listed.text
    assert [c["command_id"] for c in listed.json()["items"]] == [made.json()["command_id"]]
    mine = client.get("/api/v1/matching/commands?mine=true", headers=h(REVIEWER))
    assert mine.json()["items"] == []
    hidden = client.get(f"/api/v1/matching/commands/{made.json()['command_id']}", headers=h("eu-preparer"))
    assert hidden.status_code == 404
    unknown = client.get(f"/api/v1/matching/commands/{uuid.uuid4()}", headers=h(REVIEWER))
    assert unknown.status_code == 404
