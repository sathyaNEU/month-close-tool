# Stage 15b-3 summary: reason codes, comments and exceptions on matching results

## What this part delivers

The last part of 15b ([stage-15-plan.md](stage-15-plan.md), "15b decisions", 5; [ADR-0035](../adr/0035-matching-reasons-comments-exceptions.md)). The people who work on a match set's results now give reasons a team agreed on, write down what they find, and own the items left open too long, as they do in BlackLine.

- **Reason codes are the match set's own.**
  - Each has a code, a label people read, and the commands it is for.
  - The match set says which commands must give one. A command's dialog offers the codes for its kind, and waits for one when the command must give it; the app refuses any other.
  - The builder edits them, and the match set's page lists them. A match set without codes takes any reason, as before.
- **Comments on an item or a group:**
  - written by those who command or approve matching in the entity, and read by its readers, the oldest first, beside the item or the group;
  - never edited or deleted, and each one audited.
- **Exceptions:** the items a match set leaves open past its threshold, a number of days after their transaction date that the match set sets.
  - Each run finds them, the oldest first, and the app keeps one per item when it settles the run.
  - A person takes one or gives it to a colleague who works on matching in the entity, looks into it, and resolves it with a resolution, or opens it again. Each step is audited.
  - A person's resolution stands while the item is unchanged. An item the run matches or voids ends its exception.
  - A match set's results have an Exceptions tab, and the Exceptions page lists one's own and every one in the entity.
- **A period's evidence pack** has the comments and the exceptions.

## How it was checked

- **The stand-in's plan:**
  - The items open past the threshold on the run's date are its exceptions, the oldest first, with what a person needs to see.
  - Matched, suggested, held and voided items are no exceptions, and a match set without a threshold has none.
  - The items a run matches or voids, which were neither before, are reported so their exceptions end.
  - A run reports its oldest exceptions up to its cap, and its totals count them all.
- **The contract:** reason codes are unique slugs, each for the commands it names; a command that must give a reason has a code for it; the threshold is 1 to 3,650 days.
- **The app:**
  - A command must give one of its match set's reasons where the match set says so, and any reason given is one of them.
  - Comments go on an item or a group the results have, written only by those who work on matching there and never changed: the database refuses the app's own UPDATE.
  - Exceptions are kept from each run as it settles, one per item; a person's resolution of an unchanged item stands, and one the run cleared opens again when the item is found again.
  - Assigning, looking into, resolving and opening again take only the statuses they should, an owner must work on matching in the entity, and each step is audited.
  - Every new POST replays byte for byte, the authorization matrix covers the eight new routes, and migration 0023 goes down and up again.
- **On the stack:** a copy of the payouts template with a day's threshold. The run finds its open items as exceptions; alice takes one, looks into it, comments on its item and resolves it, and the next run leaves her resolution as it is. A hold without the match set's reason is refused, and with it, applied.
- **In the browser, with axe:** a match set's exceptions, one taken on its page and found among one's own on the Exceptions page, looked into, commented on and resolved; a hold that waits for the match set's reason, applied by the next run.
- **The threat model** has T56 to T58: comments or resolutions changed after the fact, exceptions hidden or handed to someone outside the entity, and a run reporting more than the app can keep.

## Changes from the plan

ADR-0035 lists them:

- The threshold counts from the item's transaction date, not from when it was first seen.
- Reason codes may be for any of the six commands, and the match set says which must give one.
- Exceptions have two more steps: looking into one, and opening a resolved one again.

## Packages

None new.
