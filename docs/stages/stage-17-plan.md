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

## 17c decisions (outline)

1. **Action plans:** a required adjustment gets an owner, a due date and what will be done. The plan is done with a note. An overdue plan is flagged on the reconciliation, and an entity's open plans are listed.
2. **Checklists:** a profile names up to 20 questions. The preparer answers each (yes, no, or not applicable; a comment for no) before preparing. The answers are frozen with the preparation, and the reviewer sees them.
3. **Statements:** a certification statement each sign-off affirms, recorded with its version.

## 17d decisions (outline)

1. **Account groups:** a profile reconciles up to 50 accounts as one, its GL balance their sum. No account is in two profiles for an entity.
2. **Daily reconciliations,** for bank and match-set profiles: one per business day of the entity's calendar, each with that day's balances. The period's close needs them all certified, which the matching rule makes practical.
3. **Quantity reconciliations:** a profile measures units (pairs in stock, say) instead of money. Both sides are entered or read from a registered table, and its tolerance is in units.
4. **The profiles builder,** in the new design: the profile set's profiles in a grid, each edited in a form beside the JSON, under maker-checker as now.

## Gates (outline)

Each part has its own gate, `make gate-17a` and so on, with every earlier gate's steps as regression:

- **17a:** the allowance and its rounding; preparing within a percentage; the matching rule certifying and refusing; old reconciliations unchanged.
- **17b:** each template's schedule and supporting balance; carried forward; the bank layout; a browser test with axe.
- **17c:** plans, checklists and statements through the workflow, audited and in the evidence pack.
- **17d:** groups, daily and quantity reconciliations; the builder round-trips the sample profiles; a browser test with axe.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
