# Stage 10 plan: the platform on Databricks (dev workspace first)

On 2026-12-07 you said the tool is to become a product any company can install: a Databricks App from Databricks Marketplace that runs in the customer's own workspace, for 10,000+ users. You set up a development workspace, and asked to start building the app in the recommended order. This plan was approved automatically, as you asked for plans.

The roadmap's Stage 10 text still describes Terraform, EKS and Argo CD. ADR-0006 replaced those with a Databricks App, Lakebase and Lakeflow Jobs, and the Marketplace goal now adds one more constraint: everything has to install into a customer's workspace. This plan re-scopes Stage 10 under both.

## What a survey of the workspace and the docs found first

- **The dev workspace** (AWS us-west-2) has Unity Catalog (default catalog `workspace`), one serverless Pro SQL warehouse, and the Apps, Jobs and Lakebase APIs. A hello-world App deployed and ran, and the app got its own service principal.
- **Lakebase Provisioned can no longer be created** (since 2026-03-12), so the platform uses **Lakebase Autoscaling**: a project with branches and databases. Its computes scale to zero when idle. The dev project `close-dev` is set to suspend after 5 idle minutes.
- **An app's database password is an OAuth token.** The app mints it with `w.postgres.generate_database_credential(endpoint=...)`, it lasts 60 minutes, and Postgres checks it only at login. The app learns the endpoint's name from its `app.yaml`. When a Lakebase database is attached to an app, Databricks creates a Postgres role named after the app's service principal and grants it `CONNECT` and `CREATE` on the database.
- **Apps run Python 3.11 when they ship a `requirements.txt`.** Our code needs 3.12. An app that ships `pyproject.toml` and `uv.lock`, and no `requirements.txt`, is installed with `uv` on the Python version it asks for.
- **Serverless job environments 5 and 6 run Python 3.12**, and take wheels from workspace files.
- **Nothing outside the workspace reaches Lakebase.** Postgres traffic from this cloud session is refused (only HTTPS leaves it), and a customer's database won't be reachable from outside their workspace either. So migrations run inside Databricks, as a job.
- **Apps can check health before going live** (`health_check` in `app.yaml`). Our `/readyz` already checks the schema version.

## Four parts, each with its own gate and sign-off

- **10a, the app and its database on a workspace** (`make gate-10a`):
  - Lakebase Autoscaling with the same three roles as locally (migrator, app, ledger reader);
  - OAuth token minting and rotation for the app;
  - a migration job that sets up roles and runs Alembic inside Databricks;
  - the app deployed as a Databricks App on Python 3.12, with a health check;
  - the first platform admin, and identity from the real Apps headers.
- **10b, the engine on serverless jobs and Unity Catalog** (`make gate-10b`):
  - the engine's tables under Unity Catalog names;
  - the smoke, posting and journaling jobs on serverless;
  - the jobs' Lakebase access (ADR-0017's recorded risk);
  - the Jobs API path end to end from the app.
- **10c, the read path on a SQL warehouse** (`make gate-10c`):
  - the QuerySpec SQL renderer against the warehouse, behind the differential test ADR-0005 and ADR-0009 call for;
  - rates and calendars through it.
- **10d, installing** (`make gate-10d`):
  - a first-start bootstrap (catalog objects, jobs, migrations);
  - the bundle or Marketplace packaging;
  - CI/CD;
  - an install into a second, clean workspace.

Each part gets its detailed decisions and gate when it starts. 10a's are below.

## 10a decisions

1. **Lakebase Autoscaling, one project per install.** The dev project is `close-dev`: branch `production`, database `databricks_postgres`, endpoint `primary`. The app connects to the read-write endpoint, not the pooler, because the scheduler and leases need session settings.
2. **The same three roles as locally, as group roles.**
   - The migration job creates `close_migrator`, `close_app` and `close_ledger_reader` as `NOLOGIN` group roles, and the `close` schema owned by `close_migrator`, with the same default privileges as `deploy/postgres/initdb`.
   - The app's service principal role is granted `close_app` only, so the app reads and writes data but can't change tables, the audit log's triggers, or grants. That keeps ADR-0014's tamper evidence.
   - The `CREATE` on the database that the app resource grants lets the app create schemas of its own, not touch `close`.
3. **Migrations run as a serverless job, not in the app.**
   - The job runs as the deploying identity (you, in dev), mints its own token, and creates the roles and schema idempotently.
   - It then runs `alembic upgrade head` under `SET ROLE close_migrator`, so every object is owned by the group role and not by a person.
   - It reports the app role's privileges as a check: member of `close_app` only, no `CREATE` on `close`, no `UPDATE` or `DELETE` on `audit_events`.
   - `migrations/env.py` gains an optional `CLOSE_MIGRATE_ROLE`. The local `migrate` service doesn't set it.
