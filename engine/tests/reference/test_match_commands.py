"""People's commands applied by a matching run, in pure Python (Gate 15b-2).

- **Confirm** a suggestion: its group is confirmed and its items matched for good; a rerun writes nothing.
- **Reject** a suggestion: its group is rejected and its items held, so the waterfall doesn't suggest them again
  until a person releases them.
- **Unmatch** a live group: it ends, its items are held, and the waterfall never makes it again; a person may then
  match them by hand, as a ``manual`` group held to the match set's limits (difference and currency).
- **Stale commands are refused whole:** an item at another version than the person saw, a group no longer in the
  state the command takes, a command naming part of a group, an item the match set doesn't have. A refused command
  changes nothing, and the commands after it still apply.
- **In order:** a command sees what the commands before it did.
- **Held items** keep their hold across runs until their source corrects or deletes them.
- **Deterministic:** a retry of the run writes the same rows, and replaying applied commands refuses each of them.
"""

from __future__ import annotations

from collections.abc import Sequence

from close_contracts.config.match_set import ManualMatch, MatchSet
from close_contracts.ids import hash_id
from close_contracts.matching_commands import NO_CURRENCY, CommandKind, ItemRef, MatchingCommand, manual_difference
from close_contracts.templates import BY_ID
from close_datagen.world import CALENDARS
from close_engine.reference.match_run import (
    MANUAL_RULE,
    Plan,
    State,
    plan_run,
)

from .test_match_run import (
    AS_OF,
    AT,
    BANK,
    SUGGESTING,
    Rows,
    applied,
    landing_row,
    matched_pair,
    moves,
    nothing,
    plan,
    rows,
    sources,
)

C = CommandKind


def command(
    kind: CommandKind,
    match_set: MatchSet,
    entity: str,
    state: State,
    *items: str,
    group: str | None = None,
    reason: str | None = None,
    versions: dict[str, int] | None = None,
) -> MatchingCommand:
    """A command naming ``items`` at the versions the person saw: their current ones in ``state`` by default."""
    seen = {i: int(state.items[i]["item_version"]) if i in state.items else 1 for i in items} | (versions or {})
    return MatchingCommand(
        kind=kind,
        match_set_id=match_set.match_set_id,
        entity_id=entity,
        group_id=group,
        items=tuple(ItemRef(item_id=i, item_version=seen[i]) for i in items),
        reason_code=reason,
    )


def run_with(
    match_set: MatchSet,
    entity: str,
    landing: Rows,
    state: State,
    commands: Sequence[tuple[str, MatchingCommand]],
    *,
    run_id: str,
) -> Plan:
    return plan_run(
        match_set,
        entity,
        sources(match_set, landing),
        state,
        run_id=run_id,
        at=AT,
        as_of=AS_OF,
        calendars=CALENDARS,
        commands=commands,
    )


def logged(done: Plan) -> set[tuple[str, str | None, str, str, str | None]]:
    return {(r["item_id"], r["from_status"], r["to_status"], r["reason"], r["command_id"]) for r in done.state_log}


def outcomes(done: Plan) -> list[tuple[str, str]]:
    return [(c["command_id"], c["outcome"]) for c in done.commands]


def suggested(match_set_id: str = SUGGESTING) -> tuple[MatchSet, Rows, State, str, list[str]]:
    """A first run that suggests one group, and that group's items."""
    match_set, landing = BY_ID[match_set_id], rows()
    first = plan(match_set, "EU01", landing)
    state = applied(State(), first)
    [group] = [g["group_id"] for g in first.groups if g["status"] == "pending"]
    return match_set, landing, state, group, sorted(state.members[group])


def test_a_confirmed_suggestion_is_matched_for_good_and_a_rerun_writes_nothing() -> None:
    match_set, landing, state, group, members = suggested()
    done = run_with(
        match_set,
        "EU01",
        landing,
        state,
        [("c1", command(C.CONFIRM, match_set, "EU01", state, *members, group=group))],
        run_id="r2",
    )
    assert done.commands == [
        {"command_id": "c1", "kind": "confirm", "outcome": "applied", "reason": None, "group_id": group}
    ]
    assert {r["group_id"]: (r["status"], r["command_id"], r["item_count"]) for r in done.groups} == {
        group: ("confirmed", "c1", 2)
    }
    assert {r["item_id"]: (r["status"], r["group_id"], r["suggestion_group_id"]) for r in done.items} == dict.fromkeys(
        members, ("matched", group, None)
    )
    assert logged(done) == {(i, "suggested", "matched", "confirmed", "c1") for i in members}
    assert done.group_items == []
    assert done.totals["groups"]["confirmed"] == 1
    assert done.totals["commands"] == {"applied": 1, "refused": 0}
    assert nothing(plan(match_set, "EU01", landing, applied(state, done), run_id="r3"))


