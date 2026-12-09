# Stage 10a sign-off

Stage 10a, the app and its database on a Databricks workspace, was signed off on 2026-12-09. It is the first of Stage 10's four parts ([stage-10-plan.md](stage-10-plan.md)). The gate result is in [stage-10a-report.md](stage-10a-report.md): 134 of 134 criteria passed, and all 35 steps succeeded on commit 0ef9f9b, with every earlier gate's checks re-run as regression. It was the first gate run in a Linux container instead of the Mac, and CI and the end-to-end workflow passed on GitHub on the same commit.

The sign-off accepts:
- **[ADR-0021](../adr/0021-the-app-and-lakebase-on-databricks.md):**
  - **Lakebase Autoscaling, one project per install,** reached on its read-write endpoint.
  - **The local three-role design, as group roles.** The app's service principal is a member of `close_app` only, so it can't change tables, grants or audit history.
  - **Migrations run in Databricks, as a job,** as the deploying identity. The job checks the app role's privileges, the schema version and the audit chain on every run, and the app never migrates itself.
  - **No passwords.** Each identity mints its own Lakebase token, and each app instance renews its own.
  - **No jobs until 10b.** A route that would start a job answers 503.
  - **The Databricks artifact** (Python 3.12 through the Apps runtime's uv) and the dev deploy script, which keeps `close-dev` stopped between checks.
  - **The first platform admin,** made once from the named email, on the dev target only.
- **The second fix pass of 2026-12-08,** which shares the gate's commit. It changes behaviour that earlier sign-offs covered:
  - audit events are written at their transaction's commit, under one lock of the head;
  - an automatic reversal whose next period isn't open waits for it, and reopening that period creates it;
  - periods close and lock in order, and a reopen is refused while a later period is closed or locked;
  - reopening a close task, or its check failing, reopens every task downstream of it, and a checklist's task moves take turns;
  - a batch's ETag covers its members;
  - configuration activations and retirements take turns;
  - the close gate compares what a check tied to with what is committed;
  - an integer beyond 2**53 - 1 in a configuration, or a journal whose debits or credits pass it, is a 422 (`total_too_large` for journals).

Decided at the sign-off:
- **The UI's packages are approved,** as listed in [stage-9-plan.md](stage-9-plan.md), with Node.js LTS to build and test them ([CLAUDE.md](../../CLAUDE.md) rule 3).
- **Gates no longer stop for sign-off.** Each part's gate still runs in full and writes its report. The owner reads the reports when convenient, and a sign-off can cover several parts (rule 1).
- **Next: Stage 9, the enterprise UI,** built and tested locally, starting with 9a.

The samples stay test-only. Before production they must be replaced by the real inputs:
- Stage 6's: [stage-6-inputs.md](../domain/stage-6-inputs.md);
- Stage 7's: [stage-7-inputs.md](../domain/stage-7-inputs.md), plus which ERP will confirm postings;
- 7c's: the rate source feeding `ref.fx_rates`;
- 8a's: which ERP, how it exports a trial balance, and whether its account codes need a mapping for the tie-out;
- 8b's: the close checklist, the flux thresholds, who may soft-close and reopen periods, and the business calendars feeding `ref.calendars`.

Carried forward:
- **`X-Forwarded-User`'s real format** (ADR-0021, decision 9). Recording it needs a person signed in through the browser at `/api/v1/whoami` on the dev workspace.
- **10b:** the jobs' Lakebase access, the engine's Unity Catalog names and the Jobs API path.
- **10c:** the read path on a SQL warehouse.
- **10d:**
  - bundles or Marketplace packaging;
  - who runs the migration job in a customer's workspace;
  - a check of the workspace's package floors before an install;
  - a second, clean workspace;
  - upgrades across installs.
- **8c:** account reconciliations.
- **Still open from the 2026-12-07 list:**
  - RE2 for regex backtracking (a new package);
  - for Stage 12's scale: per-entity audit chains, missing indexes, cached role lookups, purging expired idempotency keys, and paging the unbounded lists.
