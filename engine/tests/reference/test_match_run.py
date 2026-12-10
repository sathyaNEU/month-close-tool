"""Matching runs continued from earlier runs' state, in pure Python (Gate 15a): the matching stand-in's plan.

- **A first run is the reference matcher.** Every template on ``tiny`` (seed 11), for each entity it covers, decides
  exactly the groups, statuses and digest of the reference matcher run on the same rows.
- **A rerun of the same inputs writes nothing.** Matched items are held; a suggestion made again keeps its group.
- **Corrections** (the roadmap's matching state rules): a changed row gets the next version and breaks its group, whose
  items are matched again; a row gone from its source gets a void version; one outside the match set's scope is voided
  without one; a row put back is restored. Each move is in the state log, in order.
- **Suggestions** an automatic rule now takes, or the run no longer makes, are superseded.
- **Orphans** of a run that never committed its items are superseded by the next run of their entity, and only
  theirs.
- **Timing:** open items are in transit until their expected clear date, then lapse.
- **Refusals:** an item that moved entity, a row a source rejects, and a match set the stand-in can't run.
- **What the read path reads** (Stage 15b): an item's row carries its version's fields, and a group its entity and
  size; rows written before Stage 15b get them from the next run, once.
"""

from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from functools import cache
from typing import Any

import pytest

from close_contracts.config.match_set import MatchSet
from close_contracts.default_sources import DEFAULT_SOURCES, source_key
from close_contracts.personal import TEST_KEY, Tokenizer
from close_contracts.table_schemas import ITEM_FIELD_NAMES
from close_contracts.templates import BY_ID, MATCH_SETS
from close_datagen.generate import generate
from close_datagen.profiles import PROFILES
from close_datagen.world import CALENDARS
from close_engine.reference.match_run import (
    LIVE,
    Plan,
    RefusedError,
    SourceRows,
    State,
    plan_run,
    restricted,
    row_hash,
)
from close_engine.reference.matcher import run
from close_engine.reference.runner import digest, normalize_all

AT = datetime(2026, 10, 1, 9, tzinfo=UTC)
AS_OF = date(2026, 10, 1)
SOURCES = {s.source_id: s for s in DEFAULT_SOURCES}
BANK = "t3_stripe_bank_bai2_us01"  # Stripe payouts to BAI2 credits, US01: three automatic pairs on tiny
SUGGESTING = "t3_adyen_bank_camt053_eu01"  # three automatic pairs and one late credit suggested, EU01
Rows = dict[str, list[dict[str, Any]]]


@cache
def _generated() -> Rows:
    return generate(11, PROFILES["tiny"], "match-run", tokenizer=Tokenizer(TEST_KEY)).rows


def rows() -> Rows:
    """A copy of tiny's landing rows to change."""
    return copy.deepcopy(_generated())


