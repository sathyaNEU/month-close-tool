# Stage 15 plan: Transaction Matching, on the reference matcher

> **2026-12-10:** written as Stage 14, this plan is Stage 15 now: the design system and shell come first (Stage 14). It grows with the parity analysis ([docs/plan/blackline-parity.md](../plan/blackline-parity.md)): building data sources, match sets and their pass rules on screen, not as JSON, and the matching workspace, all in the new design.

Matching is half of what the platform is for, and so far none of it reaches a person. Stage 3 built the reference matcher and its templates: no false automatic match and full recall on the sample, up to `medium`'s 849,043 items. Stage 2 froze the matching tables, and `ddl_apply` makes them. Match sets and data sources are maker-checker configuration (Stage 5's config APIs). What's missing is everything after the configuration: running a match set, its results, the people's commands on them, the exceptions, and the screens.

Stage 5 waited for the Spark rule compiler, which stays unwritten in these sessions (rule 9). 8a's answer for journaling is the pattern here: the reference engine as a job, on sample volumes, until the compiler exists (`journal_ref`, ADR-0019). The Spark job replaces the stand-in later and writes the same tables with the same ids.

## Five parts

The parts follow the parity analysis's matching table ([docs/plan/blackline-parity.md](../plan/blackline-parity.md), section 1).

- **15a, matching runs:** a stand-in job, `match_ref`, runs one match set for one entity; a controller or match preparer starts it, and the app settles it and keeps its totals. First.
- **15b, results and commands:** the groups, the open items and the suggestions, read through the read path. People match by hand within the match set's manual-match criteria, unmatch, and accept or reject suggestions, with separation of duties. Reason codes, setting items aside and back, comments, and exceptions with an owner and a resolution.
- **15c, the builders:** data sources (columns, enrichment rules), match sets (sources and their scopes, owners, schedule, the columns the workspace shows, reason codes, manual-match criteria) and pass rules (keys, tolerances, grouping, order, switched on or off), all built on screen in the new design, under the same maker-checker control as today.
- **15d, the matching workspace:** both sides in grids, with live sums of what is selected and saved views. Matching and unmatching by hand, and suggestions worked in bulk. The match set library, with each set's counts and runs. In the browser suite with axe.
- **15e, data in and results out:** a data source from an uploaded file (on screen, or a file sent through the API) or from a table already in Databricks, as you decided on 2026-12-10; an uploaded file lands in a table Closewise owns, with its import record and rejects. A data source mapped to a reconciliation account, its open items carried as supporting items, and in-transit items carried into the period. A reconciliation item or a journal made from selected items.

**The order, from 2026-12-10:** a, then c, then b, d and e. The builders come before the results: they are what you asked to see (where match sets and their pass rules are), and they need nothing from 15b. Each part extends the model where it first uses an extension: reason codes and manual-match criteria with 15b's commands, the workspace's columns with 15d, enrichment rules with 15e's data in.

## 15c decisions

1. **A Matching module** in the navigation, between Account Reconciliations and Journal Entry: the match set library (each set with its entities, sources, rules, its active version and its latest run), the data sources, and the runs. A match set's page shows its active version as a reader sees it (sources and scopes, the pass rules in order with their conditions in words, timing rules, owners, schedule) and its recent runs, with **Run now** for a match preparer or controller of the entity.
2. **The builders** edit a draft of the existing model on screen, with the maker-checker moves the configuration API already has (submit, approve, activate, reject, retire), each by the people allowed to:
   - a data source: its landing table, chosen from the tables the platform knows, with their columns; the identity key's columns; each canonical field's mapping; the filter; the sign convention; incremental reads;
   - a match set: name, kind, entities, owners, schedule, each role's data source and scope, the pass rules (added, removed, reordered; each rule's kind, sides, outcome, ambiguity and conditions, each condition with an editor of its own kind) and the timing rules.
   - The specification as JSON stays one tab away, for what the forms don't cover.
3. **Expressions in words.** The rule language is stored as JSON. The builders show and take it as text, a small function-call syntax (`coalesce(b.reference_2, b.reference)`, `upper(a.description)`, `'C'`, `2`, `date '2026-07-01'`), which the UI parses into the JSON and prints from it, round trip exact. A field picker offers the role's canonical fields (or the landing table's columns, in a data source), so the common case needs no typing.
4. **One catalog for the editors:** `GET /api/v1/matching/catalog` gives the landing tables with their columns and types, the canonical item fields with theirs, the rule language's functions with their signatures, the condition kinds, and the business calendars, all from the contracts, so the UI never hard-codes them. It needs `config.read`.
5. **The server stays the judge.** A draft is saved as it is; the configuration API's validation (binding a data source, `match_set_issues` for a match set) answers with each problem's path, and the builder shows it beside its field.
6. **In the browser suite with axe:** a data source and a match set built on screen by an author, approved and activated by an approver, and run by a match preparer, its run's totals shown.

