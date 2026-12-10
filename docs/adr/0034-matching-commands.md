# ADR-0034: people's commands on matching results

Status: proposed with Stage 15b-2. Date: 2026-12-10. Implements 15b-2 of [stage-15-plan.md](../stages/stage-15-plan.md) ("15b decisions", 2 to 4), with the changes the build made, listed at the end.

## Context

Stage 15a's runs decide a match set's groups, and 15b-1 shows them through the read path. People must act on them, as they do in BlackLine:

- confirm or reject a suggestion;
- match items by hand;
- unmatch a match that is wrong;
- set items aside, and put them back.

The roadmap's design (D6) keeps one writer per match set and entity: the run, under its lease, with fencing. So the app can't write the lake when a person asks. And the state a person acts on can change before the next run (a source corrected, another run in between), so a command must still hold when it is applied.

## Decision

- **A command names what the person saw** (`close_contracts.matching_commands`).
  - It has a kind (`confirm`, `reject`, `manual_match`, `unmatch`, `hold`, `release`), the match set and the entity, the group for the three that act on one, and the items, each with the version the person read. A reason code (a slug) and a comment are optional.
  - The contract checks each kind's shape:
    - a group's three name it;
    - the item kinds don't;
    - a match by hand takes two items or more;
    - an item is named once, at most 200.
- **The app records it, the next run applies it.**
  - `matching_commands` (migration 0022) holds each command and its life: `awaiting_approval` or `queued`, then `in_run` once a run takes it, then `applied` or `refused`; or `declined` or `cancelled`.
  - Starting a run takes the queued commands of its match set and entity, oldest first and at most 200, into its snapshot (ADR-0019's mechanism). The job reads them there, so every attempt of the run applies the same commands. The configuration's hash covers the match set and data sources only.
- **A command ready to apply starts a run** when none is in progress for its match set and entity. Otherwise it waits:
  - when a run settles, the scheduler starts the next one for commands no run has taken yet;
  - a run that fails, or is refused, gives its commands back to the queue. They don't start a run themselves (that could loop on a refusal), so the next run takes them.
- **The app checks a command against the results as the read path shows them now.**
  - A 409 when it no longer holds: an item isn't the match set's, isn't at the version named, or isn't in a state the kind takes; a group isn't in a state its command takes; a command on a group doesn't name every item of it.
  - A 422 for a match by hand beyond the match set's limits.
  - A command naming an item that an open command names is refused (409), under an advisory lock per match set and entity, so two can't both pass.
- **The run checks it again, and applies it whole or not at all** (`close_engine.reference.match_run`, the `commands` phase).
  - Commands apply after the corrections and before the waterfall, in the order they were made, each seeing what the commands before it did.
  - Each item must be the match set's, at the version named, on the same side, and not reopened by a correction this run; the group must be live and in a state the kind takes, and named whole. Otherwise the command is refused with the reason, nothing of it is applied, and the commands after it still apply.
  - What each kind does:

    | Kind | The group | Its items |
    |---|---|---|
    | confirm | `pending` becomes `confirmed` | matched for good |
    | reject | `pending` becomes `rejected` | `held` |
    | unmatch | `active` or `confirmed` becomes `unmatched` | `held` |
    | match by hand | a new `manual` group, `confirmed`, with its currency and difference | matched |
    | hold | none | `held` |
    | release | none | back to the pool: the same run may match them |

  - **`held` is a new item status.** A held item stays out of the waterfall until a person matches or releases it, or its source corrects it (its next version goes back to the waterfall) or deletes it. So the waterfall never makes again a match a person rejected or unmatched.
  - A manual group's id hashes its command, so a retry writes the same rows; replaying an applied command refuses it, since its items have moved.
  - The job's result line names each command's outcome (`command_outcomes`), and the run's metrics count them (`commands.applied`, `commands.refused`).
- **The lake's trail names the command** (migration V013). `match.groups.command_id` is the command that made a group or last changed its status; `match.item_state_log.command_id` is the command behind a move (null for the run's own moves). The read path reads both, so an item's history shows which moves a person made, and the app's record says who asked, who approved, and why.
- **A match by hand is held to the match set's own limits** (`manual_match` in its specification):
  - the largest difference it may leave, in minor units (0 by default);
  - whether its items are in one currency (by default);
  - whether a second person approves every match by hand, or only those that leave a difference (the default).

  Its difference is figured as an automatic group's: the first side's total less the others', each as an absolute amount; within one side, what its amounts net to.
- **Separation of duties.**
  - `matching.command` (match preparers and controllers) makes commands.
  - `matching.approve` (match approvers and controllers) approves or declines one that waits: a match by hand that leaves a difference or spans currencies, every one where the match set says so, and unmatching a confirmed group (a group matched by hand is confirmed). Never the person who asked: the app refuses it (409), and the table holds it too.
  - The person who asked may cancel a command until a run takes it.
- **Audit and evidence.**
  - Audit events: `matching.command`; `matching.command.approve`, `.decline` and `.cancel`; and `matching.command.applied` or `.refused` by `system:matching` when the run settles.
  - A period's evidence pack has the entity's commands made in its window (`matching_commands.csv`).
- **The API:**
  - `POST /matching/sets/{id}/commands`;
  - `GET /matching/commands?entity_id=&match_set_id=&status=&mine=`, a page at a time;
  - `GET /matching/commands/{id}`;
  - `POST /matching/commands/{id}:approve`, `:decline` and `:cancel`.

  Each POST is idempotent, and the lists cover the caller's entities.
- **On screen:**
  - Suggestions and matches have their commands on each row and on the group's page.
  - Open and held items can be picked across pages, with the difference a match by hand would leave and the match set's limits, then matched by hand, held or released.
  - The Commands tab shows those waiting and those done, with approve, decline and cancel.
  - The approvals page lists the commands waiting for a second person in the entity.
  - The builder sets the limits for matching by hand.

## Consequences

- A person's command takes effect when the next run applies it, which it starts. Until then, the results show the state before it, and the command shows as waiting.
- The run is still the only writer of the lake, and fencing still holds it to its lease.
- A command can be refused by its run though the app accepted it: the state changed in between. The command records why, and the person asks again on what they see now.
- Reason codes are free slugs here. 15b-3 makes them configuration (each with its label and the kinds it applies to), with comments and exceptions.

## Changes from the plan

1. **A rejected group's status is `rejected`,** not superseded: the statuses already had it.
2. **Hold and release are any person's with `matching.command`,** without a second person: they change no match.
3. **A run that failed gives its commands back to the queue,** and they wait for the next run rather than start one, so a run refused for its configuration can't start runs without end.
4. **The app checks a command when it is made,** against the read path, as well as the run when it applies it: a person learns at once of what changed, rather than a run later.
5. **`second_person` has two values,** not three: a match by hand that leaves a difference always waits for a second person, which `never` would have allowed.
