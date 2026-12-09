## What this part delivers

The second part of the enterprise UI ([stage-9-plan.md](stage-9-plan.md)): the close's screens, built and tested on the local stack with no Databricks compute. The decisions are in [ADR-0022](../adr/0022-the-enterprise-ui.md), whose "Stage 9b" section adds to them.

- **Periods.** Each period of the working entity, with the moves it allows: soft close, close, lock, and reopen with a reason. The next period can be opened from the same page.
- **The close checklist as a board.** Open, prepared and done columns. A task opens in a panel with its assignees, due date, what it waits for, its checks and evidence, and its history. Prepare, review, send back and reopen follow the server's rules, and an automatic task is checked by anyone who may prepare. Reassigning comes with 9c's people picker.
- **The flux review.** Each account this period against the last, the changes that need explaining, the explanations (bound to the server's amounts, so a later change needs a new one), and the reviewer's sign-off.
- **The ledger.** Balances for the period, the roll-forward across periods with any break it finds, and every account's posted journal lines.
- **Journal imports.**
  - A CSV file or an Excel workbook of journals: every journal is created, or none is.
  - A file with problems lists each one where the file has it: its line, and its column as the file names it.
  - A starting file for each template: the header row with that template's columns, and nothing that could be imported by mistake.
  - Every import has a record page, listing the journals it created or the problems that stopped it, and an imported journal links back to it.
- **Batches.** A preparer starts a batch, adds their own drafts a page at a time, takes them out again, and submits it. An approver approves or rejects it as one. The page offers only the moves the caller may make now.
- **The tie-outs.** For a controller or an auditor:
  - the Databricks GL against the ERP's latest accepted trial balance, the differences first;
  - every trial balance the ERP sent for the period, accepted or not, with each problem by line;
  - posted journals in Postgres against their lines in the Delta ledger, by period.

  The ERP's integration client sends the trial balances, so the page only reads.
- **Recurring journals.** Each active one's schedule, one journal's amount, who it is prepared as, the next period it is due, the periods due with no journal (skipped, with the reason sent to its preparer), and the journals it made.
- **What the API adds for it** (each with tests, and described in the OpenAPI document):
  - the close's and the ledger's answers are described models, checked against real answers;
  - the journal list filters by source, import and batch, and finds drafts in no batch (migration 0010 indexes journals by import);
  - the batch list is paged by cursor, and a batch says what the caller may do to it;
  - one call gives the recurring journals' schedule and what each made.

## Results

The gate's report, [stage-9b-report.md](stage-9b-report.md), is the record. Before it ran:

| Check | Result |
|---|---|
| UI unit tests | 30 Vitest tests, 5 of them new: an import's issues by line and column, the starting file's columns, a file sent as it is with its content type, and the same file again on a retry |
| Browser suite | 45 Playwright tests: 25 in Chromium with axe on every page, and the 10 smoke flows in each of Firefox and WebKit. 9b's flows: periods, the board and a task, flux, the ledger and its drill-down, imports (a good file and a rejected one), batches (approved, and rejected), the tie-outs, and recurring journals |
| App tests | 6 new tests, and checks added to existing ones: every described answer of the close, the ledger, imports, batches, the tie-outs and the schedule is checked against its model |
| Size | The shell's JavaScript is 157 KiB gzipped (budget 250); 15 pages load on demand, the largest (the editor) 22 KiB |

## The gate's result

Gate 9b ran every step on a4fee68 in 168 minutes ([stage-9b-report.md](stage-9b-report.md)). All 42 steps passed, and 152 of its 153 criteria. Its last step started `close-dev`, checked it and stopped it again.

The one that failed was the gate's own mistake, not the app's: **"The close's answers are described and checked against real ones"** found 2 of its tests, where it needs at least 20. It named two test modules by their file paths (`test_close.py::`), and a JUnit report names a test `services.app.tests.test_close::...`, so those patterns matched nothing. Every test it means passed in the run. With the patterns fixed, the same criterion evaluated against this run's own JUnit report passes, 21 of 21. A tools test now refuses any criterion that names its tests by a file path. Gate 9c runs every 9b criterion again, this one included.

## Found and fixed while building

1. **Two kinds of rejected upload weren't proper problem documents.**
   - A rejected journal import answered 422 with `"status": "rejected"`, where RFC 9457 has the HTTP status.
   - A rejected ERP trial balance answered 422 with no title, so a client couldn't read it as a problem, and lost its issues.
   - Both are problem documents now, keeping their own fields; the stored records still say "rejected".
2. **An import's problems named the draft's fields, not the file's columns.** A line's amount was `amount_minor`, a dimension `dimensions/program`. They now name the file's own columns: `amount`, `line_description`, `dim:program`, `value:reason_code`.
3. **An unbalanced journal's message was in minor units** ("debits 1000 don't equal credits 900"), for imports and every API client. It now says "debits of 10.00 USD don't equal credits of 9.00 USD", formatted so no amount can make it fail.
4. **The batch list had no paging.** It answered up to 200 batches with every member journal of each, up to 500 a batch. It is now a paged list of summaries with a journal count; one batch's page lists its journals.
5. **The posting tie-out's sums weren't named as money.** `debits` and `credits` are sums of minor units, and a browser rounds a plain number past 2**53, silently. They are `debit_minor` and `credit_minor` now, which the UI reads exactly, like every other amount.
6. **The drafts to add to a batch weren't bounded.** The first version listed every draft of the caller's, hundreds after many test runs. The journal list now finds drafts in no batch on the server, 20 a page.
7. **axe found two more problems**, both fixed:
   - the links to an import's new journals were smaller than WCAG 2.2's 24-pixel target, with too little room around them;
   - a hovered table row's link had too little contrast.
8. **The close's dates come from the stack's calendar.** The stack's generator dates its calendar to 2026-11-04, so September is the latest period a checklist can be generated for; the tests use it.
9. **Ledger lines are posted journals' lines.** The engine's own activity is in balances and the roll-forward but not in the lines' list, which now says so.

## Where the build differs from the plan

1. **The ERP uploads screen only reads.** Uploading a trial balance needs the integration client's permission (`erp.extract`), which people don't hold. The plan listed "ERP uploads" with the tie-out, and the page shows every upload with its problems.
2. **Recurring journals are read here; their definitions are changed in 9c,** with every other configuration, through maker-checker.
3. **Reassigning a close task waits for 9c,** which brings the people picker it needs. The API's reassign move is unchanged.
4. **The API grew for the close's screens:** the filters, the paged batch list, the batch's allowed actions and the schedule call. ADR-0022's 9b section records them.

## Needs your decision

1. **Nothing blocks 9c.** The plan's packages cover governance and administration.
2. **Carbon's styles are 110 KiB gzipped,** because the UI loads every component's styles. Loading only the components it uses would cut that. It is a performance step for the end, not a blocker; say if you want it sooner.
3. **Still open from 10a:** what `X-Forwarded-User` looks like on the dev workspace (`/api/v1/whoami` in your browser), whenever convenient.
