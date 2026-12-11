# Stage 17 plan: Account Reconciliations

> **Written 2026-12-10,** after Stage 16. The parity analysis's Account Reconciliations table ([docs/plan/blackline-parity.md](../plan/blackline-parity.md), section 3) is the scope: what it marks partly built or missing. The data is sample data until the real inputs arrive (CLAUDE.md rule 14).

Reconciliations already run the whole cycle:

- generated per entity, period and profile from the active profiles, each a frozen copy of its profile;
- the GL balance read through the read path, and the supporting balance entered, computed by the supporting-balances job, or read from a match set's open items (15e-3);
- reconciling items in three classes, with ages;
- prepared, reviewed and, for high risk, approved; sent back, reopened and reassigned;
- certified automatically by three rules; in the period's close gate and evidence pack.

What's missing is mostly around that core:

- **A tolerance is an amount only.** BlackLine also takes a percentage of the balance.
- **Matching doesn't certify.** A reconciliation supported by a match set is certified by a person even when the matching explains everything.
- **No templates with schedules.** A prepaid expense's amortization, an accrual's life, and a bank reconciliation's outstanding items are typed in as items each month.
- **Nothing tracks a required adjustment** once it is listed, and **nothing asks the preparer to confirm** the steps a reconciliation needs.
- **One account per reconciliation, in money, monthly or quarterly.** No account groups, no daily reconciliations, no quantities.
- **Profiles are JSON** on Administration's configuration pages.

## Four parts

- **17a, thresholds and matching-driven certification:** a percentage tolerance beside the amount, and a rule that certifies a reconciliation supported by a match set when the matching explains it.
- **17b, templates with schedules:** bank, prepaid (amortizing) and accrual reconciliations, whose supporting balances come from their schedules.
- **17c, action plans, checklists and statements:** a plan for each required adjustment, a checklist the preparer answers, and a statement each sign-off affirms.
- **17d, account groups, daily and quantity reconciliations, and the profiles builder:** one reconciliation for several accounts, a reconciliation per business day, reconciliations of units, and profiles built on screen.

**The order:** a, b, c, d. 17a is small and builds on 15e-3; the templates change what a supporting balance is, so they come before the rest; the builder comes last, when the profile has all its new parts.

## 17a decisions

1. **A percentage tolerance.**
   - A profile may give `tolerance_bps`, 0 to 10,000 basis points of the GL balance, beside the amount per currency it has now.
   - The difference allowed is the larger of the two: the amount for the reconciliation's currency, and the percentage of the GL balance's absolute value, rounded down to a minor unit.
   - A reconciliation copies both when it is generated, as it copies the rest of its profile. It shows the amount it allows and which of the two gives it. The figure follows the GL balance as refreshes read it.
   - Preparing, the auto-certification rules, and the close gate use that allowance where they use the amount today.
2. **Certified by the matching** (`matched`, a new rule): a low or medium risk profile supported by a match set may name it. It certifies when all of these hold:
   - the match set's latest run in the entity settled after the period's end, so the run read the period's data;
   - the unexplained difference is within the tolerance;
   - no item counted open at the period's end is older than the profile's `stale_after_days` (default 30). These are BlackLine's "in-transit items agree": the open items are timing, not errors.
   The evidence records the run, the items counted, the oldest open item's age and the allowance. A person who sends it back or reopens it turns the rule off for that reconciliation, as for the other rules.
3. **On screen:** the reconciliation's page shows the tolerance as both amount and percentage, the allowance and which one gives it, and a matching certification's evidence.
4. Contract changes are additive: every published profile still validates and generates as before.

*Detailed 2026-12-10, before building it, as one part with its gate:*

- **The contract** (`close_contracts.config.reconciliation`): `tolerance_bps` (0 to 10,000, default 0), `stale_after_days` (1 to 3,650, default 30, given only with `matched`), the rule `matched` (only with `supporting: match_set`, never for high risk), and `allowance(gl_minor, currency)`. `auto_certifies` takes the allowance and, for `matched`, the matching evidence.
- **The app:**
  - migration 0034 adds `tolerance_bps` and `stale_after_days` to reconciliations, filled from the profile at generation (0 and null for those generated before);
  - every use of the tolerance uses the allowance;
  - a refresh of a reconciliation supported by a match set records the oldest open item's transaction date in its matching read, so the rule needs no second read;
  - the rule runs where the others do.
