# Stage 15b-2 summary: people's commands on matching results

## What this part delivers

The second part of 15b, the people's commands ([stage-15-plan.md](stage-15-plan.md), "15b decisions"; [ADR-0034](../adr/0034-matching-commands.md)). People now act on a match set's results, as they do in BlackLine. The match set's next run applies what they ask, after checking it still holds.

- **Confirm or reject a suggestion.** Confirmed, its items stay matched for good. Rejected, its items are held for a person, so no run suggests them again until someone releases them.
- **Unmatch a match:** the group ends, and its items are held, so the waterfall doesn't make the same match again.
- **Match by hand:** open or held items, two or more, become one group matched by hand, with its currency and the difference it leaves.
  - The match set sets its own limits: the largest difference (0 by default), whether the items are in one currency, and whether every match by hand needs a second person or only those that leave a difference.
  - The builder edits them, and the match set's page shows them.
- **Hold and release items:** held, they are set aside from automatic matching; released, the next run may match them.
- **A second person** approves or declines a match by hand that leaves a difference, and unmatching a confirmed group. It is never the person who asked. Approvers find them on the approvals page, and on the match set's Commands tab.
- **Each command names the items as the person saw them,** with their versions.
  - The app checks it against the results when it is made. The run checks again before it applies it: anything that changed since refuses the whole command, with the reason.
  - A command ready to apply starts a run of its match set and entity, or waits for the one in progress. When that run settles, the next one starts.
  - The commands' outcomes are recorded and audited, and the lake's moves and groups name the command behind them. A period's evidence pack has the commands.
- **On screen:**
  - suggestions and matches have their commands on each row and on the group's page;
  - open and held items can be picked across pages, with the difference a match by hand would leave;
  - the Commands tab shows those waiting and those done.

## How it was checked

- **The stand-in's plan:**
  - Each command does what it says. Commands apply in order, each seeing the ones before it.
  - A command on anything that changed since is refused whole, and the others still apply.
  - Held items keep their hold until a correction or a deletion moves them.
  - A match by hand keeps to the match set's difference and currency.
  - A retry writes the same rows, and replayed commands are refused.
- **The job on Delta:** the snapshot's commands are applied first, the group and its moves name the command, each outcome is in the result line and the run's metrics, and the next run keeps the hold. Migration V013 adds the columns, and every table matches its contract.
- **The app:**
  - A command is checked against the results as they are now (versions, states, whole groups, the match set's limits, open commands).
  - Maker-checker with separation of duties holds, the person who asked may cancel, and runs start and settle with the commands' outcomes. A failed run gives its commands back.
  - Every new POST replays byte for byte, and the authorization matrix covers the six new routes, through groups too.
- **On the stack:** two matches unmatched and their items held; matches by hand across them, one approved by a controller and one declined; each applied by the next run and read back, with the moves naming their commands; a rerun writes nothing.
- **In the browser, with axe:** one suggestion confirmed and two rejected; a match by hand and an unmatch, both approved by a second person on the approvals page; each applied by the next run and read back.
- **The threat model** has T53 to T55: self-approval, commands on changed items, and command floods.

## Changes from the plan

ADR-0034 lists them:

- A rejected group is `rejected`.
- Hold and release need no second person.
- A failed run's commands wait for the next run rather than start one.
- The app checks commands when they are made, as the run does when it applies them.
- `second_person` has no `never`.

## Packages

None new.