def test_a_rejected_suggestion_holds_its_items_until_a_person_releases_them() -> None:
    match_set, landing, state, group, members = suggested()
    reject = command(C.REJECT, match_set, "EU01", state, *members, group=group, reason="not_the_same_payment")
    done = run_with(match_set, "EU01", landing, state, [("c1", reject)], run_id="r2")
    assert {r["group_id"]: (r["status"], r["reason_code"], r["command_id"]) for r in done.groups} == {
        group: ("rejected", "not_the_same_payment", "c1")
    }
    assert {r["item_id"]: (r["status"], r["group_id"], r["suggestion_group_id"]) for r in done.items} == dict.fromkeys(
        members, ("held", None, None)
    )
    assert logged(done) == {(i, "suggested", "held", "rejected", "c1") for i in members}
    assert done.totals["statuses"]["held"] == 2
    after = applied(state, done)
    assert nothing(plan(match_set, "EU01", landing, after, run_id="r3"))  # never suggested again while held

    # Released, they go back to the pool, and the run that releases them suggests them again, as a new group.
    released = run_with(
        match_set, "EU01", landing, after, [("c2", command(C.RELEASE, match_set, "EU01", after, *members))], run_id="r4"
    )
    [again] = [g for g in released.groups if g["status"] == "pending"]
    assert again["group_id"] != group
    assert again["command_id"] is None  # the waterfall made it
    for item_id in members:
        assert moves(released, item_id) == [("held", "open", "released"), ("open", "suggested", "suggested")]


def test_an_unmatched_group_is_never_made_again_and_its_items_can_be_matched_by_hand() -> None:
    bank, landing = BY_ID[BANK], rows()
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    group, payout, line = matched_pair(first, state)
    unmatch = command(C.UNMATCH, bank, "US01", state, payout, line, group=group, reason="wrong_pair")
    done = run_with(bank, "US01", landing, state, [("c1", unmatch)], run_id="r2")
    assert {r["group_id"]: (r["status"], r["reason_code"], r["command_id"]) for r in done.groups} == {
        group: ("unmatched", "wrong_pair", "c1")
    }
    assert logged(done) == {(i, "matched", "held", "unmatched", "c1") for i in (payout, line)}
    assert done.totals["groups"]["unmatched"] == 1
    after = applied(state, done)
    assert nothing(plan(bank, "US01", landing, after, run_id="r3"))  # the waterfall doesn't make it again

    match = command(C.MANUAL_MATCH, bank, "US01", after, line, payout, reason="agreed_with_treasury")
    by_hand = run_with(bank, "US01", landing, after, [("c2", match)], run_id="r4")
    [manual] = by_hand.groups
    assert manual["group_id"] == hash_id("group", BANK, "c2", MANUAL_RULE, *sorted([payout, line]))
    assert {k: manual[k] for k in ("rule_id", "match_type", "status", "ambiguous", "currency", "difference_minor")} == {
        "rule_id": None,
        "match_type": "manual",
        "status": "confirmed",
        "ambiguous": False,
        "currency": "USD",
        "difference_minor": 0,
    }
    assert (manual["reason_code"], manual["command_id"], manual["entity_id"], manual["item_count"]) == (
        "agreed_with_treasury",
        "c2",
        "US01",
        2,
    )
    assert {(r["item_id"], r["item_version"], r["role"]) for r in by_hand.group_items} == {
        (payout, 1, "a"),
        (line, 1, "b"),
    }
    assert {r["item_id"]: (r["status"], r["group_id"]) for r in by_hand.items} == {
        payout: ("matched", manual["group_id"]),
        line: ("matched", manual["group_id"]),
    }
    assert logged(by_hand) == {(i, "held", "matched", "manual_match", "c2") for i in (payout, line)}
    assert by_hand.totals["groups"]["manual"] == 1
    assert nothing(plan(bank, "US01", landing, applied(after, by_hand), run_id="r5"))


