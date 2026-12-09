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

## Decision

- **The evidence pack.** A ZIP for an entity and period, for controllers and auditors (`evidence.export`):
  - **Contents.** CSVs of the system of record's rows for that entity and period, read in one `REPEATABLE READ` snapshot so the files agree. A manifest gives every file's row count and SHA-256, and the audit chain's head as read.
  - **The window.** Access, audit events, the change log and access reviews cover the period's first day to the pack's generation, because a period is closed after it ends.
  - **Stable bytes.** The ZIP's bytes depend only on its files: fixed timestamps and sorted names.
  - **Recorded.** Its SHA-256 is returned in a header and recorded in an `evidence.pack` audit event, so any copy can be checked against the record later.
  - **Not chosen:**
    - Excel: CSV opens anywhere, diffs cleanly, and has no formula injection to defend against.
    - A PDF report: an auditor re-performs from data, not from a rendering.
- **Access reviews.** A platform admin opens a review over some scopes. Each role assignment active in them becomes an item. An entity's controller decides its items (`access.review`), and a platform admin the global ones; nobody decides their own access, which the table also refuses. Closing needs every item decided, and revokes the marked assignments in the same transaction, each recorded as the deciding reviewer's `access.revoke` with its reason. One review is open at a time, so an item belongs to exactly one open review.
- **The change log** is the configuration versions activated or retired in the pack's window, with their author, submitter, approver and activator. A specification is named by its SHA-256, and its full text stays in the configuration screens.

## Consequences

- **A pack is only as complete as the record.** Anything done outside the app, such as a direct database change, isn't in it. The audit chain's head in the manifest lets an auditor run the chain verification (ADR-0014) up to the same point.
- **The pack is generated on request, synchronously,** which is fine for a month of one entity at sample and expected volumes. Stage 12's production volumes may need it built in the background and kept in a volume.
- **A review that is never closed holds nothing up,** but it blocks the next one. Its due date and its open items are visible on the review page.
- **Tests:** the pack's contents against the record, and its manifest against its files; reviews' separation of duties and revocation; the authorization matrix; browser tests for the download and the review.
