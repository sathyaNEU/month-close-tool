# Disaster recovery runbook

What to do when data is lost or damaged, for an install on Databricks ([ADR-0026](../adr/0026-backup-restore-and-dr.md)). The targets are BlackLine's floor: data lost to at most 2 hours (RPO), and a working install within 24 hours (RTO). `tools/databricks_drill.py` rehearses the first two cases on the dev workspace and times them.

## What is kept

| What | Where | For how long | Restored to |
|---|---|---|---|
| The system of record: journals, approvals, the audit chain, roles, configurations, the close | Lakebase, the install's project | any second of the last 7 days (the project's history); a daily snapshot kept 30 days | a new branch at the chosen moment |
| The lake: the engine's match and ledger tables | Unity Catalog managed Delta tables | any version whose files are kept: 7 days (Delta's default); the history itself 400 days | the table at a version (`RESTORE`), or a clone of it |
| The landing data | Unity Catalog, written by the generator or the customer's feeds | as the feeds keep it | from the source again |
| Code and configuration | the repository and the installer | every release | a reinstall |

## 1. Wrong or damaged data in the system of record

For example, a bad deploy, a migration that went wrong, or a mistaken bulk change.

1. **Stop the app** so nothing writes: `databricks apps stop <app>`.
2. **Find the moment before the damage.** Use the audit log (`/api/v1/audit-events`, or the audit chain's events) and the deploy's time.
3. **Branch the project at that moment.** In the workspace's Lakebase UI: the project, then branches, then "Create branch", from the production branch at that time. With the SDK: `create_branch` with `source_branch_time`.
4. **Check the branch before trusting it.** Run the drill's check, `close_app.drill --verify SEQ:HASH`, with the last event you trust: the whole chain must verify, and that event must be there.
5. **Point the app at the branch.**
   - Set the app's database resource to the new branch (the app's resources in the UI, or `databricks_install.py apply` with the branch).
   - Redeploy. Readiness holds the app back until the schema is at its head.
6. **Keep the old branch until the audit is satisfied,** then delete it.

**Who:** a workspace admin, with the controller's agreement on the moment. Everything after that moment must be done again; the audit chain on the old branch says what it was.

## 2. A damaged or dropped Delta table

1. **Pause the engine's jobs** (the app's run page, or the Jobs UI).
2. **Find the version before the damage:** `DESCRIBE HISTORY <catalog>.<schema>.<table>`. Every engine commit names its run on Databricks through the job that committed it (the writer check's evidence).
3. **Restore it:**
   - a damaged table: `RESTORE TABLE <catalog>.<schema>.<table> TO VERSION AS OF <n>`;
   - a dropped table: `UNDROP TABLE` within 7 days.
4. **Run the close's checks again** for the periods the restore touched: the GL balances, the ERP tie-out and the writer check.

**Who:** a workspace admin; then the period's preparers run the checks.

## 3. A lost install

For example, the app, its jobs or its catalog deleted, or the Lakebase project dropped.

1. **Reinstall:** `uv run python tools/databricks_install.py apply --install <name>` rebuilds everything from the repository: the catalog, the jobs and their identity, the app.
2. **The database:**
   - If the project still exists, the reinstall uses it.
   - If it was deleted but not purged, undelete it (`undelete_project`) within its window.
   - Otherwise create the new project's production branch from the latest snapshot (`create_branch` with `source_snapshot`).
3. **The lake:**
   - A dropped catalog's tables come back with `UNDROP` within 7 days.
   - Otherwise the engine rebuilds the ledger from the landing data. The jobs are idempotent and fenced, so running them again for each open period gives the same ledger.
4. **Verify the install:** `databricks_install.py verify`.

## 4. A lost region or workspace

This is the platform's disaster, and Databricks' to recover. Databricks Apps have no documented SLA (ADR-0006). Until a second region is set up (a decision for the owner), the RTO for this case is Databricks' own.

## Availability

- **The app.** It is stateless behind its readiness check, so an instance that can't reach its database takes no traffic. It runs on more than one instance with the app's horizontal scaling (up to 5).
- **A failed job.** It is fenced and retried by the app's run coordinator. The close waits for it; nothing is lost.
- **The 99.9% target** (about 43 minutes a month) is the platform's and the app's together. The app can only be as available as Databricks Apps, Lakebase and the SQL warehouse are.
