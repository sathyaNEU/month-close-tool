# ADR-0021: the app and its database on a Databricks workspace

Status: proposed with Stage 10a. Date: 2026-12-07. Implements the first part of Stage 10 as re-scoped in [stage-10-plan.md](../stages/stage-10-plan.md): the app runs as a Databricks App, on Lakebase, in a real workspace. Amends ADR-0006's production design where noted, and records what the workspace and the current documentation showed.

## Context

On 2026-12-07 you set a new goal: a product any company installs from Databricks Marketplace and runs in its own workspace, for 10,000+ users. You set up a development workspace (AWS us-west-2, Unity Catalog, serverless) and asked to start building the app.

Facts from the workspace and the documentation (pages dated September to November 2026):
- **Lakebase Provisioned** instances can't be created since 2026-03-12. New databases are **Lakebase Autoscaling** projects, with branches, databases and endpoints. Computes scale to zero when idle; the project default waits 24 hours before suspending.
- **An app's database password** is an OAuth token from `POST /api/2.0/postgres/credentials` (`w.postgres.generate_database_credential`). It lasts 60 minutes, and Postgres checks it only at login.
- **Attaching a database to an app** creates a Postgres role named after the app's service principal, grants it `CONNECT` and `CREATE` on the database, and sets `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGSSLMODE` and `PGAPPNAME`. The endpoint's name, needed to mint a token, is not set, so `app.yaml` carries it.
- **A project owner's Postgres role** is their Databricks user name, a member of `databricks_superuser`, with `CREATEROLE`.
- **Apps run pip on Python 3.11** when a `requirements.txt` exists. With `pyproject.toml` and `uv.lock` and no `requirements.txt`, they run uv on the project's Python version.
- **Serverless job environments 5 and 6** run Python 3.12.3 and install wheels from workspace files.
- **Nothing outside the workspace reached Lakebase.** From this cloud session, Postgres traffic was refused; only HTTPS leaves it. A customer's database will be just as unreachable from outside their workspace.
- **Apps can hold a deployment** until a `health_check` path answers 2xx.
- **A workspace enforces minimum Python package versions** on an app's lock. The first deployment was refused because `uv.lock` pinned `certifi` 2026.7.22 and the workspace required `>=2026.10.19`. Upgrading that one package fixed it.

## Decision

1. **Lakebase Autoscaling, one project per install.** The app connects to the read-write endpoint, not the pooler, because the scheduler and leases rely on session settings. The dev project `close-dev` suspends after 5 idle minutes.
2. **The local three-role design, as group roles.**
   - `close_migrator` owns the `close` schema and every object in it.
   - `close_app` can read and write data, with the same default privileges and the same revokes on the audit log, role assignments and the schema version as locally.
   - `close_ledger_reader` is kept for the jobs (10b).
   - On Lakebase these are `NOLOGIN` roles. Databricks identities log in, and are granted membership: the app's service principal role gets `close_app` only.
   - So the app can't change tables, triggers, grants or audit history. ADR-0014's tamper evidence holds against the app's own identity. The `CREATE` on the database that attaching the database grants lets the app make schemas of its own, not touch `close`.
