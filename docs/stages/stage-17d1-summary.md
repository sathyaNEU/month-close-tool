# Stage 17d-1 summary: account groups

## What this part delivers

The first of Stage 17's fourth part ([stage-17-plan.md](stage-17-plan.md), "17d decisions", ordered and 17d-1 detailed on 2026-12-10). [ADR-0047](../adr/0047-reconciliation-groups-daily-quantities-builder.md) records it.

- **Several accounts, one reconciliation.** A profile can reconcile up to 49 more accounts with its own as one. For example, a payment provider's clearing, receivable and reserve accounts reconciled against the provider's single report.
  - The reconciliation's GL balance is the sum of the accounts' balances.
  - The difference, the tolerance, the automatic rules and the sign-offs work on that sum as on any other.
- **No account twice.** An account can't be in two profiles for the same entity, whether as a profile's own account or in a group.
- **Checked against the chart** when the profile set is saved and activated, as the main account is.
- **On screen:** a grouped reconciliation names all its accounts, and the period's list shows how many more it holds.
- Migration 0038 and gate 17d1.

## How it was checked

- **The contracts:** a group's limits, and an account in two profiles for one entity refused.
- **The app** (`test_reconciliation_groups.py`, 2 tests): a group's GL balance summed across its accounts and prepared within its tolerance, and a group's account that the chart lacks refused.
- **Everything else:** the full app suite. Migration 0038 goes down and up.
- **The UI:** a reconciliation's accounts in order (Vitest, 175 in all).

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