4. **Token rotation in the app.**
   - `LakebaseOAuthProvider` gets the real minter.
   - Each process refreshes its token on its own background thread, well before expiry. The scheduler's claim rows give a task to one instance, but every instance needs its own token.
   - A connection opened with a token keeps working after the token expires, so only new connections need a fresh one.
5. **The app runs without jobs until 10b.**
   - The job ids become optional. A route that would start a job answers 503 ("jobs are not configured") instead of failing at startup.
   - Readiness skips the Jobs API when no job is configured, and skips the read path when Spark Connect isn't configured (as today).
6. **A Databricks artifact built from `uv.lock`.**
   - `tools/build_dist.py app-databricks` writes `dist/app-databricks/`: our wheels, `pyproject.toml` pinning Python 3.12 and every dependency at its locked version, a `uv.lock` for it, `app.yaml` with the endpoint and a `/readyz` health check, and `MANIFEST.json`. There is no `requirements.txt`, so the Apps runtime uses `uv`.
   - The forbidden-package check stays.
7. **A dev deploy script, not a bundle yet.**
   - `tools/databricks_dev.py` builds the artifact and uploads it under the deploying user's workspace folder.
   - It ensures the app exists with the Lakebase resource, and creates and runs the migration job.
   - It deploys the app, waits for the health check, and reports.
   - It uses the Databricks SDK the project already pins. Bundles and the Databricks CLI wait for 10d, which also needs your go-ahead on the CLI (rule 13's spirit).
8. **The first platform admin.**
   - `app.yaml` names one email (`CLOSE_BOOTSTRAP_ADMIN_EMAIL`, dev target only).
   - While no active `platform_admin` exists, a request whose `X-Forwarded-Email` matches it is granted `platform_admin` at `GLOBAL`, once, with an `access.bootstrap` audit event.
   - The email comes from the Apps proxy, which the app trusts because it is the only way in (ADR-0006). Later admins are granted through the existing governance API.
9. **Identity.** The principal stays keyed on `X-Forwarded-User`, as the docs call it the IdP's stable user identifier. 10a records its real format from the dev workspace in the ADR.
10. **ADR-0021** records these decisions, with status "proposed with Stage 10a".

## Gate 10a

Every Stage 8b criterion runs as regression, and:
1. **Unit and database tests.**
   - The minter, the provider's refresh and the app's credential choice.
   - Optional jobs: starting a run answers 503, and readiness skips the Jobs API.
   - The role setup on the local Postgres: the app role can read and write, can't create a table in `close`, and can't update or delete the audit log.
   - `CLOSE_MIGRATE_ROLE` makes migration objects owned by the group role.
   - The first-admin bootstrap: once, audited, only for the named email, never while an admin exists.
   - The artifact's shape: no `requirements.txt`, Python 3.12, a lock that matches.
2. **On the dev workspace.**
   - The migration job succeeds, and its privilege checks pass, along with the schema version and the audit chain.
   - The app deploys with the Lakebase resource, passes the `/readyz` health check (schema at head), and is running.
3. **By you, in the browser.**
   - `/api/v1/whoami` shows your identity from the Apps headers.
   - The first-admin bootstrap grants you `platform_admin`.
4. **ADR-0021** is written.

## 10b decisions

10a put the app and its database on the dev workspace with no jobs. 10b puts the engine's jobs there: serverless, writing Delta tables under Unity Catalog names, started by the app through the Jobs API. The read path stays on Spark Connect locally, and reaching the GL from the app on Databricks is 10c's. These decisions were approved automatically, as you asked for plans.

1. **One catalog per install, the engine's schemas inside it.**
   - The engine's logical schemas (`ops`, `ref`, `landing`, `match`, `ledger`) are schemas of one catalog: `close_dev` in the dev workspace, chosen by the installer elsewhere.
   - Its tables are managed Delta tables. The dev workspace's metastore has no storage root of its own, so the catalog uses the workspace's default storage, as the `workspace` catalog does. If that is refused, the plan falls back to a managed location the installer names.
   - Evidence files go to a volume in the catalog (`ops.evidence`).
2. **Jobs pick their resolver from their root.** A run's `root_uri` is either a storage path, as locally, or `uc://<catalog>`. The second gives the Unity Catalog resolver, with names that pass the same validation as every other identifier. One helper replaces the five places that build a resolver today.
3. **The jobs on serverless.**
   - **Definitions.** The deploy script creates or updates every job in `engine/databricks.yml`, with a serverless environment (version 6, Python 3.12) holding our wheels and the engine's pinned dependencies. Each task is a Python wheel task on the `close-job` entry point.
   - **No CLI yet.** Bundles need the Databricks CLI, which waits for 10d (rule 13), so the script reads the same job definitions the jobs emulator does.
   - **Retries** stay the control plane's (`max_retries: 0`).
4. **The jobs' identity and their Lakebase access** (ADR-0017's recorded risk).
   - **Who.** A job runs as its run-as identity: the deploying user in dev, a service principal the installer creates elsewhere (10d).
   - **Reading Postgres.** A job that reads Postgres (journaling reads its snapshot) mints its own Lakebase token through the SDK and connects as that identity's role. The migration job makes that role a member of `close_ledger_reader` only, so the job reads the snapshot views and nothing else.
   - **Connection details** (the endpoint and the database) are job parameters, not secrets.
