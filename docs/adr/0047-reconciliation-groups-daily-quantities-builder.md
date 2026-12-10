# ADR-0047: account groups, daily and quantity reconciliations, and the profiles builder

Status: proposed with Stage 17d. Date: 2026-12-10. Implements 17d of [stage-17-plan.md](../stages/stage-17-plan.md) ("17d decisions", ordered and detailed part by part on 2026-12-10).

## Context

A reconciliation profile named one account. Accounts that are reconciled together, such as a payment provider's clearing, receivable and reserve accounts, needed a profile each and a supporting balance split three ways. BlackLine reconciles a group of accounts as one. The rest of 17d (daily and quantity reconciliations, and the profiles builder) is recorded here as each part is built.

## Decision

### Account groups (17d-1)

- **A profile's group:** up to 49 more accounts it reconciles with its own as one, distinct and not its own account. No account is reconciled twice in an entity, a group's accounts included: the profile set refuses it, as it refuses an account in two profiles.
- **Copied when generated:** a reconciliation copies its profile's group (migration 0038, `group_accounts`; those generated before have none), so a later version never changes a close in progress.
- **The GL balance** of a grouped reconciliation is the sum of its account's and its group's: the closing balance, the period's activity and the lines, each read through the read path as before. Everything that uses the GL balance (the difference, the allowance, the rules) uses the sum.
- **Checks:** every account of a group is in the chart when the profile set is saved and activated, as the account is.
- **Its account** is still the profile's own. A journal rule that books a reconciliation's adjustments books to it.
- **On screen:** a grouped reconciliation's page names its accounts, and the period's list shows how many more it holds.

## Consequences

- Accounts reconciled together have one reconciliation, one supporting balance and one sign-off.
- A group's accounts are reconciled only through it: each can't have a profile of its own in the same entity.