3. **Migrations run in Databricks, as a job, as the deploying identity.**
   - The job is a serverless Python task (environment 6) with our wheels.
   - It mints a token for its run-as identity, creates the group roles and the schema idempotently, and grants `close_app` to the app's role.
   - It runs `alembic upgrade head` under `SET ROLE close_migrator` (`CLOSE_MIGRATE_ROLE` in `migrations/env.py`; the local `migrate` service doesn't set it).
   - It then checks the app role's privileges and the schema version, and fails if any check fails.
   - The app never migrates itself, because then the app's identity would own its own audit log.
4. **Tokens: minted per identity, renewed per instance.**
   - `close_platform.db.credentials.lakebase_minter` mints for the process's identity: the app's service principal (the SDK reads the app's client credentials), or a job's run-as identity.
   - `LakebaseOAuthProvider` caches the token. Each app instance renews it on its own thread, 10 minutes before expiry, whatever the scheduler's claim rows decide.
   - A static password is refused inside an app, as before.
5. **No jobs until 10b.** The job ids are optional. Readiness skips the Jobs API when no job is configured, and a route that would start a job answers 503.
6. **The Databricks artifact** (`tools/build_dist.py app-databricks`):
   - our wheels as uv path sources;
   - a `pyproject.toml` that pins Python 3.12 and every dependency at its `uv.lock` version (the `connect` extra included, no Spark, data or test packages);
   - a `uv.lock` resolved from it;
   - the `app.yaml` template (`services/app/app.databricks.yaml`) with a `/readyz` health check;
   - the migrations.
   - It has no `requirements.txt`, so the Apps runtime uses uv on Python 3.12.
7. **A dev deploy script** (`tools/databricks_dev.py`) runs build, upload, the app with its database attached, the migration job, and the deployment behind the health check. It uses the Databricks SDK the project already pins. Bundles, the CLI and the Marketplace install are 10d's.
8. **The first platform admin** (`CLOSE_BOOTSTRAP_ADMIN_EMAIL`, dev target only).
   - While no active `platform_admin` exists, the caller whose proxy email matches becomes one at `GLOBAL`, once.
   - The grant is serialized by an advisory lock, recorded as `granted_by = 'bootstrap'`, and audited as `access.bootstrap`.
   - The app trusts the email because the Apps proxy is the only way in (ADR-0006).
9. **Identity** stays keyed on `X-Forwarded-User`, which the documentation describes as the IdP's user identifier. Its real format is recorded at sign-off from the dev workspace.

## Consequences

- **The app runs in a customer-shaped way:** its own identity, its own database role, no database password anywhere, and migrations inside the workspace. That is the shape a Marketplace install needs.
- **The installer must be able to run the migration job** as an identity with `CREATEROLE` on the database: a project owner, or a member of `databricks_superuser`. 10d decides how a Marketplace install provides that identity.
- **A customer's workspace can refuse our lock.** Its package floors are its own, so 10d needs a pre-install check, and the release process keeps security-relevant packages current.
- **Python 3.12 depends on the uv path** of the Apps runtime. If a future runtime changes how it chooses an installer, the artifact's shape is what to revisit.
- **Each instance mints its own token** about once an hour. At 5 instances that is negligible, but it is a Lakebase API dependency at startup: an instance that can't mint has no database and isn't ready.
- **Open for 10b:**
  - the jobs' Lakebase access (ADR-0017's recorded risk), via `close_ledger_reader` membership for the job identity;
  - the engine's Unity Catalog names;
  - the Jobs API path.
- **Open for 10d:**
  - bundles or Marketplace packaging;
  - who runs the migration job in a customer's workspace;
  - a second, clean workspace;
  - upgrades across installs.

## Stage 10b: the engine on serverless jobs and Unity Catalog

**Context.** 10a ran the app on the dev workspace with no jobs. 10b runs the engine's jobs there: serverless, against Unity Catalog, started by the app through the Jobs API ([stage-10-plan.md](../stages/stage-10-plan.md), "10b decisions").

**Decision.**
- **One catalog per install** holds the engine's schemas (`ops`, `ref`, `landing`, `match`, `ledger`) as managed Delta tables. A run's `root_uri` of `uc://<catalog>` gives the Unity Catalog resolver, and evidence files go to the catalog's `ops.evidence` volume. Every job builds its resolver through one helper, `resolver_for`.
- **Creating the catalog.** The dev workspace's metastore has no storage root, and its account uses Default Storage. The catalogs API then refuses a catalog without a location. A `CREATE CATALOG` statement on a serverless SQL warehouse creates it on Default Storage, and the deploy script does that, stopping the warehouse again. An installer in another workspace may name a managed location instead (10d).
- **The jobs on serverless.**
  - **Definitions.** The deploy script reads every job in `engine/databricks.yml` with the jobs emulator's strict parser, and creates or updates it as a serverless job. It runs on environment 6 (Python 3.12), with our wheels and the locked versions of their third-party dependencies. Its task is the same wheel task, with no retries.
  - **Where the wheels go.** They live in a folder of their own, beside the app's, which each app upload replaces.
  - **Run parameters.** The run's parameters are the control plane's. The deploy script sets their defaults for the workspace: the catalog's root, and the Lakebase target for the jobs that read Postgres.
- **The jobs' Lakebase access** (ADR-0017's recorded risk). A job that reads Postgres takes the Lakebase endpoint, host and database as parameters. It mints a token for its run-as identity and logs in as that identity's role over TLS. It then takes `close_ledger_reader` (`SET ROLE`), the role the migration job grants it, so it reads the snapshot and posting-queue views and nothing else. Locally the jobs service still logs in as the reader with libpq's environment.
  - **In a process of its own.** On Databricks each read runs in a fresh Python process (`close_engine.ledger_reader`): the login, with its token, goes in on standard input, never in arguments, and the rows come back as JSON that keeps their types. The child also sets the search path to the `close` schema, which a login's own path doesn't name. psycopg is never loaded into the job's own process.
  - **Without a FIPS switch that says off.** Serverless compute runs on aarch64 and sets `OPENSSL_FORCE_FIPS_MODE=0`. psycopg's aarch64 wheel bundles, through Kerberos, a RHEL build of OpenSSL 1.1.1. That build turns FIPS mode on when the variable merely exists, then fails its self-test and aborts the process. That was the abort 10b first met. The reading process runs without the variable when its value says off; any other value is passed on, so where FIPS is really on, the read fails rather than run outside it. 10d's diagnostic run found the cause.
