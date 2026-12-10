"""Account reconciliations' contract (Stage 8c): profiles refuse what can't be certified, and the arithmetic of a
reconciliation is exact."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from close_contracts.config.reconciliation import (
    ReconProfile,
    ReconProfiles,
    age_bucket,
    age_days,
    allowance,
    auto_certifies,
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
