# Stage 11c summary: backup, restore and DR, rehearsed

## What this part delivers

The third part of Stage 11 ([stage-11-plan.md](stage-11-plan.md), "11c decisions" and "Gate 11c"). The decisions are in [ADR-0026](../adr/0026-backup-restore-and-dr.md), and the steps in the [runbook](../ops/disaster-recovery.md).

- **What an install keeps to restore from.**
  - The installer sets the Lakebase project's history to 7 days, so any second of the last week can be restored. Its default branch takes a daily snapshot kept 30 days.
  - `verify` reads both back. A workspace that refuses either is said so, and the install goes on.
  - The lake restores a table to any version whose files are kept (7 days), and the engine's history is kept 400 days (11a).
- **A drill that rehearses a restore end to end** (`tools/databricks_drill.py run`), on the dev workspace:
  1. a one-off job reads the audit chain's head and the key tables' counts (`close_app.drill --head`);
  2. the project is branched at the moment after, with a one-hour TTL, so the branch removes itself if the drill stops;
  3. another one-off job checks the branch (`--verify SEQ:HASH`): the whole chain verified, the head's event in it, the same counts;
  4. the branch is deleted;
  5. every engine table is cloned at its version from that moment into a scratch schema, and each clone's count checked against its source's at that version;
  6. the scratch schema and the drill's own folder are removed.

  Each phase is timed, against the RPO (2 hours) and the RTO (24 hours). The checks run as one-off serverless jobs, so no job is left defined, and from a folder built from the current tree, so the app's deployment is never touched.
- **The runbook** for four cases: wrong data in the system of record, a damaged or dropped Delta table, a lost install, and a lost region (Databricks' to recover).
- **The threat model's T43:** data lost or damaged, answered by these controls and their tests.

## Results

The gate's report, [stage-11c-report.md](stage-11c-report.md), is the record once it has run. Gates 11a, 11b and 11c share one run of 11c's steps, the drill last. Before it:

| Check | Result |
|---|---|
| App tests | the drill's checks on a database: a copy with the head's event passes; one without it, or with a broken chain, fails (3) |
| Unit tests | the drill's orchestration against a stand-in workspace: the branch at the moment with its TTL, its endpoint, the clones at the right version, a whole run, nothing left behind when a phase fails, a copy with other counts failing the drill (6); the install's backup settings, and a refusal said and survived (1) |
| Lint and types | ruff and mypy strict clean |

The drill's first run on the dev workspace comes before the gate, once the shared run of gates 9c to 10d has freed the workspace.

## Needs your decision

1. **A second region,** if a lost region must be recovered faster than Databricks recovers it. Until then, the runbook's case 4 is the platform's.
