# Stage 10d summary: one installer for any workspace

## What this part delivers

The fourth part of Stage 10 ([stage-10-plan.md](stage-10-plan.md), "10d decisions" and "Gate 10d"): the whole platform installed, checked and removed with one command, as a customer would run it, and the engine's jobs running as their own service principal. The decisions are in [ADR-0021](../adr/0021-the-app-and-lakebase-on-databricks.md)'s "Stage 10d" section.

- **`tools/databricks_install.py`** with `plan`, `apply`, `verify` and `remove`, through the Databricks SDK only (no CLI, rule 13). Every object's name comes from the install's (`close-<name>`, `close_<name>`).
  - `plan` reads only.
  - `apply` is idempotent, waits out what the workspace takes time to propagate, and stops the app at the end.
  - `remove` deletes in reverse after the app's name is typed again, and reports anything left.
- **The jobs' own service principal.** Its only entitlement is workspace access. It holds:
  - write access to the engine's schemas;
  - read access to the engine's wheels, now in the `ops.artifacts` volume;
  - read and write access to the evidence volume;
  - a Lakebase role that is a member of `close_ledger_reader` only;
  - `CAN_USE` on the Lakebase project.
  The installing user holds its run-as role, which Databricks requires of whoever creates such a job.
- **`tools/clean_install_check.sh`**, the gate's step: an install planned from nothing, applied with sample data, verified, and removed whatever happened.

## Results

The gate's report, [stage-10d-report.md](stage-10d-report.md), is the record once it has run. Before it, `close-test` was installed on the dev workspace from nothing, checked and removed:

| Step | Result |
|---|---|
| `plan` | 19 objects to create, none present |
| `apply --sample-data` | the catalog, the Lakebase project and database, the jobs' principal, the app and its eight jobs. The migration job's eight checks passed on the new database; `ddl_apply` and `datagen` ran as the principal; the app deployed behind `/readyz` and stopped again |
| `verify` | all six engine jobs run as `close-test-jobs`; 10a's checks passed; the engine's six passed, its journaling run reconciled (927 lines); the read path's five passed on `close_test`, 300 generated specs among them |
| `remove` | the app, the eight jobs, the secret scope, the catalog, the Lakebase project (purged) and the app's folder removed; the principal taken out of the workspace |

`close-dev` was left as it was, apart from its engine jobs, which got the reader's FIPS fix.

## Found and fixed while building

1. **psycopg aborted on serverless** (item 6 of 10b, now understood). A diagnostic job found the cause:
   - serverless runs on aarch64 and sets `OPENSSL_FORCE_FIPS_MODE=0`;
   - psycopg's aarch64 wheel bundles, through Kerberos, a RHEL build of OpenSSL 1.1.1;
   - that build turns FIPS on when the variable merely exists, then fails its self-test and aborts.

   The reading process now runs without the variable when its value says off. Any other value is passed on, so where FIPS is really on, the read fails rather than run outside it. `close-dev`'s jobs read Postgres four times before this by chance; `close-test`'s failed every time.
2. **A job's run-as needs a role the installer didn't have.** Databricks requires `servicePrincipal.user` on the principal of whoever creates such a job. The installer now grants it to itself in the principal's account rule set. The grant took over three minutes to reach the Jobs service, so `apply` waits for it.
3. **A job's identity needs workspace access.** The principal was created with no entitlements, and its jobs couldn't start. It now has `workspace-access` only.
4. **The installing user couldn't read the install's reference data.** The jobs' principal creates and owns the tables, and owning the catalog doesn't let anyone read them. The installer gives itself `SELECT` on the `ref` schema (rates, calendars, entities), which `verify` compares. It gets nothing on the ledger, the matches or the landing data.
5. **A deleted Lakebase project keeps its name until it is purged,** which would stop the next install of the same name. `remove` purges it.
6. **The jobs' principal is the account's.** Deleting it through the workspace's API takes it out of the workspace; the identity stays until an account admin deletes it, and a later install reuses it. `remove` says so, and the clean-install check accepts it.
7. **The SDK's duration type.** The project's suspend timeout is a protobuf `Duration`, not a string.
8. **Gate 10d read no test reports.** It reused gate 10c's steps, which write their JUnit reports under 10c's name, while a gate's criteria read their own. Every criterion judged by a test report would have failed, here and in the shared run. The shared run caught it in its first 21 minutes and was started again. Gate 10d now builds 10c's steps under its own name, and a tools test holds every gate's steps to the reports its criteria read.

## Needs your decision

1. **A second, clean workspace** for the install the plan names (an empty workspace with Unity Catalog and Lakebase). Until then, `close-test` on the dev workspace stands in for it.
2. **Marketplace:** a provider profile, and submitting the app for Databricks' security review. The installer's `plan` is the listing's resource list.
3. **CI/CD:** a workload identity federation policy for GitHub Actions and a GitHub environment, so a workflow can install without a stored token.
4. **Still open from 10a:** what `X-Forwarded-User` looks like on the dev workspace (`/api/v1/whoami` in your browser), whenever convenient.