- **The API and screen:** a reconciliation carries `tolerance_bps`, `allowance_minor` and `allowance_from` (`amount` or `percentage`). Its page shows them, and the evidence of a matching certification.
- **Tests:** the contract (the allowance's rounding and its larger-of rule, the rule's shape checks); the app (preparing within the percentage only; the rule certifying, and refusing for a run before the period's end, a stale item, or an unexplained difference; sent back, the rule is off; old reconciliations keep their amounts); Vitest for the page's words.
- Gate 17a, [ADR-0045](../adr/0045-reconciliation-thresholds-and-matching.md).

> **17a as built (2026-12-10):** [ADR-0045](../adr/0045-reconciliation-thresholds-and-matching.md) records it ([stage-17a-summary.md](stage-17a-summary.md)). The oldest item still open is read in any currency, and only items still unmatched count: those matched since the period's end are in transit. A refresh the rule doesn't certify records why in the reconciliation's history. The read sorts by transaction date and the table's key, as the read path requires.

## 17b decisions (outline)

1. **A profile's template:** `standard` (as now), `bank`, `prepaid` or `accrual`.
2. **Bank:** the statement's closing balance is the supporting balance, entered or read from the bank's statement lines in a data source. The match set's open items become timing items: deposits in transit and outstanding payments. The page lays it out as a bank reconciliation.
3. **Prepaid:** a schedule of prepaid items, each with an amount, a first month and a term in months, amortized straight-line with the rounding in the last month. The supporting balance is the unamortized remainder at the period's end. The schedule carries forward, and the period's amortization can be drafted as a journal.
4. **Accrual:** a schedule of accruals, each with an amount, the month it was accrued, and the month it is expected to settle. The supporting balance is what is open at the period's end. An accrual past its expected month is flagged.

*Detailed 2026-12-10, before building it, as one part with its gate:*

- **The contract:**
  - a profile's `template`: `standard` (as now), `bank`, `prepaid` or `accrual`;
  - a new supporting source, `schedule`, which a prepaid or accrual profile has, and only those;
  - a bank profile's supporting balance is entered: the statement's closing balance, with the statement in its note.
- **The arithmetic** (`close_contracts.config.reconciliation`):
  - a prepaid line of an amount, a first month and a term in months is amortized straight-line. Each month takes the amount divided by the term, rounded down, and the last month takes what is left, so the total is exact;
  - the unamortized remainder at a period's end, and the period's amortization;
  - an accrual of an amount, the month it was accrued, the month it was expected to settle, and the month it settled (none while open). It is open at a period's end when it was accrued by then and hadn't settled. One past its expected month is overdue;
  - the supporting balance is the remainders of a prepaid schedule (a debit balance), or the negated total of the open accruals (a credit balance, as the GL shows a liability).
- **The app:**
  - migration 0035 adds `reconciliation_schedule_lines` (insert-only for the app's role, except marking a line removed or settled), a reconciliation's `template`, and the new event actions;
  - generating a reconciliation carries the previous certified one's live lines: prepaid lines not yet fully amortized, and accruals still open;
  - its preparer adds a line, removes one, and settles an accrual, while the reconciliation is open. Each is audited, and the supporting balance is computed again from the schedule;
  - a refresh computes it too, and it can't be typed in.
- **Routes:**
  - `POST .../{profile_id}/schedule` adds a line;
  - `POST .../{profile_id}/schedule/{line_id}:remove` removes one;
  - `POST .../{profile_id}/schedule/{line_id}:settle` settles an accrual in a month up to the period.

  All three need `close.prepare` and the preparer's assignment, and all are idempotent. A reconciliation's detail lists its schedule: each line's remainder or whether it is open, the period's amortization, and the overdue accruals.
- **On screen:**
  - a schedule panel for prepaid and accrual reconciliations, with its lines and a form to add one;
  - for a bank reconciliation, the classic layout: the statement's balance, the deposits in transit and outstanding payments (its timing items), the adjusted bank balance, the book balance and the bank items not yet booked (its adjustments).
- **The evidence pack** carries the schedule lines (`reconciliation_schedule_lines.csv`).
- **Tests:**
  - the contract: the amortization's rounding, every month, and a term of one; an accrual's states;
  - the app: lines added, removed and settled, the supporting balance computed, lines carried forward, refusals (not the preparer, not open, a settle month after the period, a prepaid line settled), and the evidence pack;
  - Vitest: the schedule's words and the bank layout's arithmetic;
  - a browser test with axe: a line added and what it gives shown. (As built: the sample chart has no prepaid account, so the test works the sample's carrier accrual, an accrual flagged and settled; the prepaid schedule is tested in the app and on screen in Vitest.)
- Gate 17b, ADR-0045's 17b section.

## 17c decisions (outline)

1. **Action plans:** a required adjustment gets an owner, a due date and what will be done. The plan is done with a note. An overdue plan is flagged on the reconciliation, and an entity's open plans are listed.
2. **Checklists:** a profile names up to 20 questions. The preparer answers each (yes, no, or not applicable; a comment for no) before preparing. The answers are frozen with the preparation, and the reviewer sees them.
3. **Statements:** a certification statement each sign-off affirms, recorded with its version.

*Detailed 2026-12-10, before building it, as two parts with a gate each:*

**17c-1, action plans.**

- **A plan** belongs to a required adjustment listed on a reconciliation and not yet linked to its journal. It names:
  - an owner, someone who holds `close.prepare` in the entity (as built: every role that books journals holds it, and so do controllers);
  - a due date, on or after the day the item arose;
  - what will be done, 1 to 2,000 characters.

  An item has at most one open plan.
- **Migration 0036** adds `reconciliation_action_plans`, insert-only for the app's role except closing a plan (a column-level grant on its status and who closed it, when and why). It also adds the history's new actions and a notification kind, `action_plan`.
- **Moves:**
  - the reconciliation's preparer sets a plan while the reconciliation is open. Setting another on the same item withdraws the open one;
  - its owner or the preparer marks it done with a note, at any status of the reconciliation, while the period takes entries. A booked adjustment is often booked after its reconciliation is certified;
  - each move is audited and in the reconciliation's history. The owner is notified when a plan is set (in the app; by email once an email service is chosen).
- **Overdue:** a plan still open after its due date is flagged on the reconciliation and counted in the period's list.
- **Carried forward:** an adjustment carried to the next period carries its open plan, naming the plan it came from. The earlier plan is marked carried.
- **Lists:** a reconciliation's detail shows each adjustment's plan. `GET /reconciliations/action-plans?entity_id=` lists an entity's plans by due date (open, overdue, done, or all; the caller's own), paged, for those who read the entity.
- **The evidence pack** carries `reconciliation_action_plans.csv`.
- **On screen:** an adjustment's plan on the reconciliation, with a form to set one and to mark it done; and an Action plans page under Reconciliations.
- **Tests:** the app (set, withdrawn, done, refused, carried, overdue, listed, notified, evidence pack); Vitest; a browser test with axe; gate 17c1.

**17c-2, checklists and statements.**

- **A checklist:** a profile names up to 20 questions, each an id and its text (1 to 500 characters). A reconciliation copies them when it is generated.
  - Its preparer answers each, while it is open: yes, no, or not applicable, with a comment (required for no). Every change is in the history.
  - Preparing is refused until every question is answered and every no has a comment. The preparation's history records the answers as they were.
  - Sending back and reopening keep the answers, for the preparer to change.
  - The reviewer and the approver see them.
- **Statements:** a profile set may name what the preparer, the reviewer and the approver each affirm, 1 to 2,000 characters each. A reconciliation copies them when it is generated.
  - Each sign-off that has a statement sends `affirmed`, the SHA-256 of the statement the person was shown. Without it, or with another statement's, it is refused.
  - The history records the statement's hash and the profile set's version.
  - Without statements, the sign-offs are as before.
- **Migration 0037:** the reconciliation's checklist, answers and statements, and the history's new action.
- **On screen:** a checklist panel with the answers, and each sign-off's statement in a dialog the person affirms.
- **Tests:** the contract (limits); the app (answered, refused unanswered, frozen at preparation, affirmed, refused unaffirmed); Vitest; a browser test with axe; gate 17c2.

## 17d decisions (outline)

1. **Account groups:** a profile reconciles up to 50 accounts as one, its GL balance their sum. No account is in two profiles for an entity.
2. **Daily reconciliations,** for bank and match-set profiles: one per business day of the entity's calendar, each with that day's balances. The period's close needs them all certified, which the matching rule makes practical.
3. **Quantity reconciliations:** a profile measures units (pairs in stock, say) instead of money. Both sides are entered or read from a registered table, and its tolerance is in units.
4. **The profiles builder,** in the new design: the profile set's profiles in a grid, each edited in a form beside the JSON, under maker-checker as now.

*Ordered 2026-12-10, before building it, as four parts with a gate each. Each later part is detailed before it is built:*

- **17d-1, account groups** (detailed here).
- **17d-2, the profiles builder:** the profile set's profiles in a grid, each edited in a form beside the JSON, every field 17a to 17d-1 added included, under maker-checker as now.
- **17d-3, daily reconciliations** (detailed below): for bank and match-set profiles, one reconciliation day per business day of the entity's calendar, each with that day's balances, certified by the matched rule or explained by the preparer. The month's reconciliation waits for its days. This needs a day-end GL balance from the read path.
- **17d-4, quantity reconciliations:** a profile that measures units, its book side read from a registered table and its supporting side entered, its tolerance in units.

**17d-1, account groups.**

- **The contract:** a profile's `group`, up to 49 more accounts reconciled with its account as one, distinct and not the profile's own account. No account is reconciled twice in an entity, the group's included.
- **Migration 0038:** a reconciliation's `group`, copied when it is generated (those generated before have none).
- **The GL balance** is the sum of the account's and the group's balances, closing, activity and lines, each read as now.
- **Checks:** every account of a group is in the chart, as the account is.
- **On screen:** a grouped reconciliation names its accounts on its page, and the period's list shows the count.
- **Tests:** the contract (limits, an account in two profiles' groups refused); the app (a group's GL balance summed, prepared within the allowance; an account the chart lacks refused); Vitest; gate 17d1.

**17d-2, the profiles builder** (detailed 2026-12-10, before building it).

- **Where:** Administration's configuration page for reconciliation profiles, as the other builders are: the form, with the specification beside it as JSON that can be edited and read back. Saving makes a draft, under maker-checker as now.
- **The set:** its id (fixed once saved), its name, the date it takes effect, and the three statements.
- **The profiles,** in a table with each one's account and group, risk, frequency, template and people. Rows can be added, edited and removed, and a new profile starts from sensible defaults.
- **A profile's form:**
  - its id, name, account (from the chart) and group, and the entities it applies to;
  - its risk and frequency, and its preparer, reviewer and approver (high risk only);
  - its supporting balance's source and template, with the match set and side for a match set's;
  - its tolerance: an amount per currency, and a percentage of the GL balance;
  - its rule for certifying automatically, with the matched rule's limit in days;
  - its checklist's questions, and its instructions.
- **Problems are shown as they are made,** by the contract's rules (people, risk and approver, the supporting source and template, the rules, the group, the checklist) and the set's (ids, and an account twice in an entity). The server checks the chart, the entities, the match sets and the people's roles on save, as it does now.
- **Tests:** Vitest for the specification's reading, defaults and problems, and the builder on screen (a sample set laid out and written back unchanged; a profile added and edited); a browser test with axe (a profile set built on screen and saved as a draft); gate 17d2.

**17d-3, daily reconciliations** (detailed 2026-12-10, before building it).

- **Which profiles:** a profile's frequency may be `daily`, for a bank reconciliation (the statement's balance each day) or one a match set supports (its items open at each day's end). A daily profile is due every month, as a monthly one is.
- **Its days:** the month's reconciliation is generated as now, with a *reconciliation day* for each business day of the entity's calendar in the period.
  - The calendar is read through the read path's calendar lookup before the transaction, as close checklists read it. Its code and version are kept on the reconciliation.
  - With no calendar, or one that doesn't cover the period, generating refuses and names it.
- **A day's GL balance** is the period's closing balance less what the ledger dates after that day.
  - What is dated comes from the GL's detail, through the read path:
    - the subledger lines the journaling job writes (each GL rollup line is the sum of its lines, and every line has its accounting date);
    - the posted journals' lines.
  - Both are read in the functional currency by account, day and side: those of the period dated on or after its first day by day, and those dated before it (prior-period adjustments, which count from the first day) by account alone.
  - The read path gains one table, `ledger.subledger_lines`, with only its line id, entity, period, account, accounting date, side and functional amount: never its dimensions, descriptions or events. `ledger.journal_lines` gains its accounting date.
  - **A read is recorded only when it ties:** the period's detail sums to the GL's activity (the rollups and journals) for each account. Otherwise the days keep their last read, and the refresh says why.
- **A day's supporting balance:**
  - **bank:** the statement's closing balance for the day, entered by the preparer when they explain the day;
  - **match set:** the side's items open at the day's end. Five grouped reads, at the version the month's read pinned, give every day at once:
    - the items open the day before the period starts;
    - the still-unmatched items dated in the period, by day;
    - the matched items dated in the period, by day;
    - the matched items by the day they cleared.
- **A day is done** when the matched rule certifies it, or the preparer explains it.
  - **The rule certifies a day** when the match set's latest run settled after the day, the difference is within the allowance, and no item still open is older than the profile's limit at the day's end.
  - **The preparer explains a day** with a note, plus the statement's balance for a bank day. Only a day that ended before the last read can be explained, and only while the month's reconciliation is open.
  - A refresh that finds a done day's balances moved opens it again, and the month with it if it was prepared.
- **The month waits for its days:** it isn't prepared, and its rule doesn't certify it, while a day is open.
- **Migration 0039:**
  - `reconciliation_days`: one row per business day, with its balances and read, its status (open, certified or explained), the explanation, and the rule's evidence;
  - the reconciliation's calendar code and version;
  - the `daily` frequency;
  - the event `explain_day`.
- **The API:** a reconciliation carries its `days` (each day's balances, difference, status, and explanation or evidence) and their counts. The period's list carries `days_total` and `days_open`. POST `.../days/{day}:explain` is new.
- **On screen:**
  - the reconciliation page has a days panel: each business day's GL and supporting balances, the difference and the status, and a form to explain an open day;
  - the list shows the days done;
  - the profiles builder offers the daily frequency.
- **The evidence pack** gains reconciliation_days.csv.
- **Tests:**
  - **The contract:** daily only for bank or match-set profiles; the day-end and open-each-day sums.
  - **The app:**
    - days generated from the calendar, and generating refused without one;
    - the day-end GL from the detail, with prior-period lines counted from the first day, and a read that doesn't tie not recorded;
    - a match set's days certified by the rule, and refused for a late run or a stale item;
    - a bank day explained with its statement's balance;
    - the month refused while a day is open, and a moved day opened again.
  - **The read path:** the new table's columns, and a Spark test of the day read.
  - **Vitest** for the days panel.
  - **A stack test:** a daily reconciliation's days read on Spark from the stack's ledger and a match set.
  - **A browser test with axe:** a daily bank reconciliation's day explained on screen.
  - **Gate 17d3.**
- **The sample stays as it is:** a daily profile there would need a calendar and day reads in every test that generates the sample. The stack and browser tests add their own daily profile to the active set, as the 15e-3 stack test does.

> **17d-3 as built (2026-12-11):** [ADR-0047](../adr/0047-reconciliation-groups-daily-quantities-builder.md) records it ([stage-17d3-summary.md](stage-17d3-summary.md)). Grouping the matched items by the day they cleared needed one change to the query contract: a nullable column may group when the spec filters on it, since a filter's value is never null. A daily profile activated after the calendar was read waits for the next generation, rather than failing it. The idempotency replay's sample set gains a daily bank profile of its own.

## Gates (outline)

Each part has its own gate, `make gate-17a` and so on, with every earlier gate's steps as regression:

- **17a:** the allowance and its rounding; preparing within a percentage; the matching rule certifying and refusing; old reconciliations unchanged.
- **17b:** each template's schedule and supporting balance; carried forward; the bank layout; a browser test with axe.
- **17c:** plans, checklists and statements through the workflow, audited and in the evidence pack.
- **17d:** groups, daily and quantity reconciliations; the builder round-trips the sample profiles; a browser test with axe.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
