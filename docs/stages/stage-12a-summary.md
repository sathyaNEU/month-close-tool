# Stage 12a summary: one install for 10,000 people

## What this part delivers

The first part of Stage 12 ([stage-12-plan.md](stage-12-plan.md), "12a decisions" and "Gate 12a"). A read of the code for one install serving 10,000 people found six things that would not hold; each is fixed here, and a load test measures the result.

- **Capacity with backpressure.**
  - The database pool's size, overflow and wait are settings. A request that can't get a connection within its wait (2 s) is a 503 with Retry-After, never a 500 after SQLAlchemy's 30 s.
  - A busy or unreachable read path answers a 503 with Retry-After wherever it is called from. The vault and calendar lookups had no mapping of their own, so they were 500s.
  - The SQL warehouse waits at most its slot wait for a slot, and its SDK retries stop at the query's budget instead of 300 s.
  - The handlers' thread pool is a setting.
- **Sizing at install.** `databricks_install.py plan|apply` take Lakebase's autoscaling range, the app's size and instance count (Databricks Apps run up to 5), and the app's capacity settings. A size whose app instances could open more connections than Lakebase accepts at that range is refused before anything is made. The limits are Databricks' documented ones: 0.5 to 64 CU, at most 16 CU wide, and the connections of the smaller of the range's top and 8 times its bottom. The dev workspace keeps its small defaults.
- **Indexes** (migrations 0015 and 0018): every hot query an index can serve, built `CONCURRENTLY`, each held by a test that the planner uses it.
  - The lists: journals, batches, the inbox, delegations, audit events, runs, and an access review's items.
  - The scheduler's reads: what waits for approval, who holds a role in an entity, the close tasks that are due, unfinished runs.
  - The purges' searches.
- **The scheduler's work grows with what is due, not with history.**
  - Reminders resolve each entity's approvers once per tick, and write only the latest due reminder (after a gap, one, not a burst). A tick's notifications are written in one statement: one waiting journal or five take the same statements.
  - Recurring journals find the periods still missing their journal in one query. They look a rate up, which is a read-path query, only when a journal can be made; before, every past period of every auto-approved foreign-currency journal asked for its rate every minute.
- **The purges finish.** Each runs batch after batch, a transaction each, until done or out of its time budget:
  - expired idempotency keys;
  - outbox events delivered a week ago, and their receipts (the outbox used to grow forever);
  - reminders read 90 days ago or written a year ago. These go through `purge_notifications` (migration 0016), as the app still may not delete a notification itself. A skipped recurring journal's notice is evidence for the period's export, and stays.
- **The audit chain is appended by one database function** (migration 0017). Every audited commit shares one lock, the chain's head, until it commits. The app used to read the head, read the time, hash in Python, insert and move the head: five round trips under that lock. `audit_append` does it in one statement with Postgres's own SHA-256. The app sends each record's RFC 8785 JSON in three pieces around the time and the position, which only the head gives. The verifier still recomputes every hash in Python, and a test holds the pieces to the verifier's record. The function runs as its owner, and the app may no longer insert events or move the head: the chain grows only through it.
- **Lists paged end to end.** Every list that grows with people or time takes a cursor, bound to its list and its caller, and the route inventory holds the rule: a list is paged, or says why it stays small.
  - Users and role assignments are found on the server by a part of an id or a name, a role or a scope.
  - An access review's items page, with the undecided ones on their own. A review lists every assignment in its scopes, tens of thousands in an install of 10,000 people.
  - Notifications, delegations, runs, erasures and periods page too.
  - In the UI: the approvals inbox pages instead of stopping at 500. Home's tiles ask `/journal-counts` instead of loading 500 journals to count them. The access page searches as typing pauses. The pages read their chosen entity's periods, not every entity's.
- **The load test** (`tools/load_test.py`, `make load-test`): one install's close for 10,000 people, run from beside the app on the stack's network with the identity headers the Apps proxy sets.
  - It grants the people their roles through the API.
  - It drives a close's mix from many clients: reads, drafts, submissions and approvals.
  - It reports each operation's percentiles, every 503 and whether it carried Retry-After, the audit chain verified afterwards, and Postgres's busiest statements (pg_stat_statements, preloaded on the stack's Postgres).

## Results

The gate's report, [stage-12a-report.md](stage-12a-report.md), is the record once it has run. Before it:

| Check | Result |
|---|---|
| App tests | 376 passed, 1 expected failure (the recomputed chain ADR-0014 accepts): the indexes on the planner (33: 32 hot queries, and who holds a role), backpressure (5), housekeeping (3), paging (9, the read path's included), the statements per tick, the audit function's pieces and its one statement, the route inventory's paging rule |
| Platform tests | 107 passed: the warehouse's slot wait |
| Unit tests | sizing at install (26), the load test's arithmetic (3) |
| UI | type check, lint, the pager (4) and 41 earlier unit tests; the bundle within its budget |
| Load test on the stack, the baseline | 10,000 people at the close's peak (one operation each two minutes per person, 83 a second: about 105 requests a second), 48 clients, 180 s: no server error, no 503, every operation's p95 from 27 ms (who am I) to 150 ms (a submission); the audit chain verified after it (16,146 events) |
| The same, run again against the budget | within it (each p95 about 10% under the baseline's); the chain verified (20,307 events) |
| Browser suite on the stack (after the load test) | 58 passed, 2 skipped; 2 failed, then passed once their tests were fixed (below), with the access-review test that a rerun on the same stack exposed: 10 of 10 |
| One instance's capacity (unpaced, the same 48 clients) | about 135 to 150 requests a second for this mix before queueing dominates; a draft's median then 650 ms, most of it waiting for the entity's journal-number counter |

The budget (`tools/load_budget.json`) is 2.5 times each operation's baseline p95: the gate's runs are held to it.

**What the load test found and fixed.**

- **Granting 10,000 roles as one administrator** ran into the per-person write limit (Stage 11b), as it should. The load test seeds through SQL as the migrator; its API path waits out the 429s.
- **A journal's number took the counter row's lock twice,** in an insert that did nothing and then an update, each queued behind every other draft of the entity. It is one statement now.
- **The audit chain's head no longer limits writes:** `audit_append` takes 1 ms at the mean under the load, where the head's lock had cost a busy commit 26 ms of waiting before. The chain stays one chain, as decided.

**Three browser tests that relied on timing,** none of them 12a's, fixed while checking its screens:

- Introducing a colleague (so the people directory knows their name) loaded Home and signed someone else in at once, before Home asked the app who they were. It passed by timing. Now it waits for Home to greet them.
- The erasure test waited up to 240 s for the erase job inside Playwright's 60 s test timeout. It has 300 s now.
- The access-review test decided whether to open a review before the list of reviews had loaded. It waits for the list.

**What stays.** A journal's number is still taken when it is created and held until the transaction commits, so an entity's drafts take turns at it. That keeps the numbers gapless; the API's create answer and the audit record carry the number. Unsaturated, a draft holds it for milliseconds: hundreds of drafts a second per entity. A saturated instance holds it longer, so the lever is instances: the installer's `--app-instances`.

## Needs your decision

1. **The production sizing:** Lakebase's range, the app's size and instance count, and whether its pools should differ from the defaults (10 connections and 10 more at a peak, per instance). The installer takes them as options and refuses a size that doesn't fit; the numbers are a cost choice.
2. **The retention of reminders:** 90 days after they are read, a year if never read. Skipped recurring journals' notices stay, as evidence.