5. **The app starts the jobs.** The app gets each job as an app resource with `CAN_MANAGE_RUN`, and its id through `valueFrom`, so its job ids stop being empty. The run parameters are the ones the jobs emulator already checks.
6. **Sample data in dev.** The `datagen` job writes the `tiny` sample profile into the catalog's `landing` and `ref` schemas, so the jobs have inputs. The data is generated, as locally (rule 14).
7. **Compute stays off.** Serverless jobs stop when they end, and Lakebase suspends when idle. The gate's last step stops the app again.

## Gate 10b

Every Stage 8c-2 criterion runs as regression, and:
1. **Locally.**
   - The resolver helper: a storage root and a catalog root each give their resolver, and nothing else is accepted.
   - The jobs' Lakebase connection: the token minted for the endpoint, the role named after the identity, TLS required.
   - The job specifications built from the bundle: serverless, environment 6, the wheel task and its parameters, no retries.
2. **On the dev workspace:**
   - the catalog and its schemas;
   - `ddl_apply` and `datagen` succeed;
   - the app starts `smoke`, `journal_ref` (US01) and `post_journals` through the Jobs API, and each run succeeds;
   - the journaling run reads its snapshot as `close_ledger_reader` and writes the ledger under the catalog's names.
   Then the app is stopped.
3. **ADR-0021's 10b section** records the decisions.

## 10c decisions

10b put the engine's jobs and tables on the dev workspace. The app still reads Delta only through Spark Connect, which a Databricks App doesn't have. So on Databricks its read path answers 503: the GL, the close's balances, the tie-outs, FX rates and business calendars. 10c gives it a SQL warehouse to read through, behind the differential test ADR-0005 and ADR-0009 call for. These decisions were approved automatically, as you asked for plans.

1. **A warehouse backend for the query engine.** `close_platform.query.warehouse` runs the plans the engine already resolves (the entity scope, the pinned version, the keyset) as the SQL the renderer already writes. It goes through the Statement Execution API of the Databricks SDK, which the platform already depends on, so no new package.
   - **Parameters stay markers.** Every caller value travels as a named, typed parameter (`BIGINT`, `STRING`, `DATE`). The SQL text holds only registry identifiers from the catalog's resolver and the pinned version.
   - **Typed rows.** The API returns strings, so each column is converted by the result's own schema: `BIGINT` to int, `DECIMAL` to Decimal, `DATE` to date, `TIMESTAMP` to an aware datetime, and `BOOLEAN`. A type the read path doesn't read (a float, a map) fails the query, never passes a string through.
   - **Versions.** `DESCRIBE HISTORY` on the Unity Catalog name gives the version each paging session is pinned to, and each page reads `VERSION AS OF` it, as on Spark Connect.
   - **Limits.** At most four statements at a time from one app instance. Each has a timeout after which the warehouse cancels it (`on_wait_timeout=CANCEL`), which is a 504, as on Spark Connect. A warehouse that is throttled, starting or unreachable is a 503 to retry. A missing permission is a fault to fix, not a retry.
2. **Rates and calendars through it.** `WarehouseRates` and `WarehouseCalendars` implement the existing lookups with fixed statements at pinned versions. The rate keys go in as one JSON parameter, joined in SQL, so the statement's text never depends on them.
3. **The app on Databricks reads through the warehouse.**
   - `CLOSE_SQL_WAREHOUSE_ID` comes from a `sql_warehouse` app resource with `CAN_USE`, through `valueFrom`. The app takes the warehouse read path when it is set, and Spark Connect when `CLOSE_SPARK_REMOTE` is; both at once is refused.
   - **What the app may read.** Each table the read path serves (the five queryable tables, `ref.fx_rates`, `ref.calendars` and `ref.entities`) is an app resource with `SELECT`, so an installer sees exactly what the app reads. `USE CATALOG` and `USE SCHEMA` come from the Unity Catalog grants API. The app can write nothing in the catalog.
   - **The cursor key.** Page cursors are signed with a key kept in a Databricks secret scope named after the app, which the app reads through a `secret` resource. The deploy script creates the key once; it never appears in a file, a log or the chat.
   - **Readiness** checks that the warehouse exists and the app may use it, without running a statement, so a probe never starts a stopped warehouse.
   - **Deploying.** `databricks_dev.py read-path` sets all of this up and redeploys behind `/readyz`, then stops the app. `engine` keeps the read path when it redeploys, and 10a's `deploy` now refuses an app that runs the engine's jobs, which it would have reset.