def test_a_match_by_hand_keeps_to_the_match_sets_difference_and_currency() -> None:
    bank, landing = BY_ID[BANK], rows()
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    pairs = [(g, *sorted(state.members[g], key=lambda i: state.items[i]["role"])) for g in sorted(state.groups)]
    (g1, payout_1, line_1), (g2, payout_2, line_2) = pairs[:2]
    unmatched = run_with(
        bank,
        "US01",
        landing,
        state,
        [
            ("c1", command(C.UNMATCH, bank, "US01", state, payout_1, line_1, group=g1)),
            ("c2", command(C.UNMATCH, bank, "US01", state, payout_2, line_2, group=g2)),
        ],
        run_id="r2",
    )
    after = applied(state, unmatched)
    crossed = [("c3", command(C.MANUAL_MATCH, bank, "US01", after, payout_1, line_2))]
    difference = abs(int(after.items[payout_1]["amount_minor"])) - abs(int(after.items[line_2]["amount_minor"]))
    assert difference != 0

    refused = run_with(bank, "US01", landing, after, crossed, run_id="r3")
    assert outcomes(refused) == [("c3", "refused")]
    assert f"the difference is {difference} in minor units of USD" in str(refused.commands[0]["reason"])
    assert nothing(refused)

    wide = bank.model_copy(update={"manual_match": ManualMatch(max_difference_minor=abs(difference))})
    allowed = run_with(wide, "US01", landing, after, crossed, run_id="r3")
    assert outcomes(allowed) == [("c3", "applied")]
    [manual] = allowed.groups
    assert (manual["currency"], manual["difference_minor"]) == ("USD", difference)


def test_a_match_by_hand_across_currencies_needs_a_match_set_that_allows_it() -> None:
    bank, landing = BY_ID[BANK], rows()
    state = applied(State(), plan(bank, "US01", landing))
    group = sorted(state.groups)[0]
    payout, line = sorted(state.members[group], key=lambda i: state.items[i]["role"])
    landing_row(landing, state.versions[payout])["currency"] = "cad"  # before any run: the two never matched
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    assert (state.items[payout]["status"], state.items[line]["status"]) == ("open", "open")
    match = [("c1", command(C.MANUAL_MATCH, bank, "US01", state, payout, line))]

    refused = run_with(bank, "US01", landing, state, match, run_id="r2")
    assert refused.commands[0]["reason"] == f"the items are in CAD, USD: {BANK} matches by hand in one currency"
    assert nothing(refused)

    across = bank.model_copy(update={"manual_match": ManualMatch(one_currency=False)})
    allowed = run_with(across, "US01", landing, state, match, run_id="r2")
    [manual] = allowed.groups
    assert (manual["currency"], manual["difference_minor"]) == (NO_CURRENCY, 0)  # each side shows its own


def test_a_command_on_what_changed_since_the_person_saw_it_is_refused_whole() -> None:
    bank, landing = BY_ID[BANK], rows()
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    group, payout, line = matched_pair(first, state)
    other = next(g for g in sorted(state.groups) if g != group)
    unmatch = command(C.UNMATCH, bank, "US01", state, payout, line, group=group)

    # The line was corrected after the person saw it: the correction breaks the group, and the command is refused.
    corrected = rows()
    landing_row(corrected, state.versions[line])["text"] += " CORRECTED"
    without = plan(bank, "US01", corrected, state, run_id="r2")
    stale = run_with(bank, "US01", corrected, state, [("c1", unmatch)], run_id="r2")
    assert outcomes(stale) == [("c1", "refused")]
    assert (stale.groups, stale.items, stale.state_log) == (without.groups, without.items, without.state_log)

    refusals = {
        "is at version 1 now, not 2": command(
            C.UNMATCH, bank, "US01", state, payout, line, group=group, versions={line: 2}
        ),
        "confirm takes a group that is pending": command(C.CONFIRM, bank, "US01", state, payout, line, group=group),
        "has 2 items and the command names 1": command(C.UNMATCH, bank, "US01", state, payout, group=group),
        "is not a live group": command(C.UNMATCH, bank, "US01", state, payout, line, group="no_such_group"),
        "hold takes items that are in_transit or open": command(C.HOLD, bank, "US01", state, payout),
        "is not in the results": command(C.HOLD, bank, "US01", state, "f" * 32),
        "the command is for": command(C.HOLD, bank, "UK01", state, payout),
    }
    named = [(f"c{n}", c) for n, c in enumerate(refusals.values(), 2)]
    good = ("c9", command(C.UNMATCH, bank, "US01", state, *sorted(state.members[other]), group=other))
    done = run_with(bank, "US01", landing, state, [*named, good], run_id="r2")
    assert outcomes(done) == [*((c, "refused") for c, _ in named), ("c9", "applied")]
    for (wanted, _), outcome in zip(refusals.items(), done.commands, strict=False):
        assert wanted in str(outcome["reason"]), (wanted, outcome["reason"])
    assert {r["group_id"]: r["status"] for r in done.groups} == {other: "unmatched"}  # only the good command's
    assert done.totals["commands"] == {"applied": 1, "refused": len(named)}


