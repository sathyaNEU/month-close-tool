# Stage 16e-3 summary: the definition builder, the period in words, and the definitions

## What this part delivers

The last of 16e's three parts ([stage-16-plan.md](stage-16-plan.md), "16e decisions" as detailed on 2026-12-10). [ADR-0044](../adr/0044-journaling-builders.md) records it in "The definition builder, the period in words, and the definitions (16e-3)". With it, 16e is complete, and so is Stage 16's plan.

- **Automated journal definitions are built on screen.** Administration's pages for a definition (new, next version, edit) open a builder, with the JSON on its own tab:
  - its name, the event types it journals, picked from the live ones, and a condition on the event;
  - its lines, starting with a debit and a credit. Each line's account comes from the chart, or from an account mapping that asks for one value for each of its keys, labelled with what the key means;
  - each line's amount, when it is written, its dimensions (those its account needs are marked), and its description;
  - each expression offers the fields that every chosen event type has.

  Anything missing or not live is pointed out beside it as it is typed.
- **Each definition says which period it books in,** in the builder and on its page. Each event type it covers books in the month of its source's accounting date. When that month takes no more automated entries (soft-closed, closed or locked), the journal books in the first open period after it, as a prior-period adjustment that keeps its own period.
- **Its lines in words** beside that: "Credit 2430 Payment provider fees payable with amount_fee", or the account a mapping finds.
- **A Journaling definitions page** under Journals:
  - the definitions, event types and account mappings, each with its status, what it uses, and how many definitions use it;
  - links to each one's page, and for authors, buttons to start a new one.
- Gate 16e3, a stack test and a browser test with axe.

## How it was checked

- **The UI** (Vitest; 152 tests in all): `definitions.render.test.tsx` (3 tests):
  - the sample fee definition is laid out with its mapped lines and keys, said in words, and written back unchanged;
  - a new definition starts with two lines and points out what's missing. Its first line can take its account from a mapping, and a third line can be added;
  - the Definitions page lists the 16 sample definitions, and counts the definitions that use an event type (ORDER_REFUND: 4) and a mapping (the PSP receivable: 8).
- **On the stack** (`test_24_journaling_definitions.py`):
  - a definition in the builder's JSON, for UK01's card payments, is approved and activated;
  - UK01 is journaled with it. The subledger holds its lines: debits on the mapping's account, credits on 2020, balanced, none in suspense;
  - it is then retired again.

  The same definition was first run through the reference engine on the generator's tiny data, giving 14 lines that balance. It runs on the stack at the next fresh-stack gate run.
- **In the browser** (`journaling.spec.ts`, with axe):
  - alice builds a fee definition with one line from a mapping and one from the chart;
  - the builder says which months it books in, and she saves it as a draft;
  - its page says the same, and it is listed on the Journaling definitions page.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
