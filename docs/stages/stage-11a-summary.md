# Stage 11a summary: evidence an auditor can take away

## What this part delivers

The first part of Stage 11 ([stage-11-plan.md](stage-11-plan.md), "11a decisions" and "Gate 11a"): the evidence an external auditor samples at a month-end close, taken from the app as one checkable package, and two controls the package reports on. The decisions are in [ADR-0024](../adr/0024-compliance-evidence.md).

- **The period's evidence pack** (`GET /api/v1/evidence-packs?entity_id=&period=`, for controllers and auditors).
  - **What it holds.** One ZIP of CSV files, read in one `REPEATABLE READ` snapshot:
    - the period and its journals, with their lines, approvals and history;
    - the reconciliations, with their items and events;
    - the close checklist, its tasks and their events;
    - the flux explanations and reviews, and the ERP trial balances;
    - who held which role on the entity, and the audit events naming it;
    - the change log and the access reviews.
  - **The manifest** gives every file's SHA-256 and row count, and the audit chain's head as read.
  - **The same record gives the same bytes.** The pack's SHA-256 is in a response header and in its `evidence.pack` audit event.
  - **In the UI**, an Evidence column on the periods page downloads it.
- **Access reviews** (`/api/v1/access-reviews`, and the Administration menu's "Access reviews").
  - A platform admin opens a review over entities or global roles, and every active assignment in scope becomes an item.
  - An entity's controller decides its items, a platform admin the global ones: keep, or revoke with a reason. Nobody decides their own access, and the table refuses that too.
  - Closing waits for every decision and revokes the marked assignments in the same transaction, each recorded as its reviewer's `access.revoke`.
  - One review is open at a time. Migration 0013 adds the two tables.
- **The change log** in the pack: every configuration version activated or retired in the pack's window, with its author, submitter, approver and activator, and the specification's SHA-256.
- **The writer check:** only the engine's jobs wrote the engine's tables.
  - **What it reads.** For each of the 14 match and ledger tables, `DESCRIBE HISTORY` from a day before the period's first day until now. It reads through the read path: Spark Connect locally, the SQL warehouse on Databricks.
  - **Who passes.**
    - On Databricks, a commit passes when the platform recorded the jobs' identity as its writer (`CLOSE_JOBS_IDENTITY`: the install's service principal, or on the dev workspace the deploying user).
    - Locally, Delta records no user, so a commit passes when it carries an engine run's metadata.
    - `OPTIMIZE` and `VACUUM` pass whoever ran them.
    - Anything else is an exception.
    - A history that doesn't reach back to the window's start fails the check.
  - **Engine side.** Migration V010 keeps the engine's tables' history for 400 days, and the migrations now record their run on every commit, as the writing jobs already did.
  - **Where it shows.**
    - It is the close checklist's new automatic check, `ledger_writers`, in the sample checklist, so the stack's end-to-end close runs it.
    - The evidence pack lists every commit in its window (`ledger_writers.csv`), and says in its manifest and its audit event whether the check passed.
  - **Grants.** The app and the installer have SELECT on the engine's two schemas, which `DESCRIBE HISTORY` needs.

## Results

The gate's report, [stage-11a-report.md](stage-11a-report.md), is the record once it has run. Before it:

| Check | Result |
|---|---|
| App tests | 297 passed (and the audit chain's known xfail). New: the pack's contents, manifest, sameness and access (2); access reviews (3); the writer check on the checklist, in the pack, without a read path, and its window (4); the idempotency test replays the reviews' POSTs; the authorization matrix has the pack and the reviews' routes |
| Unit tests | 586 passed, contracts coverage 96.6%. New: the installer's and the app's history grants, the jobs' identity in `app.yaml`, every gate's test reports read where its steps write them |
| Platform tests | the writer check's verdicts and coverage (10), the warehouse's history statement and struct column (2), and a real local Delta table with a commit made outside the engine (1) |
| Engine Spark tests | the engine's tables keep 400 days of history, and every commit the migrations make names their run (2 new, 10 in the module) |
| UI | static checks clean; 39 Vitest tests; two new browser tests, the pack's download and an access review, run by the gate |
| Lint and types | ruff, the Spark-ban lint and mypy strict clean |

The workspace checks run in the gate:
- `close-dev` is redeployed first with 11a's engine (V010) and app (the jobs' identity, the history grants), as 10b and 10c were.
- The clean install builds from the tree.

## Found and fixed while building

1. **Gate 10d read no test reports.** It reused 10c's steps, which write their JUnit reports under 10c's name. The shared run of gates 9c to 10d caught it in its first 21 minutes and started again. The fix is in [stage-10d-summary.md](stage-10d-summary.md), item 8.
2. **Gate 9c's first run failed one browser test.** axe judged a dialog's button halfway through a transition. The suite now waits for transitions before axe reads a page ([stage-9c-summary.md](stage-9c-summary.md)).
3. **The migrations' own commits named no run.** `ddl_apply` created and altered tables without the run metadata the writing jobs record, so locally the writer check couldn't tell its commits from anyone else's. It now records its run for every statement.
4. **The idempotency test didn't know the access reviews' POSTs,** and failed until it replayed them.
5. **The pack's CSVs would have run a formula someone typed.**
   - A description starting with `=` opens in a spreadsheet as a formula (CWE-1236).
   - The journal population export has guarded against that since Stage 7a. The pack now uses the same guard, a leading apostrophe on text that starts like a formula, and its manifest says so.
   - ADR-0024 had said CSV had no such risk. It now says it does, and how the pack defends.

## Where the build differs from the plan

1. **Locally the writer check knows the jobs by their commits' metadata,** not by an identity: Delta on Spark records no user. Only the jobs service holds the lake's writer key, and anyone with the key could imitate the mark. ADR-0024 says so.
2. **History kept for 400 days** (V010) was not in the plan. With Delta's default of 30 days, a check at close couldn't cover the start of a month.
3. **The writer check is on the sample close checklist** for every entity, so the stack's end-to-end close runs it. A stack made before 11a fails it, because its tables' first commits name no run, until it is rebuilt (`make down-v`).

## Needs your decision

Nothing new. Still open:
- a second, clean workspace;
- a Marketplace provider profile and the app's security review;
- workload identity federation for CI/CD;
- `X-Forwarded-User`'s format.
