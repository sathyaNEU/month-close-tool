"""Journal rules (Stage 16b): the contract, the journal a rule makes of one source, and rule journals' bypass."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from close_contracts.config.journal_rules import JournalRule, MatchDifferences, MatchOpenItems
from close_contracts.journals import from_rule, may_bypass
from close_contracts.samples.journal_rules import SAMPLE_RULES
from close_contracts.samples.journal_workflow import SAMPLE_APPROVAL_MATRIX

RULE: dict[str, Any] = {
    "rule_id": "fee_differences",
    "name": "Fee differences",
    "entity_id": "US01",
    "owner": "1001",
    "template_id": "sample_standard_journal",
    "description": "Payment provider fee",
    "source": {"kind": "match_differences", "match_set_id": "t1_orders_stripe"},
    "amount_line": {"account": "5030"},
    "balancing_line": {"account": "1110"},
}


def test_a_rule_reads_one_of_three_sources_and_books_by_default_in_the_sources_period_for_review() -> None:
    rule = JournalRule.model_validate(RULE)
    assert isinstance(rule.source, MatchDifferences)
    assert (rule.period, rule.posting, rule.match_set_id) == ("source_date", "review", "t1_orders_stripe")
    aged = JournalRule.model_validate(
        RULE | {"source": {"kind": "match_open_items", "match_set_id": "t1_orders_stripe", "side": "b",
                           "older_than_days": 90, "up_to_minor": {"USD": 50_000}}}
    )  # fmt: skip
    assert isinstance(aged.source, MatchOpenItems)
    assert aged.source.up_to_minor == {"USD": 50_000}
    adjustments = JournalRule.model_validate(
        RULE | {"source": {"kind": "reconciliation_adjustments", "profile_id": "cash_operating"},
                "period": "reconciliation_period"}
    )  # fmt: skip
    assert adjustments.match_set_id is None
    assert [r.rule_id for r in SAMPLE_RULES] == ["sample_cash_adjustments", "sample_psp_fee_differences"]


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"period": "reconciliation_period"}, "only a rule reading reconciliation adjustments"),
        ({"balancing_line": {"account": "5030"}}, "must go to another account"),
        ({"source": {"kind": "match_open_items", "match_set_id": "t1_orders_stripe", "side": "b",
                     "older_than_days": 0}}, "greater than or equal to 1"),
        ({"source": {"kind": "match_open_items", "match_set_id": "t1_orders_stripe", "side": "b",
                     "older_than_days": 30, "up_to_minor": {"usd": 5}}}, "isn't a currency code"),
        ({"source": {"kind": "match_open_items", "match_set_id": "t1_orders_stripe", "side": "b",
                     "older_than_days": 30, "up_to_minor": {"USD": 0}}}, "must be at least 1"),
        ({"source": {"kind": "match_open_items", "match_set_id": "t1_orders_stripe", "side": "d",
                     "older_than_days": 30}}, "'a', 'b' or 'c'"),
        ({"source": {"kind": "elsewhere"}}, "does not match any of the expected tags"),
        ({"posting": "auto"}, "'review' or 'direct'"),
        ({"rule_id": "Fee"}, "should match pattern"),
    ],
)  # fmt: skip
def test_a_rule_is_refused_when_it_contradicts_itself(change: dict[str, Any], why: str) -> None:
    with pytest.raises(ValidationError, match=why):
        JournalRule.model_validate(RULE | change)


def test_the_same_account_with_other_dimensions_balances_a_reclass() -> None:
    rule = JournalRule.model_validate(
        RULE | {"amount_line": {"account": "5030", "dimensions": {"cost_center": "CC1"}},
                "balancing_line": {"account": "5030", "dimensions": {"cost_center": "CC2"}}}
    )  # fmt: skip
    assert rule.balancing_line.dimensions == {"cost_center": "CC2"}


def test_a_source_becomes_a_two_line_journal_sided_by_the_sign_of_its_amount() -> None:
    rule = JournalRule.model_validate(RULE | {"header": {"reference": "PSP"}})
    fee = from_rule(rule, accounting_date=date(2026, 10, 31), amount_minor=1_250, currency=None, reference="G-17")
    assert [(ln.account, ln.side, ln.amount_minor) for ln in fee.lines] == [
        ("5030", "DR", 1_250),
        ("1110", "CR", 1_250),
    ]
    assert (fee.description, fee.header, fee.lines[0].description) == (
        "Payment provider fee (G-17)",
        {"reference": "PSP"},
        "G-17",
    )
    assert (fee.entity_id, fee.template_id, fee.accounting_date, fee.currency) == (
        "US01", "sample_standard_journal", date(2026, 10, 31), None,
    )  # fmt: skip
    refund = from_rule(rule, accounting_date=date(2026, 10, 31), amount_minor=-40, currency="EUR", reference="G-18")
    assert [(ln.account, ln.side, ln.amount_minor) for ln in refund.lines] == [("5030", "CR", 40), ("1110", "DR", 40)]
    assert refund.currency == "EUR"
    with pytest.raises(ValueError, match="no amount makes no journal"):
        from_rule(rule, accounting_date=date(2026, 10, 31), amount_minor=0, currency=None, reference="G-19")


def test_a_rules_journal_bypasses_approval_only_where_the_matrix_lets_it_and_within_the_cap() -> None:
    allowing = SAMPLE_APPROVAL_MATRIX  # the sample lets rule journals bypass, up to 500,000 in USD
    assert may_bypass("rule", 500_000, "USD", allowing)
    assert not may_bypass("rule", 500_001, "USD", allowing)
    assert not may_bypass("rule", 1, "JPY", allowing)  # no cap for the currency
    closed = allowing.model_copy(update={"bypass": allowing.bypass.model_copy(update={"rules": False})})
    assert not may_bypass("rule", 1, "USD", closed)
    assert may_bypass("recurring", 1, "USD", closed)  # the other kinds keep their own switches
