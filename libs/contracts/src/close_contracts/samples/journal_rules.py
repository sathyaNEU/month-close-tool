"""SAMPLE journal rules (Stage 16b), for testing only: not your company's accounting.

The accounts come from the sample chart, the template and matrix from the sample journal workflow, the
reconciliation profile from the sample profiles, and the match set from the matching templates.

- **Cash reconciliation adjustments** in US01: each adjustment listed on the operating cash account's reconciliation
  that no journal books yet, to suspense until someone classifies it, reviewed and booked in the reconciliation's
  period.
- **Payment provider fee differences** in US01: each matched order and Stripe transaction whose amounts differ, the
  difference (the order's amount less Stripe's) to payment processing fees against PSP clearing, dated the day the
  match cleared and approved directly up to the matrix's cap.
"""

from __future__ import annotations

from typing import Final

from close_contracts.config.journal_rules import JournalRule, MatchDifferences, ReconciliationAdjustments, RuleLine

SAMPLE_RULES: Final = (
    JournalRule(
        rule_id="sample_cash_adjustments",
        name="Cash reconciliation adjustments",
        entity_id="US01",
        owner="1001",  # alice in the dev stack (a user id, as the proxy sends it)
        template_id="sample_standard_journal",
        description="Cash reconciliation adjustment",
        header={"reference": "RECON-ADJ"},
        source=ReconciliationAdjustments(profile_id="cash_operating"),
        amount_line=RuleLine(account="1010"),
        balancing_line=RuleLine(account="9999"),
        period="reconciliation_period",
        posting="review",
    ),
    JournalRule(
        rule_id="sample_psp_fee_differences",
        name="Payment provider fee differences",
        entity_id="US01",
        owner="1001",
        template_id="sample_standard_journal",
        description="Payment provider fee on a matched order",
        header={"reference": "PSP-FEES"},
        source=MatchDifferences(match_set_id="t1_orders_stripe"),
        amount_line=RuleLine(account="5030"),
        balancing_line=RuleLine(account="1110", dimensions={"psp": "stripe"}),  # the chart asks PSP clearing for one
        period="source_date",
        posting="direct",
    ),
)
