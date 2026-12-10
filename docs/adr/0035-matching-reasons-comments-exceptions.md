# ADR-0035: reason codes, comments and exceptions on matching results

Status: proposed with Stage 15b-3. Date: 2026-12-10. Implements 15b-3 of [stage-15-plan.md](../stages/stage-15-plan.md) ("15b decisions", 5), with the changes the build made, listed at the end.

## Context

Stage 15b-2 lets people act on a match set's results ([ADR-0034](0034-matching-commands.md)). Three things BlackLine has around those actions were still missing:

- **Reasons a team agrees on.** A command's reason code was any slug a person typed, so reasons couldn't be counted or required.
- **A place to say what was found.** A person looking into an item had nowhere to write it beside the item, and the next person couldn't read it.
- **Exceptions with an owner.** Items left open for weeks were only a count in a run's totals. Nobody owned one, and nothing recorded how it ended.

The lake has one writer per match set and entity, the run (D6), so people's own records (comments, an exception's owner and resolution) belong in Postgres, with the app's other records.

## Decision

- **Reason codes are the match set's configuration** (`reason_codes` in its specification, `close_contracts.config.match_set`).
  - Each has a code (a slug, unique in the match set), a label people read, and the commands it is for (any of the six kinds).
  - `reason_required` names the commands that must give one; each needs a code for it, or the specification is refused.
  - The app checks a command's reason when it is made (422): a command that must give one gives one, and any code given is one of the match set's codes for its kind. A match set without codes takes any slug, as 15b-2 did, so earlier versions keep working.
  - The builder edits them, the match set's page lists them, and a command's dialog offers the codes for its kind, waiting for one when the command must give it.
- **Comments on an item or a group** (`matching_comments`, migration 0023).
  - A comment names a match set, an entity and one item or one group the results have (404 otherwise). Its body is 1 to 4,000 characters of plain text.
  - Those who command or approve matching in the entity write them (`matching.command` or `matching.approve`), and its readers read them (`matching.read`), the oldest first, at most 500 per item or group.
  - A comment is never edited or deleted: the app's database role has no UPDATE, DELETE or TRUNCATE on the table. Each is an audit event (`matching.comment`).
  - The API: `GET` and `POST /matching/sets/{id}/comments?entity_id=&item_id=` (or `group_id=`). The item's and the group's pages show them, with a box to add one.
- **Exceptions are items left open past the match set's threshold** (`exception_after_days`, 1 to 3,650 days after the item's transaction date).
  - **The run finds them.** The stand-in reports the items open on the run's date past the threshold, the oldest first and at most 1,000, with what a person needs to see (side, currency, amount, date, reference); its totals count them all. It also reports the items it matched or voided that were neither before (at most 2,000). A held, suggested or matched item is no exception.
  - **The app keeps them** (`matching_exceptions`, migration 0023), one per item, when it settles the run, in the same transaction:
    - an item found for the first time opens an exception;
    - one still open is brought up to date (version, amount, the run that last found it);
    - one a person resolved stays resolved while the item is unchanged; it opens again if the item's version changed, or if the run had resolved it;
    - the items the run matched or voided resolve their open exceptions, by `system:matching`, with that resolution.
  - **People work on them**, with `matching.command` in the entity:
    - assign one to someone who holds `matching.command` there too (the app looks in `effective_roles`, so a role held through a group counts), or take it themselves;
    - mark it as being looked into;
    - resolve it with a resolution (1 to 2,000 characters);
    - open a resolved one again.

    Each step locks the exception and refuses it (409) unless its status takes the step: assigning and resolving take an open exception or one being looked into, looking into takes an open one, and opening again a resolved one. Each is an audit event (`matching.exception.assign`, `.investigate`, `.resolve`, `.reopen`), and a run's settling is one too (`matching.exceptions`).
  - **The API:** `GET /matching/exceptions?entity_id=&match_set_id=&status=&owner=&unassigned=`, a page at a time, the oldest item first; `GET /matching/exceptions/{id}`; `POST /matching/exceptions/{id}:assign`, `:investigate`, `:resolve` and `:reopen`. Each POST is idempotent, and the lists cover the caller's entities.
  - **On screen:** a match set's results have an Exceptions tab; the Exceptions page, under Transaction Matching, lists one's own and every one in the working entity, open or resolved.
- **Evidence.** A period's evidence pack has the entity's comments written in its window (`matching_comments.csv`), and its exceptions found by the window's end and still open, or resolved, in it (`matching_exceptions.csv`).

## Consequences

- An exception reflects the last run: an item that ages past the threshold between runs becomes one at the next run. A match set that runs daily is a day behind at most.
- A run reports 1,000 exceptions at most, the oldest first, so a match set with more shows those and counts the rest. The others are found as the oldest are matched or resolved.
- Holding an item doesn't end its exception: a person resolves it, or it ends when the item is matched or voided. A held item that wasn't an exception doesn't become one.
- Comments and resolutions are people's words about financial records, kept for good with the audit trail. A comment that should not have been written stays, and a later one corrects it.

## Changes from the plan

1. **The threshold counts from the item's transaction date,** not from when the item was first seen: each result row carries the date, and the age people read on screen is the age of the transaction.
2. **Reason codes may be for any of the six commands,** confirm and release too. `reason_required` says which must give one, rather than every command a code is for.
3. **Two more steps:** looking into an exception, and opening a resolved one again.