def test_commands_apply_in_the_order_they_were_made() -> None:
    match_set, landing, state, group, members = suggested()
    done = run_with(
        match_set,
        "EU01",
        landing,
        state,
        [
            ("c1", command(C.CONFIRM, match_set, "EU01", state, *members, group=group)),
            ("c2", command(C.UNMATCH, match_set, "EU01", state, *members, group=group)),
            ("c3", command(C.RELEASE, match_set, "EU01", state, members[0])),
            ("c4", command(C.HOLD, match_set, "EU01", state, members[0])),
        ],
        run_id="r2",
    )
    assert outcomes(done) == [("c1", "applied"), ("c2", "applied"), ("c3", "applied"), ("c4", "applied")]
    assert {r["group_id"]: (r["status"], r["command_id"]) for r in done.groups} == {group: ("unmatched", "c2")}
    assert moves(done, members[0]) == [
        ("suggested", "matched", "confirmed"),
        ("matched", "held", "unmatched"),
        ("held", "open", "released"),
        ("open", "held", "held"),
    ]
    assert {r["item_id"]: r["status"] for r in done.items} == dict.fromkeys(members, "held")


def test_a_held_item_keeps_its_hold_until_its_source_corrects_or_deletes_it() -> None:
    bank, landing = BY_ID[BANK], rows()
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    group, payout, line = matched_pair(first, state)
    unmatch = command(C.UNMATCH, bank, "US01", state, payout, line, group=group)
    state = applied(state, run_with(bank, "US01", landing, state, [("c1", unmatch)], run_id="r2"))

    landing_row(landing, state.versions[line])["text"] += " CORRECTED"
    corrected = plan(bank, "US01", landing, state, run_id="r3")
    assert moves(corrected, line) == [("held", "open", "source_corrected")]  # its partner is still held
    assert moves(corrected, payout) == []
    state = applied(state, corrected)

    landing["landing.stripe_payouts"].remove(landing_row(landing, state.versions[payout]))
    deleted = plan(bank, "US01", landing, state, run_id="r4")
    assert moves(deleted, payout) == [("held", "voided", "source_voided")]


def test_a_retry_writes_the_same_rows_and_replayed_commands_are_refused() -> None:
    bank, landing = BY_ID[BANK], rows()
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    group, payout, line = matched_pair(first, state)
    commands = [
        ("c1", command(C.UNMATCH, bank, "US01", state, payout, line, group=group)),
        ("c2", command(C.MANUAL_MATCH, bank, "US01", state, payout, line, versions={})),
    ]
    once = run_with(bank, "US01", landing, state, commands, run_id="r2")
    assert outcomes(once) == [("c1", "applied"), ("c2", "applied")]
    assert run_with(bank, "US01", landing, state, commands, run_id="r2") == once

    replayed = run_with(bank, "US01", landing, applied(state, once), commands, run_id="r3")
    assert outcomes(replayed) == [("c1", "refused"), ("c2", "refused")]
    assert nothing(replayed)


def test_a_manual_groups_difference_is_figured_as_an_automatic_groups() -> None:
    assert manual_difference([("a", 100), ("b", 100)]) == 0
    assert manual_difference([("a", -100), ("b", 90)]) == 10  # each side as an absolute amount
    assert manual_difference([("a", 60), ("a", 40), ("b", 120)]) == -20
    assert manual_difference([("a", 100), ("b", 60), ("c", 40)]) == 0  # the first side against the others
    assert manual_difference([("a", 100), ("a", -95)]) == 5  # one side nets
