# Stage 15a summary: matching runs, with the stand-in job

## What this part delivers

The first part of Stage 15, Transaction Matching ([stage-15-plan.md](stage-15-plan.md)). Match sets stop being configuration that nothing runs: a match preparer or a controller runs one for an entity, and the run's decisions land in the matching tables, with its totals kept in the app ([ADR-0031](../adr/0031-matching-runs.md)).

- **A stand-in job, `match_ref`,** runs one match set's active version for one entity with the reference matcher, continued from what earlier runs left. A first run of every template on `tiny`, for each entity it covers, decides exactly what the reference matcher decides: the same groups, statuses and digest.
- **Runs continue from the state.**
  - Matched items stay matched. New items, open ones, those in transit and pending suggestions go through the pass rules again.
  - So a suggestion nobody has confirmed never decides an automatic match. A suggestion made again keeps its group, and one an automatic rule now takes, or that isn't made again, is superseded.
  - A rerun of the same inputs writes nothing.
- **Source corrections are applied.**
  - A changed row gets the next item version, and breaks the group that held it. The group's items are matched again.
  - A row gone from its source, or out of the match set's scope, is voided, and its partners reopen. A row put back is restored.
  - Every move is in the item's state log, with its reason.
- **Safe to retry and to crash.**
  - The run's first attempt pins the Delta version of every table it reads, so a retry decides the same rows.
  - The job commits the items last: they are the run's commit point.
  - Every MERGE is keyed on deterministic ids, so a crash part way is completed by the retry, and nothing is written twice.
  - A run that never committed its items leaves groups no item points at, and the next run supersedes them.
- **One writer per match set and entity,** by the lease `match:<match set>.<entity>`, the writer fence, and one run in progress at a time.
- **The app:**
  - `POST /api/v1/matching/runs` starts a run, snapshotting the match set's and its data sources' active versions;
  - `GET /api/v1/matching/runs` lists runs, a page at a time, and `GET /api/v1/matching/runs/{run_id}` reads one;
  - a scheduler task settles finished runs with their totals: items, matched, suggested, in transit, open, groups made, kept, superseded and broken, each rule's counts, the rows written, and the digest;
  - two new actions: `matching.run` (match preparers and controllers) and `matching.read` (those, match approvers and auditors);
  - audit events for starting and settling a run, and the runs in the period's evidence pack.
- **Everywhere the journaling stand-in runs:**
  - on the stack (the jobs emulator's job 1008);
  - in the Databricks bundle, with the Lakebase parameters its snapshot needs;
  - in both installers' list of the app's jobs.
- **Contracts:**
  - the matching tables, and `ops.run_metrics`, name the keys their MERGEs use;
  - they are in the logical table registry;
  - migration 0021 adds `matching_runs`, and lets the jobs' read-only role see the snapshots of matching runs in progress.

## Changes from the plan

ADR-0031 lists them: suggestions are worked out again each run, the items are committed last, the inputs are pinned for the run, and corrections are applied rather than refused.

## Results

- **The plan in pure Python** (`engine/tests/reference/test_match_run.py`, 56 tests): every template and entity's first run equals the reference matcher, and every rerun writes nothing. A correction, voids, a restore, suggestions kept and superseded, orphans, timing and the refusals each have a test. The whole reference suite passes, 158 tests.
- **The job on a local lake** (`engine/tests/spark/test_match_reference.py`): its Delta rows equal the plan and a rerun commits nothing. A correction made in Delta is matched again. A run that dies before its items is completed by its retry, which doesn't see a payout added to the landing table after the first attempt pinned its inputs. Refusals and a fenced writer commit no items.
- **The app** (`services/app/tests/test_matching.py`, 5 tests), and the suites the change touches: the authorization matrix, every write replayed by its idempotency key, the migrations' privileges, the evidence pack, the bundle, the routes. 41 tests, all passing.
- **On the stack** (`tests/e2e/test_20_matching.py`): a match set authored, approved, activated and run through the coordinator and the jobs emulator, its digest the plan's on the same rows, and a rerun writing nothing. It runs with gate 15a.
- Static checks clean: ruff, the formatting check, the Spark-API bans, the schema, test-vector and OpenAPI drift checks, mypy on every package, and the UI's type check on the regenerated API types.

Gate 15a (`make gate-15a`) is defined: every 14c step as regression, and 15a's criteria. It runs on a fresh stack after gates 14a to 14c, with the end-to-end test above its first run on the stack.

## Needs your decision

1. **The stand-in** (the plan's question): matching runs the reference matcher as a job on sample volumes until the Spark rule compiler exists. Its decisions are the reference matcher's; its speed is a pure-Python job's. Built this way, as journaling was in 8a.
2. **D19,** the book of record for matched items' write-offs and adjustments, keeps its default (the ERP) unless you say otherwise.
