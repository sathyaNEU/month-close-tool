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
