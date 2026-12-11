# Stage 17d-3 summary: daily reconciliations

## What this part delivers

The third of Stage 17's fourth part ([stage-17-plan.md](stage-17-plan.md), "17d-3" as detailed on 2026-12-10). [ADR-0047](../adr/0047-reconciliation-groups-daily-quantities-builder.md) records it.

- **A reconciliation for each business day.** A bank profile, or one a match set supports, can be daily. Its month's reconciliation comes with a day for each business day of the entity's calendar, and each day has its own balances.
- **A day's GL balance** is read from the ledger's detail: the lines behind the GL's summary, and the posted journals' lines, by the day they are dated. Late lines for an earlier month count from the period's first day.
  - A day's balance is recorded only when the detail adds up to the GL. If a journaling run is caught half-written, the days keep their last balances and the history says why.
- **A day's supporting balance:**
  - for a bank reconciliation, the statement's balance for the day, entered when the day is explained;
  - for a match set's, the items still open at the end of the day, all days from a few reads.
- **Days done by the rule or by a person.**
  - **The matched rule certifies a day** when the match set has run since, the difference is within the allowance, and nothing open is too old.
  - **The preparer explains the others,** once their balances were read after the day ended.
  - If a day's balances move later, it opens again.
- **The month waits for its days:** it can't be prepared, and its rule can't certify it, while a day is open.
- **On screen:**
  - the reconciliation's page lists its days, with their balances, the difference and the state, and explains an open one;
  - the list shows how many days are done;
  - the profiles builder offers the daily frequency.
- **In the evidence pack:** each day, with how it was done.
- **The sample is unchanged;** the stack and browser tests add their own daily profile.
- Gate 17d3.

## How it was checked

- **The contract:** daily only for bank or match-set profiles; the day-end and open-each-day sums; the rule's wording for a day.
- **The read path:** the new table's columns, and grouping by a filtered nullable date. Spark, the warehouse's SQL and the reference agree.
- **The app** (7 new tests):
  - days from the calendar, and refusals without one;
  - a day's GL balance from the detail, prior-period lines included, and a read that doesn't add up left out;
  - a match set's days certified by the rule, and left open for a late run, a stale item or a difference;
  - a bank day explained with its statement's balance;
  - the month waiting, and a moved day opened again;
  - each day in the evidence pack.
  - The new route is in the access matrix and the idempotency replay.
- **The UI** (4 new Vitest tests, 185 in all): each day's state, the days counted, and an open day explained.
- **The stack:** a daily reconciliation's days read through Spark from the stack's ledger and a match set.
- **The browser** (with axe): a daily bank reconciliation's balances read, and a day explained with the statement's balance.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