def sources(match_set: MatchSet, landing: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[SourceRows]:
    return [
        SourceRows(SOURCES[b.source_id], landing.get(SOURCES[b.source_id].landing_table, []), 7)
        for b in match_set.sources
    ]


def plan(
    match_set: MatchSet,
    entity: str,
    landing: Rows,
    state: State | None = None,
    *,
    run_id: str = "r1",
    as_of: date = AS_OF,
) -> Plan:
    return plan_run(
        match_set,
        entity,
        sources(match_set, landing),
        state or State(),
        run_id=run_id,
        at=AT,
        as_of=as_of,
        calendars=CALENDARS,
    )


def applied(state: State, done: Plan, *, items: bool = True) -> State:
    """The tables after a plan's rows are written (``items=False``: a run that died before committing its items)."""
    versions = dict(state.versions)
    for r in done.item_versions:
        if r["item_id"] not in versions or versions[r["item_id"]]["item_version"] < r["item_version"]:
            versions[r["item_id"]] = r
    groups = {**state.groups, **{r["group_id"]: r for r in done.groups}}
    members = {g: list(ids) for g, ids in state.members.items()}
    for r in done.group_items:
        members.setdefault(r["group_id"], []).append(r["item_id"])
    return State(
        items={**state.items, **({r["item_id"]: r for r in done.items} if items else {})},
        versions=versions,
        groups={g: r for g, r in groups.items() if r["status"] in LIVE},
        members=members,
        timing={**state.timing, **{r["item_id"]: r for r in done.timing}},
    )


def nothing(done: Plan) -> bool:
    return not (done.item_versions or done.group_items or done.groups or done.timing or done.state_log or done.items)


def moves(done: Plan, item_id: str) -> list[tuple[str | None, str, str]]:
    return [(r["from_status"], r["to_status"], r["reason"]) for r in done.state_log if r["item_id"] == item_id]


def landing_row(landing: Rows, version: Mapping[str, Any]) -> dict[str, Any]:
    """The landing row behind an item version."""
    source = SOURCES[version["data_source_id"]]
    return next(
        r
        for r in landing[source.landing_table]
        if source_key([r[k] for k in source.identity_key]) == version["source_key"]
    )


def matched_pair(done: Plan, state: State) -> tuple[str, str, str]:
    """A group of two and its (payout, bank line) items."""
    group = next(g for g in done.groups if g["status"] == "active")
    ids = sorted((r["item_id"] for r in done.group_items if r["group_id"] == group["group_id"]),
                 key=lambda i: state.versions[i]["data_source_id"] != "stripe_payouts")  # fmt: skip
    return group["group_id"], ids[0], ids[1]


@pytest.mark.parametrize(
    ("match_set", "entity"),
    [(m, e) for m in MATCH_SETS for e in m.entity_ids],
    ids=lambda v: v if isinstance(v, str) else v.match_set_id,
)
def test_a_first_run_decides_what_the_reference_matcher_decides(match_set: MatchSet, entity: str) -> None:
    landing = _generated()
    done = plan(match_set, entity, landing)
    one = match_set.model_copy(update={"entity_ids": (entity,)})
    expected = run(one, normalize_all(landing, CALENDARS), run_id="r1", calendars=CALENDARS, as_of=AS_OF)
    assert done.totals["digest"] == digest(expected)
    assert {g["group_id"]: (g["rule_id"], g["status"], g["ambiguous"]) for g in done.groups} == {
        g.group_id: (g.rule_id, g.status, g.ambiguous) for g in expected.groups
    }
    assert {(r["group_id"], r["item_id"]) for r in done.group_items} == {
        (g.group_id, i) for g in expected.groups for i in g.item_ids
    }
    assert {r["item_id"]: r["status"] for r in done.items} == expected.status
    active = {i: g.group_id for g in expected.groups if g.status == "active" for i in g.item_ids}
    assert {r["item_id"]: r["group_id"] for r in done.items if r["group_id"]} == active
    assert {r["item_id"] for r in done.item_versions} == set(expected.members)
    assert {r["item_version"] for r in done.item_versions} == {1}
    assert [(r["from_status"], r["seq"]) for r in done.state_log] == [(None, 1)] * len(expected.members)
    assert done.totals["items"] == done.totals["pool"] == len(expected.members)


@pytest.mark.parametrize(
    ("match_set", "entity"),
    [(m, e) for m in MATCH_SETS for e in m.entity_ids],
    ids=lambda v: v if isinstance(v, str) else v.match_set_id,
)
def test_a_rerun_of_the_same_inputs_writes_nothing(match_set: MatchSet, entity: str) -> None:
    landing = _generated()
    first = plan(match_set, entity, landing)
    again = plan(match_set, entity, landing, applied(State(), first), run_id="r2")
    assert nothing(again), again.totals
    assert again.totals["held"] == first.totals["statuses"].get("matched", 0)
    assert again.totals["groups"]["kept"] == first.totals["groups"]["suggested"]
    assert again.totals["statuses"] == first.totals["statuses"]


def test_a_corrected_row_breaks_its_group_and_the_run_matches_it_again() -> None:
    bank = BY_ID[BANK]
    landing = rows()
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    group, payout, line = matched_pair(first, state)
    landing_row(landing, state.versions[line])["text"] += " CORRECTED"  # still a Stripe credit: in scope
    second = plan(bank, "US01", landing, state, run_id="r2")
    assert [(r["item_id"], r["item_version"]) for r in second.item_versions] == [(line, 2)]
    ended = {r["group_id"]: (r["status"], r["reason_code"]) for r in second.groups}
    assert ended[group] == ("broken", "source_corrected")
    again = [g for g, (status, _) in ended.items() if status == "active"]
    assert len(again) == 1
    assert {r["item_id"] for r in second.group_items if r["group_id"] == again[0]} == {payout, line}
    assert moves(second, line) == [("matched", "open", "source_corrected"), ("open", "matched", "auto_rule")]
    assert moves(second, payout) == [("matched", "open", "group_broken"), ("open", "matched", "auto_rule")]
    assert {r["item_id"]: (r["group_id"], r["item_version"]) for r in second.items} == {
        line: (again[0], 2),
        payout: (again[0], 1),
    }
    assert second.totals["corrected"] == 1
    assert second.totals["groups"]["broken"] == 1
    assert nothing(plan(bank, "US01", landing, applied(state, second), run_id="r3"))


def test_rows_out_of_scope_or_gone_are_voided_their_partners_reopen_and_a_row_put_back_is_restored() -> None:
    bank = BY_ID[BANK]
    landing = rows()
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    group, payout, line = matched_pair(first, state)
    landing_row(landing, state.versions[line])["text"] = "WIRE FROM A CUSTOMER"  # still a BAI2 line, not Stripe's
    second = plan(bank, "US01", landing, state, run_id="r2")
    assert second.item_versions == []  # the line still exists: other match sets may use it
    assert moves(second, line) == [("matched", "voided", "out_of_scope")]
    assert moves(second, payout) == [("matched", "open", "group_broken")]
    assert {r["item_id"]: (r["status"], r["item_version"]) for r in second.items} == {
        line: ("voided", 1),
        payout: ("open", 1),
    }
    assert {r["group_id"]: r["status"] for r in second.groups} == {group: "broken"}
    state = applied(state, second)

    # The payout's row is deleted: a void version, carrying its last content.
    deleted = landing_row(landing, state.versions[payout])
    landing["landing.stripe_payouts"].remove(deleted)
    third = plan(bank, "US01", landing, state, run_id="r3")
    [void] = third.item_versions
    assert (void["item_id"], void["item_version"], void["is_void"], void["amount_minor"]) == (
        payout,
        2,
        True,
        state.versions[payout]["amount_minor"],
    )
    assert moves(third, payout) == [("open", "voided", "source_voided")]
    state = applied(state, third)
    assert nothing(plan(bank, "US01", landing, state, run_id="r4"))

    # Both rows put back: restored, and matched again in a new group.
    landing["landing.stripe_payouts"].append(deleted)
    landing_row(landing, state.versions[line])["text"] = _generated_text(state.versions[line])
    fifth = plan(bank, "US01", landing, state, run_id="r5")
    assert sorted((r["item_id"], r["item_version"], r["is_void"]) for r in fifth.item_versions) == [(payout, 3, False)]
    assert moves(fifth, payout) == [("voided", "open", "source_restored"), ("open", "matched", "auto_rule")]
    assert moves(fifth, line) == [("voided", "open", "source_restored"), ("open", "matched", "auto_rule")]
    restored = {r["item_id"]: r for r in fifth.items}
    assert restored[payout]["group_id"] == restored[line]["group_id"] != group


def _generated_text(version: Mapping[str, Any]) -> str:
    return str(landing_row(_generated(), version)["text"])


def test_a_suggestion_is_kept_while_the_run_makes_it_and_superseded_when_a_rule_takes_its_items() -> None:
    suggesting = BY_ID[SUGGESTING]
    landing = rows()
    first = plan(suggesting, "EU01", landing)
    state = applied(State(), first)
    [suggestion] = [g for g in first.groups if g["status"] == "pending"]
    members = sorted(r["item_id"] for r in first.group_items if r["group_id"] == suggestion["group_id"])
    assert nothing(plan(suggesting, "EU01", landing, state, run_id="r2"))

    # A credit on time for the same settlement arrives: the automatic rule takes the Adyen item.
    [line] = [i for i in members if state.versions[i]["data_source_id"] == "bank_camt053"]
    [adyen] = [i for i in members if i != line]
    late = landing_row(landing, state.versions[line])
    on_time = {**late, "line_id": "9999", "value_date": state.versions[adyen]["transaction_date"]}
    landing["landing.bank_statement_lines"].append(on_time)
    second = plan(suggesting, "EU01", landing, state, run_id="r3")
    assert {r["group_id"]: (r["status"], r["reason_code"]) for r in second.groups if r["group_id"] in state.groups} == {
        suggestion["group_id"]: ("superseded", "superseded")
    }
    assert moves(second, adyen) == [("suggested", "matched", "auto_rule")]
    assert moves(second, line) == [("suggested", "open", "suggestion_withdrawn")]
    assert second.totals["groups"]["superseded"] == 1


def test_orphans_of_a_run_that_never_committed_its_items_are_superseded_by_the_next_run_of_their_entity() -> None:
    payouts = BY_ID["t2_stripe_payouts"]
    landing = _generated()
    dead = plan(payouts, "US01", landing, run_id="dead")
    uk_dead = plan(payouts, "UK01", landing, run_id="uk-dead")
    state = applied(applied(State(), dead, items=False), uk_dead, items=False)
    again = plan(payouts, "US01", landing, state, run_id="r2")
    orphans = {g["group_id"] for g in dead.groups if g["status"] in LIVE}
    assert {
        r["group_id"]: (r["status"], r["reason_code"]) for r in again.groups if r["created_run_id"] == "dead"
    } == dict.fromkeys(orphans, ("superseded", "incomplete_run"))
    assert not [r for r in again.groups if r["created_run_id"] == "uk-dead"]  # UK01's are UK01's to settle
    assert again.totals["groups"]["orphaned"] == len(orphans)
    assert {r["group_id"] for r in again.items if r["group_id"]} <= {
        r["group_id"] for r in again.groups if r["created_run_id"] == "r2"
    }
    assert again.item_versions == []  # the dead run's versions stand


def test_open_items_are_in_transit_until_their_expected_clear_date_then_they_lapse() -> None:
    base = BY_ID["t2_stripe_payouts"]
    landing = _generated()
    first = plan(base, "US01", landing)
    left = sorted(r["item_id"] for r in first.items if r["status"] == "open")
    assert left
    roles = {r["item_id"]: r["role"] for r in first.items}
    role = roles[left[0]]
    timed = MatchSet.model_validate(
        base.model_dump(mode="json")
        | {
            "timing_rules": [
                {
                    "rule_id": "settles",
                    "role": role,
                    "when": {"lit": True, "type": "boolean"},
                    "expected_clear_business_days": 5,
                    "calendar": "US_FED",
                }
            ]
        }
    )
    versions = {r["item_id"]: r for r in first.item_versions}
    day = min(versions[i]["transaction_date"] for i in left if roles[i] == role)
    early = plan(timed, "US01", landing, as_of=day)
    transit = sorted(r["item_id"] for r in early.items if r["status"] == "in_transit")
    assert transit
    assert {(r["item_id"], r["rule_id"]) for r in early.timing} == {(i, "settles") for i in transit}
    assert all(r["expected_clear_date"] >= day for r in early.timing)
    state = applied(State(), early)
    assert nothing(plan(timed, "US01", landing, state, run_id="r2", as_of=day))
    later = plan(timed, "US01", landing, state, run_id="r3", as_of=date(2026, 12, 31))
    assert {i: moves(later, i) for i in transit} == {i: [("in_transit", "open", "transit_lapsed")] for i in transit}
    assert later.timing == []


def test_an_item_that_moved_entity_or_a_rejected_row_refuses_the_run() -> None:
    bank = BY_ID[BANK]
    landing = rows()
    state = applied(State(), plan(bank, "US01", landing))
    _, payout, _ = matched_pair(plan(bank, "US01", landing), state)
    moved = copy.deepcopy(landing)
    landing_row(moved, state.versions[payout])["account_id"] = "acct_1PlatformUK01"
    with pytest.raises(RefusedError, match="moved between entities"):
        plan(bank, "US01", moved, state, run_id="r2")
    rejected = copy.deepcopy(landing)
    landing_row(rejected, state.versions[payout])["amount"] = None
    with pytest.raises(RefusedError, match="stripe_payouts rejected 1 rows"):
        plan(bank, "US01", rejected, state, run_id="r2")


def test_a_match_set_the_stand_in_cant_run_is_refused() -> None:
    bank = BY_ID[BANK]
    with pytest.raises(RefusedError, match="doesn't cover UK01"):
        restricted(bank, "UK01")
    across = bank.model_copy(update={"kind": "intercompany"})
    with pytest.raises(RefusedError, match="across entities"):
        restricted(across, "US01")
    spec = bank.model_dump(mode="json")
    spec["pass_rules"][0]["kind"] = "M:M"
    with pytest.raises(RefusedError, match=r"kinds \['M:M'\]"):
        restricted(MatchSet.model_validate(spec), "US01")
    assert restricted(bank, "US01").entity_ids == ("US01",)


def test_a_row_hash_depends_on_the_values_not_their_order() -> None:
    assert row_hash({"a": 1, "b": date(2026, 7, 1)}) == row_hash({"b": date(2026, 7, 1), "a": 1})
    assert row_hash({"a": 1}) != row_hash({"a": 2})


SHOWN = (*ITEM_FIELD_NAMES, "source_key")


@pytest.mark.parametrize("match_set_id", [BANK, SUGGESTING])
def test_an_items_row_carries_its_versions_fields_and_a_group_its_entity_and_size(match_set_id: str) -> None:
    match_set = BY_ID[match_set_id]
    entity = match_set.entity_ids[0]
    done = plan(match_set, entity, rows())
    versions = {r["item_id"]: r for r in done.item_versions}
    assert done.items
    for item in done.items:
        assert {k: item[k] for k in SHOWN} == {k: versions[item["item_id"]][k] for k in SHOWN}
        assert item["entity_id"] == entity
    size = Counter(r["group_id"] for r in done.group_items)
    assert done.groups
    for group in done.groups:
        assert (group["entity_id"], group["item_count"]) == (entity, size[group["group_id"]])


def test_rows_written_before_stage_15b_get_their_fields_from_the_next_run_once() -> None:
    match_set = BY_ID[SUGGESTING]
    landing = rows()
    state = applied(State(), plan(match_set, "EU01", landing))
    assert any(g["status"] == "pending" for g in state.groups.values())  # a suggestion among the live groups
    before = State(
        items={i: {k: v for k, v in r.items() if k not in SHOWN} for i, r in state.items.items()},
        versions=state.versions,
        groups={
            g: {k: v for k, v in r.items() if k not in ("entity_id", "item_count")} for g, r in state.groups.items()
        },
        members=state.members,
        timing=state.timing,
    )
    filled = plan(match_set, "EU01", landing, before, run_id="r2")
    assert (filled.item_versions, filled.group_items, filled.state_log, filled.timing) == ([], [], [], [])  # no moves
    assert {r["item_id"] for r in filled.items} == set(state.items)
    for item in filled.items:
        assert {k: item[k] for k in SHOWN} == {k: state.items[item["item_id"]][k] for k in SHOWN}
        assert (item["status"], item["group_id"]) == (
            state.items[item["item_id"]]["status"],
            state.items[item["item_id"]]["group_id"],
        )
    assert {r["group_id"] for r in filled.groups} == set(state.groups)
    for group in filled.groups:
        earlier = state.groups[group["group_id"]]
        assert (group["status"], group["entity_id"], group["item_count"]) == (
            earlier["status"],
            "EU01",
            earlier["item_count"],
        )
    assert nothing(plan(match_set, "EU01", landing, applied(before, filled), run_id="r3"))


@pytest.mark.parametrize("match_set_id", [BANK, SUGGESTING])
def test_a_matched_item_carries_when_its_match_cleared_and_no_other_item_does(match_set_id: str) -> None:
    """Stage 15e-3: a matched item's clearing date is the latest transaction date among its match's members, so a
    reconciliation finds what was still open at a period's end; any other item has none."""
    match_set = BY_ID[match_set_id]
    entity = match_set.entity_ids[0]
    landing = rows()
    done = plan(match_set, entity, landing)
    by_id = {r["item_id"]: r for r in done.items}
    members: dict[str, list[str]] = {}
    for r in done.group_items:
        members.setdefault(r["group_id"], []).append(r["item_id"])
    matched = [r for r in done.items if r["status"] == "matched"]
    assert matched
    for item in done.items:
        if item["status"] == "matched":
            dates = [by_id[i]["transaction_date"] for i in members[item["group_id"]]]
            assert item["cleared_on"] == max(dates)
        else:
            assert item["cleared_on"] is None
    assert nothing(plan(match_set, entity, landing, applied(State(), done), run_id="r2"))


def test_rows_written_before_v015_get_their_clearing_date_from_the_next_run_once() -> None:
    match_set = BY_ID[BANK]
    landing = rows()
    state = applied(State(), plan(match_set, "US01", landing))
    before = State(
        items={i: {k: v for k, v in r.items() if k != "cleared_on"} for i, r in state.items.items()},
        versions=state.versions,
        groups=state.groups,
        members=state.members,
        timing=state.timing,
    )
    filled = plan(match_set, "US01", landing, before, run_id="r2")
    assert (filled.item_versions, filled.group_items, filled.state_log, filled.groups) == ([], [], [], [])
    assert {r["item_id"] for r in filled.items} == {i for i, r in state.items.items() if r["cleared_on"] is not None}
    assert all(r["cleared_on"] == state.items[r["item_id"]]["cleared_on"] for r in filled.items)
    assert nothing(plan(match_set, "US01", landing, applied(before, filled), run_id="r3"))
