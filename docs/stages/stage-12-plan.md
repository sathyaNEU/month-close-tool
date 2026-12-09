# Stage 12 plan: scale, parallel run and cutover

The roadmap's Stage 12 asks for production-volume performance and cost tuning; BlackLine's configuration harvested and imported, with BlackLine's field names as aliases on our configuration models; history extraction; a parallel run against BlackLine for two or more closes, with a variance report; and UAT, the audit walkthrough, go-live and hypercare. These decisions were approved automatically, as you asked for plans.

Only the first needs nothing from you. The rest need BlackLine's exports, real data and the people who will use the platform, so they stay planned until those arrive.

## Three parts

- **12a, one install for 10,000 users** (`make gate-12a`), built now: a load test on the local stack, and the fixes it calls for.
- **12b, BlackLine in** (waits for your BlackLine exports): the configuration harvest and import, BlackLine field-name aliases, and history extraction.
- **12c, the parallel run and cutover** (waits for real data and people): two closes run beside BlackLine with a variance report, then UAT, the audit walkthrough, go-live and hypercare.

## What 12a starts from

A read of the code for one install serving 10,000 users found these, most important first:

1. **A small, fixed capacity per app instance, and no backpressure.**
   - One process with 40 worker threads.
   - Ten database connections. A request that waits 30 s for one ends in a 500.
   - Four read-path slots. On Databricks, the SDK retries a throttled warehouse for up to 300 s while holding the slot.
   - Lakebase is fixed at 1 CU, and the deployment sets none of these.
2. **Every audited commit takes one global lock,** the audit chain's head, at commit time. A bulk operation holds it while it inserts all its events, and a commit that waits 5 s fails.
3. **Scheduler work that grows with history, every minute:**
   - the approval reminders scan all journals, and resolve the approvers again for each journal;
   - they record an insert for every reminder ever due;
   - close reminders and the reconcile tasks scan their tables on every tick.
4. **Missing indexes on hot paths:**
   - the journal list's order;
   - attachments by journal;
   - delegations;
   - batches by entity;
   - the notification inbox's order;
   - audit events by actor or action, and by entity in the evidence pack;
   - running runs and attempts.
5. **The idempotency table only grows.** The hourly purge finds expired rows with a full scan, and deletes at most 10,000 per hour.
6. **Lists that grow with users or time come unpaged, and the UI loads them whole:**
   - users, role assignments, access-review items, delegations and periods;
   - Home fetches 1,000 journals to show two counts;
   - approvals stop at 500.

## 12a decisions

1. **Measure first, on the local stack.** `tools/load_test.py`:
   - seeds 10,000 users with roles across the entities;
   - drives a close's mix from many concurrent clients inside the stack's network, sending identity headers as the Apps proxy does. Reads: who am I, Home, journal lists, approvals, notifications and the GL. Writes: drafts, submissions and approvals;
   - reports latency percentiles, throughput, errors, and Postgres's busiest statements.

   A laptop is not Lakebase, so the gate holds error rates, and holds latency against a budget set from the first baseline, not against a production figure.
2. **Capacity with backpressure.**
   - The database pool's size, overflow and wait become settings. A request that can't get a connection within its wait (2 s) gets a 503 with Retry-After, as a busy lock does, never a 500.
   - The read path waits at most 2 s for a slot. On Databricks, the warehouse client's retries stop at the query timeout.
   - The worker threads become a setting.
   - The installer takes Lakebase's autoscaling range and the app's settings as install options. The dev workspace keeps its small defaults.
3. **Indexes and query shapes** (migration 0015), each held by a test that the planner can use it:
   - `journals (entity_id, number DESC)`, and partial indexes for journals and batches pending approval;
   - `attachments (journal_id)`, `delegations (delegator)` and `(delegate)`, and `journal_batches (entity_id, created_at)`;
   - `notifications (user_id, read_at IS NOT NULL, created_at DESC)`;
   - `audit_events (actor, seq)` and `(action, seq)`. The evidence pack finds an entity's events with `entity_ids @> ARRAY[...]`, which the GIN index serves;
   - `role_assignments (scope, role) WHERE revoked_at IS NULL`, for who holds a role in an entity;
   - partial indexes for unfinished runs, attempts and close tasks, and an outbox claim that matches its index;
   - `idempotency_keys (expires_at)`.
4. **Scheduler work bounded by what is due.**
   - Reminders read only journals pending approval, resolve each entity's approvers once per tick, and record only the latest due reminder.
   - The purges loop in batches until done: expired idempotency keys, delivered outbox rows, and read notifications past a retention.
5. **Lists paged end to end.**
   - Cursors for users, role assignments, access-review items, delegations and notifications. Periods are read per entity.
   - Home asks for counts. Approvals page. The access page searches on the server.
6. **The audit chain stays one chain,** so its verification and the evidence pack stay as they are. Its lock is held for one statement: a database function hashes and appends a transaction's events with Postgres's own SHA-256, in one round trip instead of five. If the load test still shows commits waiting for the head, the chain is sharded by entity, with an ADR first.

## Gate 12a

Every Stage 11d criterion runs as regression, and:

1. **The load test at 10,000 users:** no 500s, every 503 carries Retry-After, and the percentiles are within the budget set from the first baseline.
2. **Each new index serves its query,** shown by the planner on seeded volumes.
3. **Backpressure:** an exhausted pool, and a busy read path, each answer a 503 with Retry-After within their wait.
4. **The scheduler's work grows with what is due, not with history,** and the purges finish.
5. **Every list is paged or bounded by its parent,** and the UI pages them. This is shown by the route inventory and the browser suite.
6. **The audit chain verifies after the load test,** and the chain function's hashes equal the Python verifier's.

## 12a as built

Built as decided, with these details settled on the way ([stage-12a-summary.md](stage-12a-summary.md)):

- **Four migrations.** 0015 has the hot queries' indexes. 0016 has the purges' indexes and `purge_notifications`, whose retentions are fixed in the function, so the app can't widen them. 0017 has `audit_append`. 0018 has the paged lists' indexes.
- **The chain's function runs as its owner,** and the app lost its right to insert events or move the head. The Lakebase setup's check says so: "app role appends to the audit log only through audit_append".
- **The reminders write only the latest due one,** so a tick that comes late sends one reminder, not a burst.
- **The recurring journals' rate lookup** was found asking the read path for every past period every minute. It now asks only for a journal that can be made.
- **The load test runs in a container of the app's image** on the stack's network: the dev proxy knows six people, and the Apps proxy would set the identity headers. `pg_stat_statements`, preloaded on the stack's Postgres, gives the busiest statements.
- **Sizing follows Databricks' documented limits:** Lakebase's range and connections per size, and at most 5 app instances by default.
