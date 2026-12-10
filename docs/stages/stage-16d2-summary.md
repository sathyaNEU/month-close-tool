# Stage 16d-2 summary: the next approvers told

## What this part delivers

The second of 16d's two parts ([stage-16-plan.md](stage-16-plan.md), "16d decisions" as detailed on 2026-12-10). [ADR-0043](../adr/0043-journal-collaboration.md) records it in "The next approvers told (16d-2)". With it, 16d is complete.

- **Approvers hear at once.** When a journal or a batch reaches a level of approval, each person who may approve that level gets a notification in the app straight away. That happens when it is submitted, and when the level before it is approved. The reminders and escalations still follow for those who don't act.
- **Who is told:**
  - approvers by their own roles or through a group;
  - anyone one of them has delegated to for that entity and day.

  Never told:
  - the journal's preparers;
  - anyone who has already approved this submission;
  - anyone the workspace says has left.

  A batch tells its approvers once, about the batch.
- **No one is told twice.** A repeated request tells no one again. A journal recalled and submitted again is news again.
- **Email is ready for a service.** Each notification also queues an email event in the outbox. Until you choose an email service, its handler sends nothing; choosing one changes only that handler.
- Home's "Reminders" panel is now "Notifications", and a batch's notification links to the batch.
- Migration 0033 (the new kind of notification), threat T88, gate 16d2, and a stack test.

## How it was checked

- **The app** (`test_approval_notices.py`, 5 tests):
  - a journal of two levels: its three level-1 approvers are told when it is submitted; the two who may approve level 2 are told when level 1 is approved, but not the one who approved it; nobody is told after the last level;
  - each notification has its outbox event, addressed to its person;
  - a repeated submit tells no one again, and a second submission tells the three again;
  - a delegate and a member of an approvers' group are told, and an approver who has left is not;
  - a batch of two journals tells its approvers about the batch, not its journals, and never its preparers;
  - the email handler takes every event and sends nothing.
- **On the stack** (`test_23_approval_notices.py`): alice submits a journal of 20,000.00; dave and erin are told about level 1; when dave approves, erin is told about level 2 and dave isn't. It runs on the next fresh-stack gate run.
- **Everywhere else:** the reminders, the close's task reminders and the leavers' tests still pass with the notification helpers in their new module. Migration 0033 goes down and up.

## Needs your decision

- **An email service** for these notifications: a mail relay your organization runs, or a provider's API (a new package). Until then, notifications stay in the app.
- Still open: the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
