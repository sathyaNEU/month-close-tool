"""SAMPLE reconciliation profiles, for testing only: not your company's reconciliations, risk ratings or tolerances.

The users are the local development users: alice 1001 prepares US01's reconciliations, dave 1004 (US01's controller)
reviews them, and erin 1005 approves the high-risk ones after him. The accounts are the sample chart's.

- **High risk, monthly:** operating cash and PSP clearing, each approved after review.
- **Medium risk, monthly:** stored value and seller payables, with a tolerance of 1.00 for an unexplained difference.
- **Computed supporting balances** (Stage 8c-2): PSP clearing, stored value and seller payables read theirs from the
  supporting-balances job; operating cash's is entered from the bank statement.
- **Low risk:** suspense, certified automatically at a zero balance; and the chargeback reserve, quarterly, certified
  automatically when it is within 100.00 of the last certified balance.
- **Templates** (Stage 17b): operating cash is a bank reconciliation, its supporting balance the statement's; the
  carrier accrual (labels shipped, not yet invoiced) is an accrual reconciliation, its supporting balance the accruals
  its schedule holds open. The sample chart has no prepaid account, so no sample profile is prepaid.
- **A checklist and statements** (Stage 17c-2): operating cash asks its preparer two questions before preparing, and
  each sign-off affirms the set's statement for it.
"""

from __future__ import annotations

from typing import Final

from close_contracts.config.reconciliation import ChecklistQuestion, ReconProfile, ReconProfiles, Statements

ALICE, DAVE, ERIN = "1001", "1004", "1005"
US01 = ("US01",)

SAMPLE_RECON_PROFILES: Final = ReconProfiles(
    profiles_id="sample_reconciliations",
    name="Account reconciliations (sample)",
    profiles=(
        ReconProfile(
            profile_id="cash_operating",
            name="Operating cash to the bank statement",
            account="1010",
            entities=US01,
            risk="high",
            preparer=ALICE,
            reviewer=DAVE,
            approver=ERIN,
            template="bank",
            instructions="Tie the GL to the bank statement's closing balance; list outstanding items.",
            checklist=(
                ChecklistQuestion(
                    question_id="statement_attached",
                    text="Is the bank statement for the period's last day attached to the supporting balance's note?",
                ),
                ChecklistQuestion(
                    question_id="old_items_investigated",
                    text="Has every outstanding item older than 30 days been investigated?",
                ),
            ),
        ),
        ReconProfile(
            profile_id="psp_clearing",
            name="PSP clearing to the providers' open balances",
            account="1110",
            entities=US01,
            risk="high",
            preparer=ALICE,
            reviewer=DAVE,
            approver=ERIN,
            supporting="psp_balance",
            instructions="Captures not yet settled by the providers; settled but unmatched items are timing items.",
        ),
        ReconProfile(
            profile_id="stored_value",
            name="Stored value liability roll-forward",
            account="2210",
            entities=US01,
            preparer=ALICE,
            reviewer=DAVE,
            supporting="stored_value",
            tolerance_minor={"USD": 100},
            instructions="Issued, less redeemed, expired and breakage, equals the liability (template 8).",
        ),
        ReconProfile(
            profile_id="seller_payables",
            name="Seller payables to the payout subledger",
            account="2010",
            entities=US01,
            preparer=ALICE,
            reviewer=DAVE,
            supporting="seller_payables",
            tolerance_minor={"USD": 100},
            instructions="The payables the subledger holds open at the period's end (template 12).",
        ),
        ReconProfile(
            profile_id="carrier_accrual",
            name="Carrier accrual to the labels not yet invoiced",
            account="2410",
            entities=US01,
            preparer=ALICE,
            reviewer=DAVE,
            template="accrual",
            supporting="schedule",
            tolerance_minor={"USD": 100},
            instructions="List each month's labels shipped and not yet invoiced; settle an accrual when its invoice "
            "arrives.",
        ),
        ReconProfile(
            profile_id="suspense",
            name="Suspense cleared",
            account="9999",
            entities=US01,
            risk="low",
            preparer=ALICE,
            reviewer=DAVE,
            auto_certify="zero_balance",
        ),
        ReconProfile(
            profile_id="chargeback_reserve",
            name="Chargeback reserve",
            account="2310",
            entities=US01,
            risk="low",
            frequency="quarterly",
            preparer=ALICE,
            reviewer=DAVE,
            tolerance_minor={"USD": 10_000},
            auto_certify="within_tolerance_of_last",
        ),
    ),
    statements=Statements(
        prepare="I prepared this reconciliation from complete and accurate supporting documents, and every "
        "reconciling item on it is explained.",
        review="I reviewed this reconciliation and its supporting documents, and I agree with its conclusions.",
        approve="I approve this reconciliation as a fair statement of the account's balance at the period's end.",
    ),
)
