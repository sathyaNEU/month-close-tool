# ADR-0045: a reconciliation's percentage tolerance, certification by its matching, and templates with schedules

Status: proposed with Stage 17a and 17b. Date: 2026-12-10. Implements 17a and 17b of [stage-17-plan.md](../stages/stage-17-plan.md) ("17a decisions" and "17b decisions", as detailed on 2026-12-10).

## Context

A reconciliation's tolerance for an unexplained difference was an amount per currency (ADR-0023). BlackLine also takes a percentage of the balance, so a large account isn't held to a small account's amount. And a reconciliation supported by a match set (Stage 15e-3) still waited for a person, even when the matching had read the period's data and every item still open was in transit. BlackLine certifies those from the matching itself.

Every reconciliation was laid out alike, and its supporting balance was a single amount: entered, computed by the supporting-balances job, or read from a match set. A prepaid expense's amortization and an accrual's life were typed in as reconciling items each month, and a bank reconciliation didn't read as one. BlackLine's templates give each kind of account its own layout, and a schedule that rolls forward (17b).

## Decision

### The percentage tolerance and the matched rule (17a)

- **The allowance.** A profile may give `tolerance_bps`, 0 to 10,000 basis points of the GL balance, beside its amount per currency. The difference allowed is the larger of the two: the amount, and the percentage of the GL balance's absolute value rounded down to a minor unit (`allowance`).
  - Before a GL balance is read, the allowance is the amount. A tie is the amount's.
  - A reconciliation copies the percentage when it is generated, as it copies the rest of its profile (migration 0034; those generated before keep 0, so their allowance is their amount, as it was).
  - The allowance follows the GL balance as each refresh reads it.
  - Preparing, the auto-certification rules and the close gate's `within_tolerance` use it where they used the amount.
  - A refusal to prepare names the allowance and, when the percentage gives it, the percentage.
- **The matched rule** (`auto_certify: matched`) is for a low or medium risk profile supported by a match set, and only such a profile. After a refresh, it certifies an open reconciliation when all of these hold:
  - the match set's latest run in the entity settled after the period's end, so the run read the period's data;
  - the unexplained difference is within the allowance;
  - no item still unmatched from the period's end, in any currency, is older than the profile's `stale_after_days` (1 to 3,650, default 30) at the period's end. Items matched by a match that cleared after the period's end are in transit and explained. BlackLine calls this "in-transit items agree".
- **The oldest item still open** is read with the rest of the match set's side, at the same version of `match.items`. It is one more read-path query, sorted by transaction date and the table's key, and only for reconciliations supported by a match set. It is recorded in the reconciliation's matching read as `oldest_open_on`.
- **The evidence** records the run, when it settled, the items open, the oldest item's age, the limit and the allowance. A refresh the rule doesn't certify records why in the reconciliation's history. As for the other rules, a person who sends it back or reopens it turns the rule off for that reconciliation.
- **On screen:** the tolerance reads "USD 1.00, or 1% of the GL balance if more: USD 100.00 now". The difference is judged against the allowance. A matching certification says what the matching showed.

### Templates and their schedules (17b)

- **A profile's template:** `standard` (as before), `bank`, `prepaid` or `accrual`. A reconciliation copies it when it is generated (migration 0035; those generated before are `standard`).
  - A prepaid or accrual reconciliation's supporting balance is its schedule's, and only theirs: the profile names `supporting: schedule`, and the table's constraint holds the two together.
  - A bank reconciliation's supporting balance is the statement's closing balance, entered with the statement as its note.
- **A schedule** is the reconciliation's own rows in `reconciliation_schedule_lines`, insert-only for the app's role: only marking a line removed, or an accrual settled, changes a row, and only those columns (a column-level grant). An amount, a month or a term never changes, and a line is never deleted. At most 1,000 live lines.
  - **A prepaid line:** an amount, the first month it amortizes and a term of 1 to 360 months. It amortizes straight-line: each month the amount divided by the term, rounded down to a minor unit, and the last month what is left, so the total is exact. A line fully amortized before the period is refused; one starting after it is still all prepaid.
  - **An accrual:** an amount, the month it was accrued (by the period), and the month it is expected to settle. It is open at a period's end until the month it settles, which its preparer records, from the month it was accrued up to the period, with how it settled. One still open after its expected month is overdue.
  - **The supporting balance** is the live prepaid lines' remainders at the period's end, a debit balance; or the open accruals negated, a credit balance, as the GL shows a liability and as the supporting-balances job shows the seller payables. It is computed when the reconciliation is generated, again at each line added, removed or settled, and at each refresh. It can't be typed in.
- **Carried forward:** generating a reconciliation carries the previous certified one's live lines of its template's kind: prepaid lines not fully amortized by that one's period's end, and accruals still open then. Each keeps its months and names the line it came from, as carried items do.
- **Moves:** its preparer adds, removes and settles lines while the reconciliation is open, with `close.prepare`, idempotently. Each move is in the reconciliation's history (`add_line`, `remove_line`, `settle_line`) and the audit trail, with the supporting balance it left.
- **The detail** lists every line, removed ones too, with what each gives at the period's end: a prepaid line's remainder, the period's amortization and its last month; whether an accrual is open, and overdue. The schedule's totals are its balance, the period's amortization, and the accruals open and overdue.
- **The evidence pack** carries `reconciliation_schedule_lines.csv`: the period's lines, removed ones too, with who added, settled or removed each.
- **On screen:**
  - a prepaid or accrual reconciliation has a schedule panel, with each line in words ("Over 12 months, July 2026 to June 2027"), and forms to add a line and to settle an accrual;
  - a bank reconciliation is laid out as one: the statement's balance, plus deposits in transit and less outstanding payments (its timing items, by sign) to the adjusted bank balance; the books less the bank items not yet booked (its adjustments) to the adjusted book balance; and the difference between them, which is the reconciliation's unexplained difference.
- **The sample:** operating cash is a bank reconciliation, and the carrier accrual (account 2410, labels shipped and not yet invoiced) an accrual one. The sample chart has no prepaid account, so no sample profile is prepaid; the tests use an asset account in its place.
- **Not in 17b:** drafting the period's amortization as a journal, and reading a bank statement's lines from a data source. A schedule's lines are typed in.

## Consequences

- A large account can be held to a percentage, without a small amount that would never be met or a large one that would let a small account's errors through.
- A reconciliation the matching explains is certified the moment a refresh after the period's end reads it, and the close waits only for the ones that need a person.
- The matched rule trusts the match set's own rules: a match set whose rules match too loosely would certify too readily. Matching's own maker-checker on the match set (Stage 15) is the control on that.
- Every refresh of a reconciliation supported by a match set makes one more small read-path query.
- A prepaid or accrual account's support is its schedule, kept by the system month to month: the preparer adds what is new and settles what has been invoiced, instead of typing every open amount again.
- The schedule's balance is only as right as its lines. The reviewer sees each line, its remainder or its state, and the history of every change to it.
- A bank reconciliation reads as one to an auditor, without changing how its difference is worked out.
