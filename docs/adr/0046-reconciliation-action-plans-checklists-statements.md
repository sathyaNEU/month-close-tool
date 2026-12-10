# ADR-0046: action plans, checklists and statements on reconciliations

Status: proposed with Stage 17c. Date: 2026-12-10. Implements 17c of [stage-17-plan.md](../stages/stage-17-plan.md) ("17c decisions", as detailed on 2026-12-10).

## Context

A reconciliation lists a required adjustment as a reconciling item, and the item is linked to its journal once the journal exists (ADR-0023). Until then nothing says who will book it or by when, and an adjustment can be carried month after month without anyone owning it. BlackLine gives each required adjustment an action plan. It also asks the preparer to answer a reconciliation's checklist before preparing, and each sign-off to affirm a certification statement (17c-2).

## Decision

### Action plans (17c-1)

- **A plan** belongs to a required adjustment a reconciliation lists and hasn't linked to its journal: once its journal is linked, the journal is the plan. It names:
  - its owner, who holds `close.prepare` in the entity. Every role that books journals holds it, and so do controllers;
  - its due date, on or after the day the item arose;
  - what will be done, up to 2,000 characters.
- **One open plan per item.** Setting another withdraws the open one, recorded as replaced. A unique index on the item, among open plans, holds this under concurrent requests too.
- **Who:** the reconciliation's preparer sets a plan, while the reconciliation is open. The plan's owner, or the preparer, marks it done with a note, at any status of the reconciliation, since an adjustment is often booked after its reconciliation is certified. Every move needs the period to take entries and takes the period's turn, as every reconciliation move does.
- **Carried:** generating the next period's reconciliation carries the open plans of the adjustments it carries. Each new plan names the one it came from, which is marked carried.
- **Overdue:** an open plan past its due date, by the database's date. A reconciliation's detail shows each plan's state, and the period's list counts its open and overdue plans.
- **The entity's plans:** `GET /reconciliations/action-plans` lists them by due date and id, paged with a cursor bound to its filters (open, overdue, done, or all; the caller's own), to those who read the entity.
- **The owner hears:** an `action_plan` notification when a plan is set, which leads to the reconciliation, and an event on the outbox for email, sent once an email service is chosen (ADR-0043).
- **The record:** `reconciliation_action_plans` is insert-only for the app's role, except closing a plan: a column-level grant on its status and who closed it, when and why. Every move is in the reconciliation's history (`set_plan`, `plan_done`) and the audit trail, and the evidence pack carries `reconciliation_action_plans.csv`.
- **On screen:** an adjustment's plan shows on the reconciliation, with forms to set one and to mark it done. The Action plans page, under Account Reconciliations, lists the entity's plans.

### Checklists and statements (17c-2)

- **A profile's checklist:** up to 20 questions, each an id (distinct within the profile) and its text, up to 500 characters. A reconciliation copies its profile's checklist when it is generated (migration 0037), so a later version never changes a close in progress.
- **Answers:** the reconciliation's preparer answers while it is open: yes, no or not applicable, with a comment, which a no needs. A later answer replaces an earlier one. Every change is in the history (`answer`) and the audit trail, and each answer records who gave it and when.
- **Preparing** is refused until every question is answered and every no says why, and the preparer isn't offered it before then. The preparation's history keeps the answers as they were. Sending back and reopening keep the answers, for the preparer to change.
- **Statements:** a profile set may name what the preparer, the reviewer and the approver each affirm, up to 2,000 characters each. A reconciliation copies them when it is generated.
- **Affirming:** each sign-off that has a statement sends `affirmed`, the SHA-256 of the statement's text. It is refused without it, or with another's: the person signs off on the words they were shown. The history records the statement's hash and the profile set's version. Without statements, the sign-offs are as before. A reconciliation certified by its rule affirms nothing, since no person signs it off.
- **On screen:** a checklist panel, with the answers for the preparer to change and for the reviewers to read; and each sign-off's statement in a dialog, whose button stays disabled until the person ticks "I affirm this statement".
- **The sample:** operating cash asks two questions, and the sample profile set names the three statements.

## Consequences

- A required adjustment has an owner and a date, and stays visible across periods until it is booked.
- Preparing isn't blocked by an adjustment without a plan: the plan records responsibility, and the tolerance still decides whether a reconciliation can be prepared.
- A plan marked done doesn't check that the adjustment was booked. Its note says how, and the next period's reconciliation still lists the adjustment until its journal posts.
- A checklist answered and a statement affirmed are part of the record an auditor sees, with who did each and when.
- Every sign-off on a profile set with statements carries the statement's hash, so a client must show the statement before it can sign off.
