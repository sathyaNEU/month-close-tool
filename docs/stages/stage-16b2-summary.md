# Stage 16b-2 summary: running journal rules

## What this part delivers

The second of 16b's three parts ([stage-16-plan.md](stage-16-plan.md), "16b decisions" as detailed on 2026-12-10; [ADR-0041](../adr/0041-journal-rules.md)). 16b-1 made the journal rule configuration. 16b-2 runs it and makes its journals. 16b-3 puts rules and their runs on screen.

- **A run is queued, and the scheduler runs it.**
  - A journal preparer in the rule's entity queues one for a period. Asking again while one waits answers the one waiting.
  - A matching run that settles queues one for each active rule that reads its match set, for the entity's first open period.
  - The scheduler runs queued runs oldest first. A run left running by an instance that stopped is failed after an hour.
- **What a run reads:**
  - for a match set's differences, the matched groups whose two sides differ, each dated the day its match cleared;
  - for open items, the side's items still open more than the rule's days, up to its cap per currency;
  - for a reconciliation's adjustments, the period's adjustments that no journal books.

  Matching results are read through the read path at one version, as reconciliations read them. What is dated after the period waits for a later run. What a live journal already books is passed over.
- **What a run makes:** one journal per source, as the rule's owner, from the rule's template and lines. Each is linked to what it books: a group, an item or an adjustment.
  - **Posting directly:** where the rule says so and the approval matrix allows it, within its cap, the journal is approved by the bypass. Otherwise it goes for review.
  - **Refused:** a journal whose submission is refused stays a draft with its owner, and the run says why.
  - **Skipped:** a source the checks refuse is skipped, with why, and so is everything while the owner can't prepare journals in the entity.
- **Periods:** a journal whose date falls in a period that no longer takes entries books on the first day of the first open period after it, as a prior-period adjustment. It says which period it belongs to.
- **The record:**
  - each run: who or what asked, the rule's version, the versions read, what it read, made and skipped, and why;
  - runs can't be deleted;
  - a run is audited when a person queues it and when it finishes;
  - the period's evidence pack carries its runs, and the links between matched groups and the journals that book them.
- **The API:**
  - `POST /api/v1/journal-rules/{rule_id}/runs` queues a run;
  - `GET /api/v1/journal-rules/{rule_id}/runs` lists a rule's runs;
  - `GET /api/v1/journal-rule-runs/{run_id}` reads one;
  - journals show their rule, its version and the period a prior-period adjustment belongs to.

## How it was checked

- **A match set's differences:**
  - Of seven groups, the two matched with a difference in September are booked, posted directly. One cleared in August, which is closed: it books on 1 September as an August adjustment.
  - A suggestion, a group with no difference, a group in several currencies and another entity's are left alone.
  - A second run books nothing. October's run books the group that cleared in October.
- **Open items:**
  - The one item old enough and under the cap is booked for review, as a prior-period adjustment.
  - An item over the cap and one too recent are left.
  - An item in a currency the template doesn't take is skipped, with the template's reason.
  - A cancelled journal lets its item go, and the next run books it again.
- **Adjustments:**
  - A reconciliation's two adjustments are booked at its period's end and linked; its timing item is not.
  - An adjustment big enough to need a document is drafted, and the run says why. The next run books nothing new.
- **Limits:** with the limit set to one, a run books one and says more wait; the next books the other.
- **The owner:** with the owner's role revoked, a run makes nothing and says why for each source.
- **Queueing:**
  - An auditor can't queue a run, and someone with no role in the entity, or asking for an unknown rule, is told it isn't there.
  - One run waits at a time.
  - A settled matching run queues the rule that reads its match set.
  - The scheduler runs both. A run stuck for two hours is failed with "queue it again".
- **Everywhere else:**
  - every POST replays, a queued run included;
  - the authorization matrix covers the three routes in their entity;
  - migration 0029 goes down and up again;
  - the app can't delete a run or change a link;
  - the evidence pack holds the new files.
- **A flaw found and fixed:** a name in the run's code hid the function that explains a refusal. The first journal whose submission was refused would have stopped its run. The refused-submission test now covers it.
- **The threat model** has T75 (a run used to make journals no one could make by hand, or that no one answers for), T76 (a source booked twice, or into a closed period) and T77 (a run without bound, or one that never finishes).

## Changes from the plan

ADR-0041's list for 16b as a whole:
- a rejected journal releases nothing;
- rules after a matching run are queued runs, as a person's are, instead of a separate due list (16b-2);
- journals gain `original_period`, in migration 0029, not 0028 (16b-2);
- an open-items rule may cap its amounts.

## Needs your decision

Nothing new.

## Packages

None new.
