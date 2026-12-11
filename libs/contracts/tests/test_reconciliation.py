"""Account reconciliations' contract (Stage 8c): profiles refuse what can't be certified, and the arithmetic of a
reconciliation is exact."""

from __future__ import annotations

import hashlib
from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from close_contracts.config.reconciliation import (
    ReconProfile,
    ReconProfiles,
    Statements,
    accrual_open,
    accrual_overdue,
    age_bucket,
    age_days,
    allowance,
    amortized_by,
    amortized_in,
    auto_certifies,
    checklist_gaps,
    day_end_balances,
    last_month,
    month_after,
    months_from,
    open_each_day,
    previous_period,
    schedule_balance,
    statement_sha256,
    unamortized,
    unexplained,
    within,
)


def profile(**fields: Any) -> ReconProfile:
    body: dict[str, Any] = {
        "profile_id": "psp_clearing",
        "name": "PSP clearing",
        "account": "1120",
        "preparer": "1001",
        "reviewer": "1004",
    }
    return ReconProfile.model_validate(body | fields)


def test_a_profile_refuses_what_could_not_be_certified() -> None:
    for fields, message in (
        ({"reviewer": "1001"}, "different people"),
        ({"risk": "high"}, "needs an approver"),
        ({"approver": "1005"}, "only a high-risk"),
        ({"risk": "high", "approver": "1004"}, "different people"),
        ({"risk": "high", "approver": "1005", "auto_certify": "zero_balance"}, "never certified automatically"),
        ({"entities": ["US01", "US01"]}, "distinct"),
        ({"tolerance_minor": {"USD": -1}}, "from 0"),
        ({"tolerance_minor": {"usd": 1}}, "currency code"),
    ):
        with pytest.raises(ValidationError, match=message):
            profile(**fields)
    assert profile(risk="high", approver="1005").approver == "1005"


def test_a_supporting_balance_from_a_match_set_names_one_side_of_it_and_only_then() -> None:
    """Stage 15e-3: the items of one side of a match set, open at the period's end, as the supporting balance; their
    sign kept unless the account carries the opposite one."""
    support = {"match_set_id": "t3_stripe_bank_bai2_us01", "side": "a"}
    found = profile(supporting="match_set", matching=support)
    assert found.matching is not None
    assert (found.matching.match_set_id, found.matching.side, found.matching.negate) == (
        "t3_stripe_bank_bai2_us01",
        "a",
        False,
    )
    assert profile(supporting="match_set", matching=support | {"negate": True}).matching.negate  # type: ignore[union-attr]
    for fields in (
        {"supporting": "match_set"},  # no match set named
        {"matching": support},  # a match set named for a balance typed in
        {"supporting": "psp_balance", "matching": support},
    ):
        with pytest.raises(ValidationError, match="names it in matching, and only then"):
            profile(**fields)
    for bad in ({"match_set_id": "Not A Slug", "side": "a"}, support | {"side": "d"}, support | {"extra": 1}):
        with pytest.raises(ValidationError):
            profile(supporting="match_set", matching=bad)


def test_profiles_are_unique_and_an_account_is_reconciled_once_per_entity() -> None:
    with pytest.raises(ValidationError, match="unique"):
        ReconProfiles(profiles_id="sample_recs", name="Recs", profiles=(profile(), profile()))
    with pytest.raises(ValidationError, match="reconciled twice"):
        ReconProfiles(
            profiles_id="sample_recs",
            name="Recs",
            profiles=(profile(), profile(profile_id="other", entities=["US01"])),
        )
    split = ReconProfiles(
        profiles_id="sample_recs",
        name="Recs",
        profiles=(profile(entities=["EU01"]), profile(profile_id="other", entities=["US01"], frequency="quarterly")),
    )
    assert [p.profile_id for p in split.due("US01", "2026-09")] == ["other"]  # quarterly: each quarter's last month
    assert [p.profile_id for p in split.due("US01", "2026-08")] == []
    assert [p.profile_id for p in split.due("EU01", "2026-08")] == ["psp_clearing"]


def test_the_unexplained_difference_and_the_tolerance_are_exact() -> None:
    assert unexplained(10**17 + 1, 10**17, [1]) == 0  # past 2**53, still exact
    assert unexplained(500, 300, [150, 25]) == 25
    assert (within(-25, 25), within(26, 25)) == (True, False)


