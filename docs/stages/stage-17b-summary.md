# Stage 17b summary: bank, prepaid and accrual reconciliations, and their schedules

## What this part delivers

The second of Stage 17's four parts ([stage-17-plan.md](stage-17-plan.md), "17b decisions" as detailed on 2026-12-10). [ADR-0045](../adr/0045-reconciliation-thresholds-and-matching.md) records it.

- **A profile has a template:** standard (as before), bank, prepaid or accrual.
- **Prepaid reconciliations keep a schedule.** Each line is an amount, the first month it is expensed and a term in months. It amortizes straight-line, with any rounding in its last month, so it always adds up. The supporting balance is what is still prepaid at the period's end.
  - The page shows each line's remainder, what the period amortized, and the month it ends. For example, 1,200.00 over 12 months from July has 900.00 left at September's end, 100.00 of it amortized in September.
- **Accrual reconciliations keep a schedule too.** Each accrual is an amount, the month it was accrued and the month it should settle. It stays open until its preparer settles it, saying how (the invoice, say), and it is flagged once it is past its month.
  - The supporting balance is what is still open, as a credit balance, the way the GL shows a liability.
- **The system works the balance out.** A schedule's supporting balance is computed again whenever a line is added, removed or settled, and at each refresh. Nobody types it in.
- **Schedules roll forward.** The next period's reconciliation starts with the lines still live: prepaid lines not yet fully amortized, and accruals still open.
- **A bank reconciliation reads as one.** It shows:
  - the statement's balance, plus deposits in transit and less outstanding payments, giving the adjusted bank balance;
  - the books less the bank items not yet booked, giving the adjusted book balance;
  - the difference between the two. The preparer enters the statement's balance as before.
- **The record.** Every schedule change is in the reconciliation's history and the audit trail. The evidence pack has a new file, `reconciliation_schedule_lines.csv`. Lines are never edited or deleted, only marked removed or settled, and the database enforces it.
- **The sample.** Operating cash is now a bank reconciliation. A new sample reconciliation, the carrier accrual (account 2410, labels shipped and not yet invoiced), is an accrual one. The sample chart has no prepaid account, so no sample profile is prepaid.
- Migration 0035, three routes (add a line, remove one, settle an accrual), and gate 17b.

## How it was checked

- **The contracts** (5 new tests): which template takes which supporting balance; months across a year; the amortization's rounding, every month, terms of one month and of 360; an accrual's states; a schedule's balance.
- **The app** (`test_reconciliation_schedules.py`, 5 tests):
  - a prepaid schedule's remainders and amortization;
  - an accrual opened, flagged and settled;
  - the live lines carried to October;
  - the refusals: someone other than the preparer, a reconciliation no longer open, a line that doesn't fit, a bank reconciliation's schedule, and a balance typed in;
  - the evidence pack.
- **Everything else:**
  - the idempotency replay, which now covers the schedule's three routes, and the authorization matrix;
  - every earlier reconciliation test;
  - migration 0035 going down and up, with a schedule line's amount and months shown never to change.
- **The UI** (11 new Vitest tests, 165 in all): the schedule's words, the bank layout's arithmetic, and the panels on screen. The browser suite has a new test with axe: the carrier accrual's schedule, an accrual flagged and settled. The cash test now checks the bank layout.

## Not in this part

- Drafting the period's amortization as a journal.
- Reading a bank statement's lines from a data source. A schedule's lines, and a statement's balance, are typed in for now.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