4. **The differential test, on the dev workspace.** Gate 1b's generated specs (300 of them) run through the warehouse against a table written for the check with the test kit's dataset (`ops.read_path_check`). Each must return exactly what the reference evaluator returns over the same rows. The rate and calendar lookups must equal the same lookups evaluated over each table read whole at the same version. The check also reads the app's effective grants: `SELECT` on each table it serves, nothing it may write, and nothing on a table it doesn't serve.
5. **Compute stays off.** The serverless warehouse stops when idle, and the check stops it if it was stopped. The app stays stopped unless a check starts it.

## Gate 10c

Every Stage 10b criterion runs as regression, and:
1. **Locally.**
   - The warehouse backend against a stand-in for the Statement Execution API: the rendered SQL with every caller value a typed parameter, rows typed by the result's schema and read in chunks, each failure the read path's own, the concurrency limit.
   - The rate and calendar lookups' statements and parameters.
   - The app picks its read path from its settings; the deploy script's `app.yaml` entries and resources.
2. **On the dev workspace:**
   - at least 300 generated specs agree with the reference evaluator, and no spec returns a row outside the caller's entities;
   - rates and calendars agree with the tables read whole;
   - the app's service principal reads what it serves and may write nothing;
   - the warehouse is stopped again.
3. **ADR-0021's 10c section** records the decisions.

## 10d decisions

10a to 10c set the dev workspace up a part at a time, with `databricks_dev.py`'s commands, the jobs running as the deploying user. 10d makes that one install, for any workspace, as a customer would run it. These decisions were approved automatically, as you asked for plans.

1. **One installer, `tools/databricks_install.py`.** It installs, checks and removes a whole install from its name, through the Databricks SDK (no CLI, rule 13):
   - `plan` lists every object it would create or change, and changes nothing;
   - `apply` creates or brings up to date, idempotently: the catalog with its schemas and evidence volume, the Lakebase project and database, the jobs' service principal, the migration and engine jobs, the app with its resources, the grants, the cursor key, and a deployment behind `/readyz`; then it stops the app;
   - `verify` runs 10a's, 10b's and 10c's checks against the install;
   - `remove` deletes everything `apply` created, in reverse, after the install's name is typed again.
   Names derive from the install's name (`close-<name>`, `close_<name>`), so installs never collide. The installer is built from `databricks_dev.py`'s parts, whose commands stay for `close-dev`.
2. **The jobs run as their own service principal,** never as a person. The installer creates it with workspace access as its only entitlement, which a job's identity needs (no cluster creation, no SQL access). It grants it:
   - `USE CATALOG`, and in the engine's schemas `USE SCHEMA`, `CREATE TABLE`, `SELECT` and `MODIFY`, with `READ VOLUME` and `WRITE VOLUME` on the evidence volume, and `READ VOLUME` on `ops.artifacts`, where the engine's wheels go so the jobs can read them;
   - a Lakebase role created through the Postgres API, which the migration job makes a member of `close_ledger_reader` only;
   - `CAN_USE` on the Lakebase project.
   The app keeps `CAN_MANAGE_RUN` on the jobs. The installing admin only installs; nothing runs as them afterwards.
3. **A clean install is the test.** The second, clean workspace the plan names needs one from you. Until then, a second install on the dev workspace (`close-test`), with its own catalog, database, service principal, jobs and app, is created from nothing, checked, and removed again. `close-dev` is left as it is.
4. **Marketplace packaging** needs your provider profile and Databricks' security review of the app ([Marketplace listings](https://docs.databricks.com/aws/en/marketplace/create-listing)). An app listing declares its resources, which the consumer approves at install. The installer's `plan` is that list, and 10d writes it as the listing's resource declaration. Publishing waits for you.
5. **CI/CD.** A GitHub Actions workflow builds the artifacts on a tag, installs into a target workspace with workload identity federation (OIDC, no stored token), and runs `verify`. It needs your federation policy and a GitHub environment, so until then it is linted (actionlint, zizmor) and dispatched by hand only.

## Gate 10d

Every Stage 10c criterion runs as regression, and:
1. **Locally.** The installer's `plan` against a stand-in workspace: every object of an install from its name, nothing changed; `apply` twice changes nothing the second time; `remove` deletes in reverse and refuses without the install's name.
2. **On the dev workspace:** `close-test` installed from nothing, its `verify` passing (the migration job's checks, the engine's six, and the read path's differential test), the jobs running as its service principal, then removed, with nothing of it left; `close-dev` untouched.
3. **ADR-0021's 10d section** records the decisions.