def test_an_item_ages_from_the_day_it_arose() -> None:
    end = date(2026, 9, 30)
    assert [age_bucket(age_days(date(2026, 9, d), end)) for d in (30, 1)] == ["0-30", "0-30"]
    assert age_bucket(age_days(date(2026, 8, 1), end)) == "31-60"
    assert age_bucket(age_days(date(2026, 7, 2), end)) == "61-90"
    assert age_bucket(age_days(date(2026, 7, 1), end)) == "over-90"
    assert age_days(date(2026, 10, 3), end) == 0  # never negative


def test_each_auto_certification_rule() -> None:
    def certify(rule: Any, **kw: Any) -> bool:
        base: dict[str, Any] = {
            "gl_minor": 0,
            "supporting_minor": 0,
            "unexplained_minor": 0,
            "tolerance_minor": 0,
            "activity_minor": 0,
            "lines": 0,
            "previous": None,
        }
        ok, evidence = auto_certifies(rule, **(base | kw))
        assert evidence["rule"] == rule
        return ok

    assert certify("zero_balance")
    assert not certify("zero_balance", gl_minor=5, supporting_minor=5)
    assert not certify(None)
    assert not certify("no_activity", gl_minor=700, supporting_minor=700)  # nothing certified before
    previous = {"gl_minor": 700}
    assert certify("no_activity", gl_minor=700, supporting_minor=700, previous=previous)
    assert not certify("no_activity", gl_minor=700, supporting_minor=700, activity_minor=1, previous=previous)
    assert not certify("no_activity", gl_minor=700, supporting_minor=700, lines=2, previous=previous)  # offsetting
    assert certify("within_tolerance_of_last", gl_minor=705, supporting_minor=705, tolerance_minor=5, previous=previous)
    assert not certify(
        "within_tolerance_of_last", gl_minor=706, supporting_minor=706, tolerance_minor=5, previous=previous
    )
    assert not certify("zero_balance", unexplained_minor=1)  # an unexplained difference certifies nothing


def test_the_allowance_is_the_larger_of_the_amount_and_the_percentage() -> None:
    """Stage 17a: a percentage of the GL balance's absolute value, rounded down to a minor unit, beside the amount."""
    assert allowance(1_000_000, 500, 100) == (10_000, "percentage")  # 1%
    assert allowance(-1_000_000, 500, 100) == (10_000, "percentage")  # of the absolute value
    assert allowance(10_000, 500, 100) == (500, "amount")  # 1% is 100
    assert allowance(999_999, 0, 1) == (99, "percentage")  # 0.01% of 999,999 is 99.9999: rounded down
    assert allowance(50_000, 500, 100) == (500, "amount")  # a tie is the amount's
    assert allowance(None, 500, 10_000) == (500, "amount")  # no GL balance read yet
    assert allowance(7, 0, 0) == (0, "amount")
    assert profile(tolerance_bps=10_000).tolerance_bps == 10_000
    with pytest.raises(ValidationError):
        profile(tolerance_bps=10_001)


def test_the_matched_rule_is_for_a_reconciliation_supported_by_a_match_set() -> None:
    support = {"match_set_id": "t3_stripe_bank_bai2_us01", "side": "a"}
    found = profile(supporting="match_set", matching=support, auto_certify="matched")
    assert (found.stale_after_days, found.stale_after()) == (None, 30)
    assert (
        profile(supporting="match_set", matching=support, auto_certify="matched", stale_after_days=5).stale_after() == 5
    )
    assert profile(auto_certify="zero_balance").stale_after() is None
    for fields, message in (
        ({"auto_certify": "matched"}, "supported by a match set"),
        ({"supporting": "match_set", "matching": support, "stale_after_days": 5}, "matched rule's"),
        ({"auto_certify": "zero_balance", "stale_after_days": 5}, "matched rule's"),
        ({"risk": "high", "approver": "1005", "supporting": "match_set", "matching": support,
          "auto_certify": "matched"}, "never certified automatically"),
    ):  # fmt: skip
        with pytest.raises(ValidationError, match=message):
            profile(**fields)


