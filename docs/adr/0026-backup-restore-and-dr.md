# ADR-0026: backup, restore and disaster recovery, rehearsed

Status: proposed with Stage 11c. Date: 2026-12-09. Implements the roadmap's Stage 11 item on backup, restore and DR drills ([stage-11-plan.md](../stages/stage-11-plan.md), "11c decisions").

## Context

The roadmap sets BlackLine's floor as the target: 99.9% availability, a 2-hour RPO and a 24-hour RTO. An install keeps its state in two places:
- **the system of record,** Lakebase Postgres;
- **the lake,** Unity Catalog's Delta tables.

Both platforms keep history. A restore that has never been tried, though, is only a hope.

## Decision

- **Lakebase keeps 7 days of history** to restore any second of, and takes a daily snapshot kept 30 days. The installer sets both on the project (`history_retention_duration`) and its default branch (the snapshot schedule). `verify` reads them back. A workspace that refuses either is said so, and the install goes on.
- **The lake** restores a table to any version whose files are kept: 7 days, Delta's default. The engine's tables keep their history 400 days (ADR-0024).
- **A drill rehearses a restore,** end to end, on the dev workspace (`tools/databricks_drill.py`):
  - It reads the audit chain's head, and branches the project at the moment after.
  - The branch has a one-hour TTL, so it removes itself if the drill stops.
  - On the branch, it verifies the whole chain, finds the head's event, and compares the key tables' counts with the source's.
  - It clones every engine table at its version from that moment, and checks each clone's count.
  - It deletes the branch, the clones and its own folder, and times each phase.
  - Its checks on the database run as one-off serverless jobs (`jobs.submit`), so no job is left defined. This container reaches the workspace only over HTTPS, and Postgres needs a job anyway.
  - It runs the current tree's code from a folder of its own, so it never touches the app's deployment.
- **A runbook** ([docs/ops/disaster-recovery.md](../ops/disaster-recovery.md)) gives the steps and who takes them for:
  - wrong data in the system of record;
  - a damaged table;
  - a lost install;
  - a lost region.
- **Not chosen:**
  - A copy to another region: Lakebase has no cross-region replica to configure here, and a second region is the owner's decision. The runbook says so.
  - Restoring in place: a branch leaves the damaged data where it is, to compare and to audit, and the app is pointed at the branch only once it is checked.

## Consequences

- **The RPO is seconds** for any damage noticed within 7 days, and a day after that (the snapshots) up to 30 days.
- **The RTO is set by the people,** not the platform: the drill's copy is usable in minutes, while finding the moment and pointing the app at the branch take a person.
- **A lost region is Databricks' to recover.** Until a second region exists, the 99.9% target is bounded by the platform's own availability, and Apps have no documented SLA (ADR-0006).
- **Tests:**
  - the drill's checks on a database (a copy missing the head's event, or with a broken chain, fails);
  - the drill's orchestration against a stand-in workspace (the branch at the moment with its TTL, the clones at the right version, nothing left behind whatever fails);
  - the installer's backup settings;
  - the drill itself, on the dev workspace, in the gate.