- **Pinned Spark settings on serverless.** Serverless makes two pinned settings unavailable, so they can be neither set nor read:
  - `spark.databricks.delta.schema.autoMerge.enabled`. Schema auto-merge is off there unless a statement asks for schema evolution, which the engine never does, so it is pinned in effect.
  - `spark.sql.decimalOperations.allowPrecisionLoss`. This one is the platform's. The engine's Spark code does no DECIMAL arithmetic that could need more than 38 digits: amounts are BIGINT minor units, and rates are applied in Python. Code that would must run on classic jobs compute, where the setting can be pinned.

  On Databricks these two are recorded in the run's effective settings as fixed by serverless. Any other refused setting still fails the run.
- **Commit metadata on serverless.** Every commit records its run, attempt and fencing token in Delta's `userMetadata` (ADR-0007). Appends and overwrites pass it as a writer option, which serverless accepts. The insert-only MERGE of the journaling and posting jobs can pass it only as a session setting, which serverless refuses. There those commits carry none, and the job's result says so (`commit_metadata: false`). The run id on every row and the commit version the run reports still tie the data to its run, and fencing never reads commit metadata: it has its own claims table. Any other refusal of that setting still fails the run.
- **The app starts the jobs.** The app gets each job it starts (smoke, posting, journaling, supporting balances) as an app resource with `CAN_MANAGE_RUN`, and reads its id through `valueFrom`. The lake's root comes from `app.yaml`.
- **Sample data in dev.** The `datagen` job writes the `tiny` profile into the catalog.
- **The engine check's journaling run** (dev only). The reader sees a snapshot only while a journaling run for it is in progress, so the check does what the control plane does around the job. The migration job, with the app's own code:
  - opens a journaling run for US01 on the sample snapshot before the check runs the job, refused as the app's start is refused (another run in progress, or a ledger pinned to another configuration);
  - settles it afterwards from the job's run, read as the app reads its runs: reconciled, and pinning the entity the first time, or refused or failed, with why.

  The snapshot lists each kind's versions in the database's order of their ids, as the app reads them. Its configuration hash is then the one the app takes once the sample configuration is active, so the app's own runs carry on from the check's pin.

**Consequences.**
- **Classic compute for precise decimals.** Exact decimal semantics in Spark on serverless can't be pinned. The Spark rule compiler (rule 9) must keep its arithmetic in integers and Python, as the engine does now, or run on classic compute.
- **Who the jobs run as.** In dev they run as the deploying user. A customer install needs a service principal for them, with the reader role, and that is 10d's.
- **The checks' own leases.** The gate's checks start the jobs with their own `verify:` leases and tokens from the clock, so they never fence out the app's own runs.
- **The check writes the dev install's sample ledger.** Its first journaling run writes and pins US01's sample ledger, as the app's first run would, and later checks write nothing. An installer's check on a customer's workspace (10d) must not write their ledger: it needs a dry run or an entity of its own.

## Stage 10c: the read path on a SQL warehouse

**Context.** A Databricks App has no Spark Connect server, so after 10b the app's read path answered 503 on Databricks: the GL, the close's balances, the tie-outs, FX rates and business calendars. ADR-0009 left the production read backend to a differential test against a real workspace; its renderer already wrote parameterised SQL for a warehouse ([stage-10-plan.md](../stages/stage-10-plan.md), "10c decisions").

**Decision.**
- **The warehouse backend.** `close_platform.query.warehouse` runs the query engine's resolved plans as the renderer's SQL through the Databricks SDK's Statement Execution API. No new package.
  - Every caller value is a named, typed parameter (`BIGINT`, `STRING`, `DATE`). The text holds only the resolver's identifiers and the pinned version.
  - Rows are typed by the result's own schema. A column type the read path doesn't read (a float, a map, a binary) fails the query.
  - `DESCRIBE HISTORY` on the Unity Catalog name gives the paging session's version, and each page reads `VERSION AS OF` it.
  - Four statements at a time per app instance. The warehouse cancels a statement at its timeout (a 504). Throttled, starting or unreachable is a 503 to retry; a missing permission is not retried.