def test_the_matched_rule_needs_a_run_after_the_period_and_no_stale_item() -> None:
    base: dict[str, Any] = {"gl_minor": 3_050, "supporting_minor": 3_050, "unexplained_minor": 0, "tolerance_minor": 0,
                            "activity_minor": 3_050, "lines": 4, "previous": None}  # fmt: skip
    read = {"run_id": "r1", "after_period_end": True, "oldest_open_days": 25, "stale_after_days": 30}
    assert auto_certifies("matched", **base, matching=read)[0]
    assert auto_certifies("matched", **base, matching=read | {"oldest_open_days": None})[0]  # nothing still open
    for matching, reason in (
        (None, "hasn't been read"),
        (read | {"after_period_end": False}, "before the period ended"),
        (read | {"stale_after_days": 20}, "25 days old"),
    ):
        ok, evidence = auto_certifies("matched", **base, matching=matching)
        assert not ok
        assert reason in evidence["reason"]
    ok, evidence = auto_certifies("matched", **base | {"unexplained_minor": 1}, matching=read)
    assert (ok, evidence["reason"]) == (False, "the difference isn't explained")


def test_a_template_names_where_its_supporting_balance_comes_from() -> None:
    """Stage 17b: a prepaid or accrual reconciliation's balance is its schedule's, and only theirs; a bank
    reconciliation's is the statement's, entered."""
    assert profile().template == "standard"
    assert profile(template="prepaid", supporting="schedule").supporting == "schedule"
    assert profile(template="accrual", supporting="schedule").template == "accrual"
    assert profile(template="bank").supporting == "entered"
    for fields, message in (
        ({"template": "prepaid"}, "is its schedule"),
        ({"supporting": "schedule"}, "is its schedule"),
        ({"template": "standard", "supporting": "schedule"}, "is its schedule"),
        ({"template": "bank", "supporting": "schedule"}, "is its schedule"),
        ({"template": "bank", "supporting": "psp_balance"}, "the statement's, entered"),
        ({"template": "monthly"}, "Input should be"),
    ):
        with pytest.raises(ValidationError, match=message):
            profile(**fields)


def test_months_count_across_a_year() -> None:
    assert (
        months_from("2026-11", "2027-02"),
        months_from("2026-09", "2026-09"),
        months_from("2026-09", "2026-07"),
    ) == (
        3,
        0,
        -2,
    )
    assert (month_after("2026-11", 2), month_after("2026-01", -1), month_after("2026-12", 13)) == (
        "2027-01",
        "2025-12",
        "2028-01",
    )
    assert (previous_period("2026-01"), previous_period("2026-10")) == ("2025-12", "2026-09")
    assert (last_month("2026-09", 3), last_month("2026-07", 12), last_month("2026-05", 1)) == (
        "2026-11",
        "2027-06",
        "2026-05",
    )


def test_a_prepaid_line_amortizes_straight_line_with_the_rounding_in_its_last_month() -> None:
    """Each month the amount divided by the term, rounded down; the last month what is left, so the total is exact."""
    months = ["2026-08", "2026-09", "2026-10", "2026-11", "2026-12"]
    assert [amortized_in(1_000, "2026-09", 3, m) for m in months] == [0, 333, 333, 334, 0]
    assert [unamortized(1_000, "2026-09", 3, m) for m in months] == [1_000, 667, 334, 0, 0]
    assert sum(amortized_in(1_000, "2026-09", 3, m) for m in months) == 1_000
    assert [amortized_in(5, "2026-12", 3, m) for m in ("2026-12", "2027-01", "2027-02")] == [1, 1, 3]  # across years
    assert (amortized_by(700, "2026-09", 1, "2026-08"), amortized_by(700, "2026-09", 1, "2026-09")) == (0, 700)
    assert [amortized_in(2, "2026-01", 12, f"2026-{m:02d}") for m in range(1, 13)] == [0] * 11 + [2]  # under 1 a month
    for amount, months_ in ((1, 1), (1_234_567, 7), (10**18 - 1, 360)):
        last = last_month("2026-01", months_)
        assert amortized_by(amount, "2026-01", months_, last) == amount
        assert unamortized(amount, "2026-01", months_, month_after(last, -1)) == amount - amount // months_ * (
            months_ - 1
        )


