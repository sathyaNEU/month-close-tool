# Stage 17c-2 summary: checklists and certification statements

## What this part delivers

The second half of Stage 17's third part ([stage-17-plan.md](stage-17-plan.md), "17c decisions" as detailed on 2026-12-10), so 17c is complete. [ADR-0046](../adr/0046-reconciliation-action-plans-checklists-statements.md) records it.

- **A checklist before preparing.** A reconciliation profile can ask its preparer up to 20 questions, such as "Is the bank statement attached?".
  - The preparer answers each yes, no or not applicable. A no needs a comment saying why.
  - The reconciliation can't be prepared until every question is answered. The preparation's history keeps the answers as they were.
  - Reviewers and approvers see the answers, with who gave each and when.
- **A statement at each sign-off.** A profile set can name what the preparer, the reviewer and the approver each affirm, for example "I prepared this reconciliation from complete and accurate supporting documents".
  - Each sign-off shows its statement in a dialog. The button stays off until the person ticks "I affirm this statement".
  - The server checks that the statement affirmed is the reconciliation's own, by its fingerprint (SHA-256), and the history records it with the profile set's version.
- **Frozen at generation.** Both are copied when a reconciliation is generated, so a later change to the profiles never changes what a close in progress asks or affirms.
- **The sample.** Operating cash now asks two questions, and the sample profile set names the three statements.
- Migration 0037, one new route (answering the checklist), and gate 17c2.

## How it was checked

- **The contracts** (3 new tests): the checklist's and statements' limits, when a checklist counts as answered, and the statement's fingerprint.
- **The app** (`test_reconciliation_checklists.py`, 2 tests):
  - the checklist answered before preparing: a no without its comment refused, the answers kept by the preparation and after a send-back;
  - each sign-off affirming its statement: refused without it or with another, and recorded.
- **Everything else:** the idempotency replay signs off October's sample reconciliations with their statements affirmed and answers operating cash's checklist. The authorization matrix covers the new route, and migration 0037 goes down and up.
- **The UI** (4 new Vitest tests, 174 in all). In the browser test, operating cash's checklist is answered and every sign-off affirms its statement, from preparation to approval, checked with axe.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
