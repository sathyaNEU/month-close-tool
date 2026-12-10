# Stage 15d summary: the matching workspace

## What this part delivers

The matching workspace ([stage-15-plan.md](stage-15-plan.md), "15d decisions"; [ADR-0036](../adr/0036-matching-workspace.md)): where the people who match every day work a match set's items, as BlackLine's workspace lets them.

- **Both sides side by side.** Each side of a match set is a grid of its own, a page at a time, filtered and sorted on the server: statuses, currency, dates, amounts, the start of the reference.
  - A person picks items on both sides, across pages, and sees as they go each side's count and total and the difference a match by hand would leave.
  - From the picks they match by hand, hold or release, with the match set's reasons.
- **The columns are the match set's.** The builder sets which columns each side's grid shows first, and in what order. A person can show others.
- **Saved views.** A person saves the workspace as it is (each side's filters, sort and columns) under a name, and may share it with everyone who reads the match set's results in the entity. Only they change or remove it.
- **Suggestions worked in bulk.** The Suggestions and Matches tabs pick groups across pages, then confirm, reject or unmatch them together. A batch is made whole or not at all; when one command no longer holds, the answer says which and why.
- **The library counts what waits** in each match set: suggestions, open exceptions, and commands waiting for a second person.

## How it was checked

- **The contract:** the workspace's columns name each bound side once at most, each a field the results carry, once.
- **The app:**
  - A batch names its groups' items as one read gives them, is checked against one read, and is made together or not at all. Each refused command is named with its place and its reason, and nothing is recorded. An item named twice, or more than 100 commands, is a 422. A batch that is made starts one run, each command its own audit event.
  - Views are their owners'. Names are one's own, at most 50 a person. A shared view is read in its entity, and sharing is held to those who command or approve matching. Changes need the ETag, and only the owner makes them. Each step is audited.
  - The library counts open exceptions and commands waiting for a second person.
  - Every new POST replays byte for byte, the authorization matrix covers the six new routes, every list is bounded, and migration 0024 goes down and up again with the app's privileges intact.
- **On the stack:** a copy of the bank template whose first rule suggests. Its three suggestions are confirmed in one batch, which the run it starts applies, and the same batch sent again is refused whole. A view alice shares is read by dave, changed with its ETag and removed.
- **In the browser, with axe:**
  - two suggestions confirmed and the third rejected in bulk, each batch applied by the next run;
  - the workspace's two grids with the match set's columns, a match by hand picked across them with each side's picks and the difference shown;
  - a view saved, shared and applied again.
- **The threat model** has T59 and T60: batches that apply in part or flood the runs, and views that cross entities or are changed by someone else.

## Changes from the plan

ADR-0036 lists them:

- Views are per match set and entity.
- Groups' members are read in one call.
- A view keeps which columns show and their order, not their widths.

## Packages

None new.