def test_an_accrual_is_open_until_it_settles_and_overdue_after_its_month() -> None:
    assert accrual_open("2026-09", None, "2026-09")
    assert not accrual_open("2026-10", None, "2026-09")  # not accrued yet
    assert accrual_open("2026-08", "2026-10", "2026-09")  # settled after the period
    assert not accrual_open("2026-08", "2026-09", "2026-09")
    assert accrual_overdue("2026-08", None, "2026-09")
    assert not accrual_overdue("2026-09", None, "2026-09")  # its month isn't over
    assert not accrual_overdue("2026-08", "2026-09", "2026-09")  # settled
    assert not accrual_overdue(None, None, "2026-09")


def test_a_schedules_balance_is_its_remainders_or_its_open_accruals_negated() -> None:
    prepaid = [
        {"amount_minor": 1_200, "starts": "2026-07", "months": 12},
        {"amount_minor": 1_000, "starts": "2026-09", "months": 3},
        {"amount_minor": 600, "starts": "2026-10", "months": 6},
    ]
    assert schedule_balance("prepaid", prepaid, "2026-09") == 900 + 667 + 600
    accruals = [
        {"amount_minor": 2_500, "starts": "2026-08", "settled_in": "2026-09"},
        {"amount_minor": 1_000, "starts": "2026-09", "settled_in": None},
        {"amount_minor": 400, "starts": "2026-09"},
    ]
    assert schedule_balance("accrual", accruals, "2026-09") == -1_400  # a credit balance, as the GL shows it
    assert schedule_balance("accrual", accruals, "2026-08") == -2_500
    assert schedule_balance("prepaid", [], "2026-09") == 0


def test_a_checklist_and_statements_have_their_limits() -> None:
    """Stage 17c-2: up to 20 questions with distinct ids, each up to 500 characters; statements up to 2,000."""
    question = {"question_id": "statement_attached", "text": "Is the bank statement attached?"}
    assert profile(checklist=[question]).checklist[0].question_id == "statement_attached"
    assert len(profile(checklist=[{"question_id": f"q{i}", "text": "x"} for i in range(20)]).checklist) == 20
    for checklist, message in (
        ([question, question], "unique"),
        ([{"question_id": f"q{i}", "text": "x"} for i in range(21)], "at most 20"),
        ([{"question_id": "Bad id", "text": "x"}], "pattern"),
        ([{"question_id": "q", "text": "x" * 501}], "at most 500"),
        ([{"question_id": "q", "text": ""}], "at least 1"),
    ):
        with pytest.raises(ValidationError, match=message):
            profile(checklist=checklist)
    statements = Statements(prepare="I prepared it.", approve="I approve it.")
    assert statements.named() == {"prepare": "I prepared it.", "approve": "I approve it."}
    found = ReconProfiles(profiles_id="stated", name="S", profiles=(profile(),), statements=statements)
    assert found.statements.review is None
    assert ReconProfiles(profiles_id="unstated", name="S", profiles=(profile(),)).statements.named() == {}
    with pytest.raises(ValidationError):
        Statements(review="x" * 2001)


def test_a_checklist_is_answered_when_every_no_says_why() -> None:
    checklist = [{"question_id": "a"}, {"question_id": "b"}, {"question_id": "c"}]
    assert checklist_gaps(checklist, {}) == ["a", "b", "c"]
    answers: dict[str, dict[str, str]] = {
        "a": {"answer": "yes"},
        "b": {"answer": "no", "comment": "  "},
        "c": {"answer": "na"},
    }
    assert checklist_gaps(checklist, answers) == ["b"]
    answers["b"]["comment"] = "the statement arrives on the 3rd"
    assert checklist_gaps(checklist, answers) == []
    assert checklist_gaps([], {}) == []


def test_a_statement_is_known_by_its_sha256() -> None:
    assert statement_sha256("I prepared it.") == hashlib.sha256(b"I prepared it.").hexdigest()
    assert statement_sha256("Été") == hashlib.sha256("Été".encode()).hexdigest()
    assert statement_sha256("I prepared it.") != statement_sha256("I prepared it")


