"""Exceptions: items a match set leaves open past its threshold (Gate 15b-3), in pure Python.

- **Found by each run:** the items open on the run's date at least the match set's days after their transaction
  date, the oldest first, with what a person needs to see; the totals count them all.
- **Only open items:** matched, suggested, held and voided items are no exceptions, and a match set without a
  threshold has none.
- **Cleared:** the items a run matched or voided, which were neither before, so the app ends their exceptions.
- **Bounded:** a run reports its oldest exceptions up to its cap, and its totals count them all.
"""

from __future__ import annotations

from datetime import date

import pytest

from close_contracts.config.match_set import ManualMatch, MatchSet
from close_contracts.matching_commands import CommandKind
from close_contracts.templates import BY_ID
from close_engine.reference import match_run
from close_engine.reference.match_run import State

from .test_match_commands import command, run_with
from .test_match_run import BANK, Rows, applied, landing_row, matched_pair, plan, rows


def _apart() -> tuple[MatchSet, Rows, State, str, str]:
    """The bank match set with an exception threshold of 30 days, on tiny's rows with one payout's amount changed, so
    its pair stays open."""
    bank = BY_ID[BANK].model_copy(update={"exception_after_days": 30})
    landing = rows()
    first = plan(bank, "US01", landing)
    state = applied(State(), first)
    _, payout, line = matched_pair(first, state)
    landing_row(landing, state.versions[payout])["amount"] += 1  # the rules no longer pair it with its bank line
    return bank, landing, State(), payout, line


def test_items_open_past_the_threshold_are_exceptions_the_oldest_first() -> None:
    bank, landing, state, payout, line = _apart()
    done = plan(bank, "US01", landing, state, as_of=date(2026, 10, 1))  # months after tiny's July dates
    assert {e["item_id"] for e in done.exceptions} == {payout, line}
    assert [e["transaction_date"] for e in done.exceptions] == sorted(e["transaction_date"] for e in done.exceptions)
    first = done.exceptions[0]
    assert set(first) == {
        "item_id",
        "item_version",
        "role",
        "currency",
        "amount_minor",
        "transaction_date",
        "reference",
    }
    assert done.totals["exceptions"] == 2
    statuses = {r["item_id"]: r["status"] for r in done.items}
    assert {i for i, s in statuses.items() if s != "open"}.isdisjoint(e["item_id"] for e in done.exceptions)

    early = plan(bank, "US01", landing, state, as_of=date(2026, 7, 20))  # not yet 30 days after
    assert (early.exceptions, early.totals["exceptions"]) == ([], 0)
    never = plan(BY_ID[BANK], "US01", landing, state, as_of=date(2026, 10, 1))  # no threshold
    assert (never.exceptions, never.totals["exceptions"]) == ([], 0)


def test_held_items_are_no_exceptions_and_items_matched_by_hand_are_cleared() -> None:
    bank, landing, state, payout, line = _apart()
    bank = bank.model_copy(update={"manual_match": ManualMatch(max_difference_minor=10)})
    first = plan(bank, "US01", landing, state, run_id="r1", as_of=date(2026, 10, 1))
    state = applied(state, first)
    held = run_with(bank, "US01", landing, state, [("c1", command(CommandKind.HOLD, bank, "US01", state, payout))],
                    run_id="r2")  # fmt: skip
    assert {e["item_id"] for e in held.exceptions} == {line}  # the held payout is with a person
    assert held.cleared == []
    state = applied(state, held)

    match = command(CommandKind.MANUAL_MATCH, bank, "US01", state, payout, line)
    by_hand = run_with(bank, "US01", landing, state, [("c2", match)], run_id="r3")
    assert by_hand.commands[0]["outcome"] == "applied", by_hand.commands
    assert by_hand.exceptions == []
    assert by_hand.cleared == sorted([payout, line])


def test_a_run_reports_its_oldest_exceptions_up_to_its_cap_and_counts_them_all(monkeypatch: pytest.MonkeyPatch) -> None:
    bank, landing, state, _, _ = _apart()
    every = plan(bank, "US01", landing, state, as_of=date(2026, 10, 1)).exceptions
    monkeypatch.setattr(match_run, "EXCEPTIONS_REPORTED", 1)
    capped = plan(bank, "US01", landing, state, as_of=date(2026, 10, 1))
    assert capped.exceptions == every[:1]
    assert capped.totals["exceptions"] == len(every) == 2
