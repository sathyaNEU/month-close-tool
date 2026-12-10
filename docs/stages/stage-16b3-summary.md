# Stage 16b-3 summary: journal rules on screen

## What this part delivers

The last of 16b's three parts ([stage-16-plan.md](stage-16-plan.md), "16b decisions" as detailed on 2026-12-10; [ADR-0041](../adr/0041-journal-rules.md)). 16b-1 made the journal rule configuration and 16b-2 runs it. 16b-3 puts both on screen.

- **A rule builder** on Administration's configuration pages, beside the JSON, as the template and matrix builders are. It offers:
  - what the rule reads, in its three kinds, with the match sets or reconciliation profiles that cover the rule's entity;
  - for open items, the side, the days and the caps per currency;
  - the template, and each line's account with the dimensions the chart asks of it;
  - the header and line values, the dating and the posting.

  It tells what would be refused before saving. A draft goes through maker-checker like any configuration.
- **Journal rules**, a page under Journal Entry. It lists the entity's active rules in words, each with its latest run. A journal preparer there runs one for an open period with Run now.
- **A rule's page** lists its runs a page at a time: who or what asked, the period, what each read, made and skipped, and why. It refreshes while a run waits or runs, and links to the journals the rule made.
- **A journal made by a rule** says which rule and version made it, with a link to the rule. A prior-period adjustment says which period it belongs to.
- **For the people who prepare and read journals,** who needn't read configuration:
  - `GET /api/v1/journal-rule-summary?entity_id=` gives the entity's active rules with their latest runs;
  - the journals list takes a rule (`rule_id`).

## How it was checked

- **The UI's unit tests:**
  - both published rules read back exactly as the server keeps them;
  - a new rule gets the contract's defaults;
  - changing the source's kind keeps only that kind's fields, and the match set between the two matching kinds;
  - five ways the contract would refuse a rule are told before saving, and a reclass between dimensions is allowed;
  - a rule is said in words, caps in each currency's own units.
- **The app:**
  - the summary lists an entity's three active rules with the latest run of the one that ran, and is refused outside the entity;
  - the journals list filtered to a rule gives exactly its journals;
  - at volume, 20,000 journals with one in a thousand made by a rule, the filter reads the rule's index;
  - the authorization matrix and the route inventory cover the summary.
- **On the stack,** written for the gate:
  - a copy of the bank template whose bank side reads nothing, and a rule writing off its open payouts;
  - settling a matching run queues the rule's run, and the scheduler runs it;
  - a run for October books the rest, each payout once and for review, listed by the rule;
  - a run again books nothing.
- **In the browser with axe,** written for the gate:
  - a rule reading the suspense reconciliation's adjustments, built on screen and taken through maker-checker by two people;
  - run for November with Run now;
  - its run seen through to success on its page;
  - the journal it made says which rule made it.
- **The threat model** has T78: an entity's rules, runs or rule journals read from outside it.

The stack and browser tests run in the next gate run on a fresh stack, with the earlier parts' tests.

## Changes from the plan

- **Two read paths the plan didn't name:**
  - the active rules' summary for journal readers, who needn't read configuration;
  - a rule filter on the journals list.
- **The stack test's rule** reads a match set's open items rather than its differences: the sample data leaves payouts open, so it is certain what each run books.

## Needs your decision

Nothing new.

## Packages

None new. One Tabler icon more (a close mark), from the approved package.
