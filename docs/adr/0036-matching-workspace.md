# ADR-0036: the matching workspace, saved views and commands in bulk

Status: proposed with Stage 15d. Date: 2026-12-10. Implements 15d of [stage-15-plan.md](../stages/stage-15-plan.md) ("15d decisions"), with the changes the build made, listed at the end.

## Context

15b gave a match set's results a page each: suggestions, matches, open and held items, each a list with its own commands ([ADR-0033](0033-matching-results.md) to [ADR-0035](0035-matching-reasons-comments-exceptions.md)). BlackLine's matching workspace does more for the people who match every day:

- both sides of a match set in grids, side by side, so a payout and the bank line it belongs with are picked together;
- running totals of what is picked, and the difference a match by hand would leave;
- views people save and share, with the filters and columns they use;
- suggestions confirmed or rejected many at a time.

A match set can hold hundreds of thousands of items, so the grids must page through the read path, as the lists do. Commands are still applied by the match set's single writer, the next run (D6).

## Decision

- **The workspace** is a page per match set and entity (`/matching/sets/{id}/workspace`), reached from the match set's page and the library.
  - Each side is an AG Grid of its own, side by side on a wide screen. It reads the items API a page at a time (50), filtered and sorted on the server: statuses (open and held by default), currency, transaction dates, amounts (typed in the currency's units), the start of the reference. The first page gives the totals of all the filters find.
  - A person picks items on both sides, across pages and filters. A bar under the grids shows each side's count and total by currency, and the difference a match by hand would leave against the match set's limits. From there: match by hand, hold and release, through 15b-2's dialog with 15b-3's reasons.
- **The columns are configuration** (`workspace_columns` on the match set: per side, the canonical fields its grid shows, in order). Without them, the default: transaction date, reference, description, amount, currency and status. The contract holds the fields to those the results carry. The builder edits them, and the match set's page lists them. A person may show others on screen.
- **Saved views** (`matching_views`, migration 0024): a name, and per side its filters, sort and columns (`ViewSpec`), in one match set and entity.
  - A view is its owner's. They may share it with everyone who reads the match set's results in the entity; sharing needs `matching.command` or `matching.approve` there. A reader keeps views of their own.
  - Only the owner changes it (`PUT`, with its ETag) or removes it (`POST :remove`, with its ETag): anyone else who sees it gets a 403, anyone who doesn't a 404. A person keeps at most 50 per match set and entity, each with a name of its own.
  - A list gives the caller's own and the shared ones, by name, 250 at most. Saving, changing and removing a view are audit events (`matching.view.save`, `.change`, `.remove`).
- **Commands in bulk:** `POST /matching/sets/{id}/commands:batch`, up to 100 commands in one entity, naming at most 1,000 items in all.
  - The batch is checked as 15b-2 checks one command, against one read of the items and groups it names. An item named by two of its commands is a 422. If any command doesn't hold, none is made: the answer lists each refused command, its place in the batch and why (`refusals`), a 422 when one is invalid and a 409 when they all no longer hold.
  - Otherwise the commands are recorded in one transaction, in order, each an audit event of its own and waiting for a second person where it must. One run starts for those ready to apply.
  - `GET /matching/sets/{id}/members?entity_id=&group_id=` reads the items of up to 100 groups, each with its version now, so commands on groups name their items in one call. The Suggestions and Matches tabs pick groups across pages, and confirm, reject or unmatch them in bulk.
- **The library's counts:** each card tells, per entity the caller reads, what waits for people: the latest run's suggestions, the open exceptions, and the commands waiting for a second person. The counts come from Postgres: the library reads nothing from the lake.

## Consequences

- A person sees a side a page at a time. A match across many lines on one side means picking across pages; the picks and their totals stay as the pages change.
- A batch is all or nothing, so one item that moved since refuses the batch. The answer names it: the person drops it and sends the rest again.
- Views keep filters and columns, not the picks, and not column widths.
- Bulk commands on groups read each group's items just before they are sent. Between that read and the run, the run checks again, as it does for every command.

## Changes from the plan

1. **Views are per match set and entity,** not per match set: a shared view is read only where its owner shared it, so no filter crosses entities.
2. **Groups' members are read in one call** (`/members`), which the plan didn't name: bulk commands on groups need each group's items and their versions, and reading groups one by one would cost a query per group.
3. **A view keeps which columns show and their order,** not their widths.
