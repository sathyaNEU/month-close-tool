# ADR-0024: compliance evidence an auditor can take away

Status: proposed with Stage 11a. Date: 2026-12-09. Implements the roadmap's Stage 11 items on ITGC evidence and auditor export packs ([stage-11-plan.md](../stages/stage-11-plan.md), "11a decisions").

## Context

An external auditor tests a month-end close by sampling it: the period's journals with their approvals, the reconciliations with their sign-offs, who could do what, and what changed in the configuration. ITGC testing adds periodic access reviews and evidence that only the controlled process wrote the ledger.
- **The system of record already holds all of it** in Postgres:
  - the journals' history and approvals (ADR-0016);
  - the reconciliations' events (ADR-0023);
  - the checklist's events (ADR-0020);
  - role assignments with their grant and revoke times (ADR-0014);
  - configuration versions with their maker-checker trail;
  - an audit log whose events are chained by hash (ADR-0014).
- **What was missing** was a way to take it away as one consistent, checkable package, and a recurring review of who holds access.
- **The engine's tables are outside the system of record's audit log.** Delta keeps every commit in a table's history: its version, time and operation, and on Databricks who made it. Nothing yet checked that only the engine's jobs wrote them.

## Decision

- **The evidence pack.** A ZIP for an entity and period, for controllers and auditors (`evidence.export`):
  - **Contents.** CSVs of the system of record's rows for that entity and period, read in one `REPEATABLE READ` snapshot so the files agree. A manifest gives every file's row count and SHA-256, and the audit chain's head as read.
  - **The window.** Access, audit events, the change log and access reviews cover the period's first day to the pack's generation, because a period is closed after it ends.
  - **Stable bytes.** The ZIP's bytes depend only on its files: fixed timestamps and sorted names.
  - **Recorded.** Its SHA-256 is returned in a header and recorded in an `evidence.pack` audit event, so any copy can be checked against the record later.
  - **Not chosen:**
    - Excel: CSV opens anywhere and diffs cleanly. A CSV opened in a spreadsheet can still run a formula someone typed (CWE-1236), so text that starts like one is written with a leading apostrophe, as the journal population export does, and the manifest says so.
    - A PDF report: an auditor re-performs from data, not from a rendering.
- **Access reviews.** A platform admin opens a review over some scopes. Each role assignment active in them becomes an item. An entity's controller decides its items (`access.review`), and a platform admin the global ones; nobody decides their own access, which the table also refuses. Closing needs every item decided, and revokes the marked assignments in the same transaction, each recorded as the deciding reviewer's `access.revoke` with its reason. One review is open at a time, so an item belongs to exactly one open review.
- **The change log** is the configuration versions activated or retired in the pack's window, with their author, submitter, approver and activator. A specification is named by its SHA-256, and its full text stays in the configuration screens.
- **The writer check.** For every engine table (each match and ledger table, `ENGINE_WRITTEN`), it reads `DESCRIBE HISTORY` from a day before the period's first day until now. The day's lead means no entity's time zone leaves a gap between one period's window and the next. Each commit in that window is judged:
  - **On Databricks** a commit passes when the platform recorded the jobs' identity as its writer (`CLOSE_JOBS_IDENTITY`): the install's service principal, or on the dev workspace the deploying user. On serverless, commits carry no metadata, so the recorded writer is the only identity there is.
  - **Locally** Delta records no user. The jobs service alone holds the lake's writer key, and every commit the engine makes now carries its run's metadata (`userMetadata`), the migrations' own included. A commit passes when it names an engine run that way.
  - **Maintenance** that changes no data (`OPTIMIZE`, `VACUUM START`, `VACUUM END`) passes whoever ran it, and is listed. Databricks' predictive optimization runs it as its own identity.
  - **Anything else is an exception,** a restore included.
  - **Coverage.** The check fails when a table's history doesn't reach back to the window's start, or the window holds more commits than it reads (20,000 a table). It can't vouch for what it can't read.
  - **History kept.** Migration V010 keeps the engine's tables' history for 400 days (`delta.logRetentionDuration`), where Delta's default is 30. That covers a year of audit and the close after it.
  - **Where it shows.** The close checklist runs it as the `ledger_writers` automatic check, which the sample checklist now has. The evidence pack lists every commit in its window (`ledger_writers.csv`), and its manifest and audit event say whether the check passed.
  - **Reads.** It goes through the read path: Spark Connect locally, the SQL warehouse on Databricks. `DESCRIBE HISTORY` needs SELECT, so the app has SELECT on the engine's two schemas, which cover the tables made later too. It reads rows only of the tables its read path serves. The installer has the same grant, to hold an install to the check.
  - **Not chosen:**
    - Databricks' system tables (lineage, the audit log): they need an account admin's grant, and not every workspace has them.
    - A job that runs the check: each check would start serverless compute, for a read the warehouse already does.
    - Table resources for each engine table: a grant on the two schemas is exactly the engine's tables, the tables made later included.

## Consequences

- **A pack is only as complete as the record.** Anything done outside the app, such as a direct database change, isn't in it. The audit chain's head in the manifest lets an auditor run the chain verification (ADR-0014) up to the same point.
- **The pack is generated on request, synchronously,** which is fine for a month of one entity at sample and expected volumes. Stage 12's production volumes may need it built in the background and kept in a volume.
- **A review that is never closed holds nothing up,** but it blocks the next one. Its due date and its open items are visible on the review page.
- **The writer check is only as strong as what the history records.**
  - On Databricks the writer is the platform's record of the caller.
  - Locally it is a convention: the writer key's only holder marks its commits, and anyone with the key could imitate the mark. The local stack has no other identity in its lake.
  - A stack made before 11a fails the check, as its tables' first commits name no run, until it is rebuilt (`make down-v`).
- **The check reads at most 20,000 commits a table in a window.** A busier engine needs the check run more often than once a close, or its own record of commits.
- **Tests:**
  - the pack's contents against the record, and its manifest against its files;
  - reviews' separation of duties and revocation;
  - the authorization matrix;
  - browser tests for the download and the review;
  - the writer check's verdicts and coverage, on histories in memory, a real local Delta table, the warehouse's statement, and the stack's close;
  - on the workspace, the dev catalog's tables and a clean install's, against the identity each one's jobs run as.
