# Stage 10c summary: the read path on a SQL warehouse

## What this part delivers

The third part of Stage 10 ([stage-10-plan.md](stage-10-plan.md), "10c decisions" and "Gate 10c"): the app reads the catalog on Databricks, through a SQL warehouse, held to the reference evaluator on the dev workspace. The decisions are in [ADR-0021](../adr/0021-the-app-and-lakebase-on-databricks.md)'s "Stage 10c" section.

- **A warehouse backend for the query engine** (`close_platform.query.warehouse`). It runs the plans the engine resolves, as the SQL the renderer writes, through the Databricks SDK's Statement Execution API.
  - Every caller value goes as a typed parameter, never as text.
  - Rows are typed by the result's own schema, read in chunks.
  - Each failure becomes the read path's own: a timeout the warehouse enforces is a 504, a busy or starting warehouse a 503.
- **Rates and calendars** through the same warehouse. The rate keys travel as one JSON parameter.
- **The app picks its read path** from its settings: a SQL warehouse on Databricks, Spark Connect locally.
- **What the app may read** is in its resources: the warehouse, the cursor key, and `SELECT` on each of the eight tables it serves. It can write nothing in the catalog.
- **`databricks_dev.py read-path`** sets all of this up, redeploys behind `/readyz` (which now checks the warehouse), and stops the app again. `engine` keeps the read path when it redeploys, and 10a's `deploy` refuses an app that runs the engine's jobs.
- **The workspace check** (`libs/platform/tests/test_workspace_read_path.py`, run by the gate with `CLOSE_WORKSPACE_CHECK=1`).

## Results

The gate's report, [stage-10c-report.md](stage-10c-report.md), is the record once it has run. Before it, on the dev workspace:

| Check | Result |
|---|---|
| 300 generated specs on the warehouse | every one returned exactly what the reference evaluator returned (68 s, four statements at a time) |
| The caller's entities | no spec returned a row outside them; GB01, in the table and granted to nobody, never appeared |
| Rates | the latest rate of each key asked for, as over `ref.fx_rates` read whole: up to 400 keys the table has, and 50 days before its first with none |
| Calendars | each entity's days, as over `ref.entities` and `ref.calendars` read whole |
| The app's grants | `SELECT` on each table it serves, nothing it could write with, nothing on a table it doesn't serve |
| A cold warehouse | the first three statements from a stopped warehouse took 19.5 s together |
| Compute | the warehouse and the app stopped again |

Locally: 10 tests of the warehouse module against a stand-in for the API, 1 app test of the read path's settings, 2 tools tests of the deploy's `app.yaml` and resources.

## Found and fixed while building

1. **`LIMIT` takes only an `INT`.** The differential test's first run found it on the warehouse: the page size went as a `BIGINT`, and the warehouse refused the statement. An integer that fits in 32 bits now goes as an `INT`, and a larger one as a `BIGINT`. A `BIGINT` column compares the same with either, and the local test now checks that the page size is an `INT`.
2. **10a's `deploy` would have undone 10b.** It restages the app without its jobs and resets the migration job without the jobs' reader role. It now refuses an app that runs the engine's jobs; `engine` redeploys such an app.

## Needs your decision

1. **Nothing blocks 10d** (installing: a first-start bootstrap, packaging, CI/CD and a second workspace).
2. **Still open from 10a:** what `X-Forwarded-User` looks like on the dev workspace (`/api/v1/whoami` in your browser), whenever convenient.