- **Rates and calendars** go through the same warehouse with fixed statements at pinned versions. The rate keys travel as one JSON parameter joined in SQL, so no key is ever text.
- **The app's configuration.** `CLOSE_SQL_WAREHOUSE_ID` picks the warehouse read path, and is refused together with `CLOSE_SPARK_REMOTE`. Its value comes from a `sql_warehouse` resource (`CAN_USE`). The cursor key comes from a `secret` resource, in a scope named after the app, created once by the deploy script and never written anywhere else.
- **What the app may read** is visible in its resources: `SELECT` on each table the read path serves (the five queryable tables, `ref.fx_rates`, `ref.calendars`, `ref.entities`), and `USE CATALOG` and `USE SCHEMA` from the grants API. It holds nothing it could write with.
  - *Changed 2026-12-10 (the shared run of gates 9c to 15b-1):* an app takes 20 resources at most, and the matching results (Stage 15b-1) passed that in a clean install. The tables the read path serves in the engine's schemas (`ledger`, `match`) now have no resource of their own: the app reads them under the `SELECT` on those schemas that the writer check gives it ([ADR-0024](0024-compliance-evidence.md)). What it may read is unchanged, and the gate's check of its effective grants still holds every served table to `SELECT` and nothing it could write with. The installer and the dev deploy refuse more than 20 resources before the Apps API does.
- **Readiness** asks only whether the warehouse exists and the app may use it, so a probe never starts it.
- **The differential test** runs on the dev workspace: Gate 1b's generated specs (300) on the warehouse, against a table of the test kit's dataset (`ops.read_path_check`), each compared with the reference evaluator; the rate and calendar lookups against their tables read whole; and the app's effective grants.

**Consequences.**
- **Four executors of one semantics**: the DataFrame backend over Spark Connect (locally), the rendered SQL on a warehouse (on Databricks), the same SQL on plain Spark (Gate 1b), and the reference evaluator, which is the oracle for all of them.
- **A cold warehouse delays the first read.** A stopped serverless warehouse starts on the first statement. In the check, the first three statements from a stopped warehouse took 19.5 seconds together, inside the read path's 30-second timeout per statement. It stops again when idle.
- **`LIMIT` takes only an `INT`.** The differential test's first run found it: the page size was sent as a `BIGINT`. An integer that fits in 32 bits is now sent as an `INT`, and a larger one as a `BIGINT`; a `BIGINT` column compares the same with either.
- **Deploys keep what each part set up.** `engine` keeps the read path when it redeploys, and 10a's `deploy` refuses an app that runs the engine's jobs, which it would have reset. 10d's installer replaces them with one install command.

## Stage 10d: one installer for any workspace

**Context.** 10a to 10c set the dev workspace up a part at a time, and its jobs ran as the deploying user. A customer installs the whole thing at once, and nothing should run as the person who installed it ([stage-10-plan.md](../stages/stage-10-plan.md), "10d decisions").

**Decision.**
- **One installer** (`tools/databricks_install.py`) with `plan`, `apply`, `verify` and `remove`, all through the Databricks SDK. An install's objects take their names from it (`close-<name>`, `close_<name>`), so installs never collide.
  - `plan` reads only.
  - `apply` is idempotent.
  - `remove` deletes in reverse, the app first, after the app's name is typed again, and reports anything left.
- **The jobs' own service principal.** Every engine job runs as it, never as a person. It gets:
  - `USE CATALOG`, then `USE SCHEMA`, `CREATE TABLE`, `SELECT` and `MODIFY` in the engine's schemas;
  - `READ VOLUME` on `ops.artifacts`, where the engine's wheels are uploaded, so the jobs can install them;
  - `READ VOLUME` and `WRITE VOLUME` on the evidence volume;
  - a Lakebase role created through the Postgres API, which the migration job makes a member of `close_ledger_reader` only;
  - `CAN_USE` on the Lakebase project, to mint its own tokens.
- **What the installer holds.** It needs `servicePrincipal.user` on the jobs' principal to create jobs that run as it, and grants itself that role in the principal's account rule set. It also takes `SELECT` on the install's `ref` schema, which `verify` compares; it gets nothing on the ledger, the matches or the landing data, whose tables the jobs' principal owns.
- **The migration job** still runs as the installing admin. It is the only job that creates roles and grants, and only an install or an upgrade runs it.
- **The principal outlives an install.** It is an identity of the account. `remove` takes it out of the workspace, only an account admin can delete it, and a later install of the same name reuses it. A removed install's Lakebase project is purged, so its name is free at once.
- **The test is a clean install.** `tools/clean_install_check.sh test` plans `close-test` from nothing, applies it with sample data, runs `verify` (10a's, 10b's and 10c's checks, and the jobs' identity), and removes it, whatever happened. A second workspace replaces it when the owner provides one.

**Consequences.**
- **Marketplace.** An app listing declares the resources the consumer approves at install, and the installer's plan is that list. Publishing needs the owner's provider profile and Databricks' security review.
- **CI/CD** needs the owner's workload identity federation and a GitHub environment before a workflow can install anything.