def test_a_group_reconciles_more_accounts_as_one() -> None:
    """Stage 17d-1: up to 49 more accounts, distinct and not the profile's own; no account twice in an entity."""
    grouped = profile(group=["1130", "1140"])
    assert grouped.accounts() == ("1120", "1130", "1140")
    assert profile().accounts() == ("1120",)
    assert len(profile(group=[f"9{i:03d}" for i in range(49)]).group) == 49
    for group, message in (
        (["1130", "1130"], "distinct"),
        (["1120"], "not the profile's own"),
        (["bad code"], "account codes"),
        ([f"9{i:03d}" for i in range(50)], "at most 49"),
    ):
        with pytest.raises(ValidationError, match=message):
            profile(group=group)
    other = profile(profile_id="other", account="2010", group=["1130"])
    with pytest.raises(ValidationError, match="account 1130 is reconciled twice"):
        ReconProfiles(profiles_id="groups", name="G", profiles=(grouped, other))
    elsewhere = profile(profile_id="other", account="2010", group=["1130"], entities=["EU01"])
    both = ReconProfiles(
        profiles_id="groups", name="G", profiles=(profile(group=["1130"], entities=["US01"]), elsewhere)
    )
    assert len(both.profiles) == 2  # one entity each


def test_a_daily_reconciliation_is_a_bank_one_or_one_a_match_set_supports() -> None:
    """Stage 17d-3: due every month, as a monthly one is; a day for each business day."""
    bank = profile(frequency="daily", template="bank")
    matched = profile(frequency="daily", supporting="match_set", matching={"match_set_id": "ms_1", "side": "a"})
    assert bank.due_in("2026-01")  # every month, not each quarter's last
    assert matched.due_in("2026-02")
    for fields in ({}, {"supporting": "psp_balance"}, {"template": "accrual", "supporting": "schedule"}):
        with pytest.raises(ValidationError, match="a daily reconciliation is a bank reconciliation"):
            profile(frequency="daily", **fields)


def test_a_days_gl_balance_is_the_closing_less_what_is_dated_after_it() -> None:
    """Stage 17d-3: what is dated before the period's first day counts from it; days in any order."""
    on = date.fromisoformat
    dated = {on("2026-09-03"): 3_000, on("2026-09-15"): 6_000, on("2026-09-21"): -2_000}
    days = [on("2026-09-01"), on("2026-09-03"), on("2026-09-14"), on("2026-09-21"), on("2026-09-30")]
    assert day_end_balances(57_500, dated, days) == [50_500, 53_500, 53_500, 57_500, 57_500]
    assert day_end_balances(100, {}, [on("2026-09-01")]) == [100]


def test_a_sides_items_open_at_each_days_end_are_the_opening_and_whats_dated_less_whats_cleared() -> None:
    """Stage 17d-3: an item is open from its date to the day its match cleared."""
    on = date.fromisoformat
    days = [on("2026-09-09"), on("2026-09-10"), on("2026-09-11"), on("2026-09-14"), on("2026-09-22")]
    dated = {on("2026-09-10"): 2_000, on("2026-09-22"): 300}
    cleared = {on("2026-09-14"): 2_000}
    assert open_each_day(1_000, dated, cleared, days) == [1_000, 3_000, 3_000, 1_000, 1_300]


def test_the_matched_rule_says_what_ended_for_a_day() -> None:
    """Stage 17d-3: a day's rule reads as the day's, not the period's."""
    day = {"run_id": "r", "after_period_end": False, "oldest_open_days": None, "stale_after_days": 30}
    ok, evidence = auto_certifies(
        "matched", gl_minor=1, supporting_minor=1, unexplained_minor=0, tolerance_minor=0, activity_minor=0,
        lines=0, previous=None, matching=day | {"ended": "the day"},
    )  # fmt: skip
    assert (ok, evidence["reason"]) == (False, "the match set's latest run settled before the day ended")
    ok, evidence = auto_certifies(
        "matched", gl_minor=1, supporting_minor=1, unexplained_minor=0, tolerance_minor=0, activity_minor=0,
        lines=0, previous=None, matching=day | {"after_period_end": True, "oldest_open_days": 31},
    )  # fmt: skip
    assert (ok, evidence["reason"]) == (False, "an item still open was 31 days old when the period ended")
