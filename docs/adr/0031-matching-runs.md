# ADR-0031: matching runs, with the stand-in job

Status: proposed with Stage 15a. Date: 2026-12-10. Implements 15a of [stage-15-plan.md](../stages/stage-15-plan.md) ("15a decisions"), with the changes the build made, listed at the end.

## Context

Match sets, their data sources and pass rules are maker-checker configuration (Stage 5). The reference matcher decides a match set's groups in pure Python, and Stage 3 scores it against the generator's answer key. The matching tables are in the lake (Stage 2). Nothing connected them: no run, no state, no results a person could reach.

The Spark rule compiler stays unwritten in these sessions (rule 9). Journaling met the same gap in 8a with a stand-in job, the reference engine run as a job on sample volumes (ADR-0019). Matching does the same, with one difference that matters: journaling recomputes its ledger from its inputs each time, while matching has state. An item matched by one run stays matched for the next, and a person's commands (15b) change it between runs.

## Decision

- **A stand-in job, `match_ref`, runs one match set for one entity.** It reads the landing rows of the match set's data sources, continues from the match set's state in `match.items`, and writes the matching tables. The decisions are the reference matcher's, so a first run of every template on `tiny` gives exactly the reference matcher's groups, statuses and digest. It is for sample volumes; the Spark job will replace it and write the same tables with the same ids.
- **What a run matches.** An item already matched keeps its state. Every other member (new, open, in transit, or in a pending suggestion) goes through the waterfall again, with the run's date as `as_of` for the timing rules.
  - So a suggestion nobody has confirmed never decides an automatic match: an automatic rule may take its items, and that supersedes it.
  - A suggestion the run makes again (the same rule and items) keeps its group, and a rerun of the same inputs writes nothing.
  - A run can match more than the last one did, when items the last one matched have left others unambiguous.
- **Corrections** follow the roadmap's state rules.
  - A member whose landing row changed gets the next item version. If the match set held it, its group becomes `broken` (reason `source_corrected`), the group's other members reopen, and the run matches them again.
  - A row gone from its source (deleted, or no longer kept by the source's filter) gets a void version carrying its last content, and the item becomes `voided`.
  - An item outside the match set's scope becomes `voided` with no void version: other match sets may still use it.
  - A row put back is restored (`source_restored`), and matched again.
  - An item that moved to another entity refuses the run: each entity's items have a writer of their own.
- **The state log** records every move of an item in a run, numbered in order: from and to which status, in which group, and why (`first_seen`, `auto_rule`, `suggested`, `in_transit`, `transit_lapsed`, `suggestion_withdrawn`, `source_corrected`, `group_broken`, `source_voided`, `out_of_scope`, `source_restored`).
- **One writer per match set and entity.** A run starts under the lease `match:<match set>.<entity>`, and a partial unique index on the app's runs allows one in progress per match set and entity. The job claims the writer fence first and checks it before each commit.
- **Pinned inputs** (the roadmap's determinism contract). The first attempt of a run records, in `ops.run_metrics`, the Delta version of every table it reads: the landing tables, `ref.calendars`, and the match set's own tables. Every attempt reads at those versions, so a retry sees what the first attempt saw, the match set's state before the run included, and decides the same rows.
- **The commit point is the items.** The job commits item versions, then group members, groups, timing classifications and the state log, and the items last; then the run's totals in `ops.run_metrics` and its manifest.
  - Each is an insert-only MERGE on deterministic keys, apart from the two current-state tables (items, groups), which update only what differs. Every MERGE names the partitions it writes.
  - A crash part way is completed by the retry, and nothing is written twice.
  - A run that never committed its items, and was never completed, leaves groups no item points at. The next run of their entity supersedes them, with the reason `incomplete_run`.
  - The match tables' contracts carry the keys these MERGEs use (`natural_key`).
- **Shared item versions.** Item versions belong to a data source, and several match sets may bind one. After writing its versions, a run reads them back: another run may have recorded other versions of the same items since its pins, which refuses the run before its items are committed.
- **The configuration is a snapshot** (ADR-0019's mechanism): the match set's active version, the active versions of the data sources it binds (both read `FOR SHARE`), and the entity. The job reads it through `job_config_snapshots`, only while its run is in progress, and checks its hash.
- **Refused before a run starts:** a match set with no active version, one that doesn't cover the entity, and one that matches across entities (the stand-in runs one entity at a time).
- **Refusals are results.** A tampered snapshot, rows a data source rejects, an item in two roles' scopes, two different rows under one identity, a rule the reference matcher can't run (M:M, self-netting, chains, FX-converted currency), an item that moved entity: the run ends `refused` with the reason, and its items are not written.
- **The app keeps each run's totals** from the job's result line when it settles the run (`matching_runs`, migration 0021). It keeps:
  - the items considered, matched, suggested, in transit and left open;
  - the items held, new, corrected and voided;
  - the entity's items by status;
  - the groups made, kept, superseded and broken;
  - each rule's counts, the rows written, and the digest of the decisions.

  They show without reading the lake.
- **Who may run and read.** `matching.run` (match preparers and controllers, in the entity) starts a run, and `matching.read` (those and match approvers and auditors) reads them. A list covers only the caller's entities, by page.
- **Audit and evidence.** Starting a run is `matching.start`, by the person who asked. Settling it is `matching.<status>`. A period's evidence pack has the entity's matching runs asked for in its window (`matching_runs.csv`).
- **Everywhere the journaling stand-in runs:** the stack's jobs (`CLOSE_JOB_ID_MATCH_REF`, the emulator's job 1008), the Databricks bundle (`match_ref`, with the Lakebase parameters for its snapshot), and the installers' list of the app's jobs.

## Changes from the plan

- **Suggestions are worked out again by each run.** The plan held them like matches. That would let an unconfirmed suggestion decide an automatic match in a later run.
- **The items are committed last,** not second: the roadmap's commit order, which makes them the run's commit point.
- **Inputs are pinned for the run,** which the plan didn't say. Without that, a retry after the landing tables grew could decide differently from its first attempt.
- **Corrections are applied, not refused.** A changed or deleted row would otherwise block the match set until its data were reset, as regenerated sample data did to the journaling stand-in's pins on `close-dev`.

## Consequences

- Matching has state, runs, totals and an audit trail on the stack and on Databricks. 15b builds the results and the people's commands on the same tables.
- The stand-in's speed is a pure-Python job's: fine for `tiny` and `small`, slow for `medium`. The Spark job replaces it when the rule compiler exists.
- On Databricks, `match_ref` runs one at a time (`max_concurrent_runs: 1`), as the other stand-ins do. A queue of match sets is served in turn.
- A reader of the matching tables directly, outside the app, should count a run's rows only once its manifest exists, or its run is settled in the app. A run that never committed its items leaves rows that count for nothing.
