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

### The profiles builder (17d-2)

- **Where:** Administration's configuration page for reconciliation profiles, as for the other builders: the form, with the specification beside it as JSON, which can be edited and read back. Saving makes a draft, under maker-checker as before.
- **The set:** its id (fixed once saved), its name, the date it takes effect, and the three statements (17c-2).
- **The profiles** in a table, each with its accounts, its risk, frequency and template, its people, and how many problems it has. They are added (with the contract's defaults and an id not taken), edited in a form, and removed.
- **A profile's form** holds every field the contract has: its id, name, account from the chart and group, entities, risk and frequency, people, template and supporting source (a match set's with its side and sign), tolerance per currency and as a percentage, rule and its limit in days, checklist, and instructions. Choosing a template sets the supporting source it needs, and choosing high risk clears the rule a high-risk profile can't have.
- **Problems are told as they are made,** by the contract's own rules for a profile and for the set. The server still checks the chart, the entities, the match sets and the people's roles on save and activation, and the builder shows its refusals.
- **Its messages travel with it.** A page loaded on demand may keep its own messages (`messagesOf`), so the shell, whose size is budgeted, doesn't carry them. The builder is the first to do so; the shell's catalog keeps the words other pages share.

### Daily reconciliations (17d-3)

- **Which profiles:** `frequency: daily`, for a bank reconciliation or one a match set supports; due every month, as a monthly one is. The contract refuses it for any other.
- **Days from the calendar.** The month's reconciliation is generated with a day for each business day of the entity's calendar in the period, read through the read path's calendar lookup before the transaction. The calendar's code and version stay on the reconciliation. Without a calendar for the entity, or one that doesn't cover the period, generating refuses. A daily profile activated after the calendar was read waits for the next generation.
- **A day's GL balance** is the period's closing balance less what the ledger dates after the day. What is dated comes from the GL's detail through the read path: the subledger lines each GL rollup line sums, and the posted journals' lines, in the functional currency, by account, day and side. The period's lines dated before its first day (prior-period adjustments) count from it.
  - The read path gains `ledger.subledger_lines` with only a line's id, entity, period, account, accounting date, side and functional amount, never its dimensions, descriptions or event; `ledger.journal_lines` gains its accounting date. On Databricks the app already reads the `ledger` schema.
  - **A read is recorded only when it ties:** the period's detail sums to the GL's activity for the reconciliation's accounts. A journaling run caught half-written leaves the days as they were, and the refresh's history says why.
- **A match set's day** holds the side's items open at the day's end, from five grouped reads at the version the month's read pinned: what was open the day before the period, the still-unmatched and the matched items dated in the period by day, and the matched ones by the day they cleared. An item is open from its date until its match cleared, so the sums are exact.
  - To group by the clearing date, which is nullable, the query contract now lets a nullable column group when the spec filters on it: a filter's value is never null, so no group has a null key. Spark, the warehouse's SQL and the reference agree.
- **A day is done** when the matched rule certifies it (the match set's latest run settled after the day, the difference within the allowance, no item still open older than the profile's limit at the day's end), or its preparer explains it, with the statement's balance for a bank day.
  - A day is explained only by the reconciliation's preparer, while the reconciliation is open, on balances read after the day ended.
  - A refresh that finds a done day's balances moved opens it again, and a signed-off month with it.
- **The month waits for its days:** it isn't prepared, and its rule doesn't certify it, while a day is open.
- **Recorded:** `reconciliation_days` (migration 0039), insert-only for the day and its reconciliation, never deleted; the event `explain_day` in the history and the audit chain; and reconciliation_days.csv in the evidence pack.
- **The sample stays as it is.** A daily profile there would need a calendar and day reads in every test that generates the sample. The stack and browser tests add their own to the active set.

## Consequences

- Accounts reconciled together have one reconciliation, one supporting balance and one sign-off.
- A group's accounts are reconciled only through it: each can't have a profile of its own in the same entity.
- Profiles are built and reviewed on screen, without editing JSON, and every field a profile has is reachable from the form.
- A cash or clearing account can be reconciled each business day. With a match set and the matched rule, most days certify themselves, so a preparer explains only the days that differ, while the month is still open.
- A refresh of a daily reconciliation costs more reads: per chunk of 16 accounts, four of the ledger's detail, and per match set five more. The days of a month share them.
- The ledger's detail lines are now readable through the app's typed specs, so the read path's allowlist covers one more table (threat T93).
