# Stage 17a summary: a percentage tolerance, and certification by the matching

## What this part delivers

The first of Stage 17's four parts ([stage-17-plan.md](stage-17-plan.md), "17a decisions" as detailed on 2026-12-10). [ADR-0045](../adr/0045-reconciliation-thresholds-and-matching.md) records it.

- **A tolerance can be a percentage.** A reconciliation profile may allow a percentage of the account's balance beside its amount. The larger of the two is what a reconciliation may leave unexplained. For example, 1% of a 1,000,000.00 balance allows 10,000.00 even where the amount is only 1.00.
  - The reconciliation's page says both, and the allowance now.
  - Preparing is refused past the allowance, and the reason names the percentage.
  - Reconciliations generated before keep their amounts as they were.
- **The matching can certify.** A low or medium risk reconciliation supported by a match set may be certified by a new rule, `matched`, when all of these hold:
  - the match set's latest run settled after the period ended;
  - the difference is within the allowance;
  - no item still unmatched from the period's end is older than the profile's limit (30 days unless the profile says otherwise).

  It's BlackLine's "in-transit items agree". A refresh that doesn't certify says why in the reconciliation's history, and someone who reopens or sends back the reconciliation turns the rule off for it, as for the other rules.
- Migration 0034, gate 17a, and the Stage 17 plan in four parts.

## How it was checked

- **The contracts** (3 tests):
  - the allowance's rounding and ties, and a balance not yet read;
  - where the matched rule may be used and where its limit may be given;
  - the rule certifying, and refusing with no read, an early run, a stale item, or an unexplained difference.
- **The app** (`test_reconciliation_allowance.py`, 4 tests):
  - a 1% tolerance allows 10,000.00 on a 1,000,000.00 balance: it refuses 12,000.00 unexplained and accepts 6,000.00;
  - the matching certifies a PSP clearing reconciliation. Its oldest open item was 25 days old, under the 30-day limit;
  - a run that settled before the period ended, or a 20-day limit, keeps it open with the reason recorded;
  - a reopened reconciliation's rule is off.
- **Everything else:** every earlier reconciliation test, with the allowance in place of the amount, and the full app suite. Migration 0034 goes down and up.
- **The UI:** the tolerance and the matching's evidence in words (`allowance.test.ts`).

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
