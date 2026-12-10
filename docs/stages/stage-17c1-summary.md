# Stage 17c-1 summary: action plans on required adjustments

## What this part delivers

The first half of Stage 17's third part ([stage-17-plan.md](stage-17-plan.md), "17c decisions" as detailed on 2026-12-10). [ADR-0046](../adr/0046-reconciliation-action-plans-checklists-statements.md) records it.

- **A required adjustment gets an action plan.** The reconciliation's preparer names who will book it, by when, and what they will do. The owner must be someone who prepares the close in the entity.
  - The owner is told in the app, and the notification leads to the reconciliation. The email waits for an email service, as approvals' do.
  - Setting a new plan replaces the open one. Both stay on record.
- **Done when it's done.** The owner, or the preparer, marks the plan done with a note. This works even after the reconciliation is certified, since an adjustment is often booked the next month.
- **Nothing gets lost.** An adjustment carried to the next period's reconciliation brings its open plan with it.
- **Overdue plans stand out.** They are flagged on the reconciliation, and the period's list of reconciliations counts each one's open and overdue plans.
- **An Action plans page** under Account Reconciliations lists the entity's plans by due date: open, overdue, done or all, everyone's or your own.
- **The record.** Plans are never edited or deleted, only closed, and the database enforces it. Every step is in the reconciliation's history and the audit trail, and the evidence pack has a new file, `reconciliation_action_plans.csv`.
- Migration 0036, three routes (set a plan, mark one done, list them), and gate 17c1.

## How it was checked

- **The app** (`test_reconciliation_plans.py`, 6 tests):
  - a plan set, its owner notified, and a second plan replacing it;
  - a plan marked done by its owner after the reconciliation was certified, and refused to someone else;
  - the refusals: not an adjustment, already linked to its journal, due before it arose, an owner without the role, someone other than the preparer, another reconciliation's item, a reconciliation no longer open;
  - a plan carried to October with its adjustment;
  - the entity's list with its filters and pages, and the period list's counts;
  - the evidence pack.
- **Everything else:** the idempotency replay and the authorization matrix cover the new routes, and migration 0036 goes down and up.
- **The UI** (5 new Vitest tests, 170 in all), and a browser test with axe. In it, alice sets a plan for dave on the carrier accrual's adjustment, and dave finds it among his plans and marks it done.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
