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