## What 15a starts from

- **The reference matcher** (`close_engine.reference`) normalizes landing rows through a match set's bound data sources and runs its rules as a waterfall: automatic matches, suggestions, flags. `run()` returns each group (rule, match type, status, ambiguity, items) and each item's status. It is pure Python.
- **The matching tables** (`close_contracts.table_schemas.MATCH_TABLES`, Appendix B of the roadmap): `match.items` and `match.groups` hold the current state and take merges; `item_versions`, `group_items`, `item_state_log`, `adjustment_requests` and `timing_classifications` are append-only. Ids are content hashes: an item's of its match set, data source and source key; a group's of its run or command, rule and items.
- **The journaling stand-in** shows the machinery: a configuration snapshot in Postgres that the job reads as `close_ledger_reader` while its run is in progress, a run started through the coordinator under a lease with fencing, a reconcile task that settles it from the job's result line, and refusals that are results, not failures.
- **The roles** `match_preparer` and `match_approver` exist, with nothing to do beyond reading configuration.

## 15a decisions

> **As built (2026-12-10):** [ADR-0031](../adr/0031-matching-runs.md) records these, with four changes the build made. Suggestions are worked out again by each run, so one nobody has confirmed never decides an automatic match. The items are committed last, as the run's commit point. The inputs are pinned for the run, so a retry decides the same rows. Source corrections are applied (new versions, broken groups, voids), not refused ([stage-15a-summary.md](stage-15a-summary.md)).

1. **A stand-in job for one match set and one entity.** `match_ref` reads the landing rows of the match set's data sources for the entity, runs the reference matcher, and writes the outcome to the matching tables. It is on the stack's jobs, the emulator's job list and the Databricks bundle, as `journal_ref` is.
2. **The run's configuration is a snapshot** (ADR-0019's mechanism): the match set's active version, the active versions of the data sources it binds, and the entity. Starting the run writes it; the job reads it through `job_config_snapshots`, only while its run is in progress.
3. **Started by `matching.run`,** a new action held by `controller` and `match_preparer` in the entity: `POST /api/v1/matching/runs` with the match set and the entity. It runs under the match set's lease, `match:<match set>:<entity>`, with fencing before each commit: one writer per match set and entity at a time, the roadmap's single writer.
4. **Only what is still open is matched.** An item already matched stays matched; a run matches new items and items still open. So a rerun of the same inputs writes nothing, and the ids (which hash the run for a group) never duplicate an earlier match.
5. **Write order:** item versions, then items, then groups and their members, then the state log; each an insert-only merge on the deterministic ids within the match set's partition, except the two current-state tables, which merge by id. A crash part way is completed by the retry.
6. **The app keeps the run's totals** from the job's result line when it settles the run: items read, matched automatically, suggested, left open, by rule; the time it took; the digest of what it decided. They show without reading the lake.
7. **Refusals are results:** a match set or data source changed since the snapshot, an entity the match set doesn't cover, rows a data source rejects. The run ends `refused` with the reason, and writes nothing.
8. **Audited and on the evidence:** starting and settling a run are audit events, and the runs join the period's evidence pack beside the journaling runs.

## Gate 15a (outline)

- The job: golden runs of the templates on `tiny`, held to the reference matcher's digests; a rerun writes nothing; a crash between commits is completed by the retry; a refused snapshot writes nothing; fencing refuses a stale token.
- The app: starting, settling and reading runs; the action in the authorization matrix and the route inventory; idempotency; audit events.
- On the stack: a match set run end to end, through the coordinator and the jobs emulator, its totals read back.
- Regression: every earlier gate's steps.

## Needs your decision

1. **The stand-in.** As for journaling in 8a, matching runs the reference matcher as a job on sample volumes until the Spark rule compiler exists. Its results are the reference matcher's, which Stage 3 scored; its speed is a pure-Python job's. Is that acceptable for matching too?
2. **D19,** the book of record for matched items' write-offs and adjustments, keeps its default (the ERP) unless you say otherwise; 15b's write-off requests go to `match.adjustment_requests` for the journaling side to book.
