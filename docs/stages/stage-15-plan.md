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

## 15e decisions

> **Written 2026-12-10,** after 15d. 15e is built in three parts, each with its own gate: **15e-1** uploaded files, **15e-2** tables already in Databricks, **15e-3** reconciliations and journals from matching. You decided the first two on 2026-12-10: a data source is an uploaded file or a table in Databricks, and rows aren't pushed one by one through the API.

1. **An uploaded file is a data source's rows (15e-1).**
   - A data source of kind `upload` declares its file's layout: each column's name as the file's header gives it, its type (text, amount, date or whole number) and whether it is required, up to 60 columns. Its identity key names layout columns, and its mapping and filter are expressions over them, typechecked against the layout as a landing table's are against its columns.
   - Uploading needs `matching.upload`, a new action held by match preparers and controllers in the entity. `POST /api/v1/matching/uploads?data_source_id=&entity_id=` takes the file as the body (CSV, or an XLSX workbook's first sheet), at most 20 MB and 100,000 rows.
   - The app checks every row against the layout (its types, the required columns, the identity key once in the file) and records the upload with its accepted rows and its rejects, each with its row number and why. An upload with some rejects is taken, and lists them; one with no row accepted is refused (422).
   - The rows land in `landing.matching_uploads`, a Delta table Closewise owns, one schema for every upload source: the source, the entity, the upload, the row number, and the row's values. A stand-in job, `upload_ref`, writes them, reading the accepted rows through a view the jobs' read-only role sees only while their upload's ingest runs. The app holds no object-store keys, as before. A retry writes the same rows (a merge on the upload and the row).
   - The match_ref stand-in reads an upload source's rows for the entity from `landing.matching_uploads`, types each value by the layout, and maps them as it maps a landing table's rows. The latest upload of an identity key is its row: a row uploaded again with other values is a correction, a new version of its item.
   - Uploads are listed per data source and entity, each with its rows and rejects, which download as CSV. Each upload and its ingest's outcome are audit events.
2. **A table already in Databricks (15e-2).** A data source of kind `table` may name a table by its three-part name, once an administrator registers it in the matching catalog (`POST /api/v1/matching/tables`, `platform_admin`). Registering reads its columns from the workspace: Unity Catalog's information schema through the read path, or on the stack the local metastore. The installer's guide grants the jobs' principal `SELECT` on each registered table. The match_ref stand-in reads it as it reads a landing table, incrementally by its declared column.
   - *Detailed 2026-12-10, before building it:*
     - **The registry** (`matching_tables`, migration 0026): each registered table's three-part name, its columns as the workspace gave them (name, type, nullable), who registered it and when. `platform_admin` registers, reads its columns again, and removes a table no data source version still names; `config.read` lists them. Each step is audited. A table in the install's own catalog is refused: the platform's tables are never a data source's input.
     - **Reading its columns** is a narrow lookup, as the rates and calendars are: through the SQL warehouse on Databricks (the information schema, a Delta table only), and on the stack through the read path's Spark session, where a registered table is a Delta table in the lake under `external/<catalog>/<schema>/<table>` (the stack has no metastore).
     - **The contract:** a data source's `landing_table` may be a three-part name. Its expressions are typechecked against the registered columns: the app passes them when it checks a version, and a run's snapshot carries them, so the engine never reads the registry.
     - **A run** pins the table's Delta version, as it pins a landing table's, and reads it through the resolver: Unity Catalog's name on Databricks, the lake's path on the stack.
     - **On screen:** the matching catalog offers registered tables beside the landing tables, so the builder picks them alike; an administrator registers, refreshes and removes them on a page of their own.
     - **On Databricks** the customer's administrator grants `SELECT` (with `USE CATALOG` and `USE SCHEMA`) on each registered table to the app's service principal and the jobs' principal; the installer's guide says so, and registering refuses a table the app can't read.
3. **Reconciliations and journals (15e-3).**
   - A data source may name the reconciliation accounts it supports. A reconciliation of one of them, in a period, carries the match set's items left open at the period's end as supporting items, and its in-transit items as carried into the period, each linked back to its item.
   - From the workspace, picked items become a reconciling item on a reconciliation of the period, or a draft journal from a journal template with the items' amounts as its lines, each linked back to the items and audited.
   - *Detailed 2026-12-10, before building it:*
     - **A reconciliation supported by a match set (15e-3a).** The reconciliation profile, not the data source, names it: the profile already says where each reconciliation's supporting balance comes from, under maker-checker, while one data source can feed several match sets and the match set decides what is open.
       - A profile's supporting balance may be `match_set`, with `matching`: the match set, the side whose items support the account (`a` or `b`), and whether their amounts are negated to the account's sign.
       - On each refresh, after the GL read and outside any transaction, the app reads through the read path, at one pinned version of `match.items`, the side's items in the entity **open at the period's end**: dated on or before it, not voided, and not in a match whose members are all dated on or before it. An item matched since with a counterpart dated after the period's end was still open at its end, so the supporting balance is the period end's, not today's.
       - The supporting balance is their total in the reconciliation's currency, recorded with the version, the count and the time of the read. Items in another currency are counted apart and named in the note. A balance that moved sends a signed-off reconciliation back to open, as a computed balance does (8c-2), and it can't be typed in.
       - The reconciliation's page lists those items a page at a time, read again at the pinned version: each with its date, amount, reference and age, linked to the item in its match set. The evidence pack records the match set, the side, the version, the count and the total.
     - **Picked items to a reconciliation or a journal (15e-3b).** From the workspace, with up to 100 items picked in one entity and currency:
       - **Add to a reconciliation:** one reconciling item (timing or adjustment) of the picks' total on a reconciliation of the period, its reference naming them and its date the earliest of theirs. Its preparer does it, as they add any item. Each pick is linked to the item (`reconciliation_item_matches`).
       - **Draft a journal** from a journal template the entity uses: one line per pick to an account the person names, and one balancing line to another, both within the template's accounts, dated the period's end, in the picks' currency. A journal preparer in the entity does it. The draft is an ordinary journal, validated, routed and approved as any other. Each pick is linked to it (`journal_match_items`).
       - Each is one audit event naming the items, under an idempotency key. An item linked to a live reconciling item, or to a journal that isn't cancelled, is refused for another, so nothing is counted twice. An item's page shows its links.
     - **On screen:** the reconciliation's page shows the match set's open items; the workspace's bar gains "Add to a reconciliation" and "Draft a journal", each with its dialog. The profile's `matching` block is edited as JSON under Administration, as the rest of a profile is.
4. **In the browser suite with axe:** a data source built for uploads, a file uploaded with a reject, its rows matched by the next run; a registered table read by a data source; a reconciliation carrying a match set's open items.

> **15e-1 as built (2026-12-10):** [ADR-0037](../adr/0037-uploaded-files-as-data-sources.md) records decision 1, with four changes: a file is 10 MB and 50,000 rows at most, within the app's 16 MiB request limit; the integration client may upload too; a second upload of a source and entity waits its turn under their lease; and the rejects' CSV neutralizes formulas. Personal data in uploaded files is recorded as an accepted gap, T61 ([stage-15e1-summary.md](stage-15e1-summary.md)).
>
> **15e-2 as built (2026-12-10):** [ADR-0038](../adr/0038-tables-already-in-databricks-as-data-sources.md) records decision 2, with five changes: the list carries column counts and a builder reads a picked table's columns, rather than the catalog carrying every table's; the information schema answers on Databricks; on the stack a registered table lives in the lake's `external/`, as the stack has no metastore; the ETag changes when a table is registered anew; and the stand-in reads a registered table whole at its pinned version, as it reads landing tables ([stage-15e2-summary.md](stage-15e2-summary.md)).
>
> **15e-3 as built (2026-12-10):** [ADR-0039](../adr/0039-reconciliations-and-journals-from-matching.md) records decision 3, with six changes: each run writes the day a match cleared, so a refresh is two grouped queries at one version (the read path has no joins); the reconciliation's page lists the items still unmatched and those cleared after the period's end apart; a match set's items can't be handed to the reconciliation that counts them; a profile set's match sets are checked as its accounts are; the journal's date is the person's, the period's end by default; and the evidence pack carries the links ([stage-15e3-summary.md](stage-15e3-summary.md)).

## 15d decisions

> **Written 2026-12-10,** after 15b. 15d is one part, with its own gate.
>
> **As built (2026-12-10):** [ADR-0036](../adr/0036-matching-workspace.md) records these, with three changes: views are per match set and entity; groups' members are read in one call, for commands in bulk; and a view keeps which columns show and their order, not their widths ([stage-15d-summary.md](stage-15d-summary.md)).

1. **The workspace:** a match set's items in one entity, each side in a grid of its own, side by side (one above the other on a narrow screen), at `/matching/sets/{id}/workspace`, reached from the match set's page and the library.
   - Each grid reads the items API a page at a time, filtered (status, currency, transaction dates, amounts, the start of the reference) and sorted on the server, so it works on a match set of any size. Each side has its own filters; open and held items by default.
   - A person picks items on both sides, across pages and filters. A bar under the grids shows, as the picks change, each side's count and total, and the difference a match by hand would leave, against the match set's limits.
   - From the picks: match by hand, hold and release, through 15b-2's dialog, with the reasons 15b-3 configured. A person's picks are cleared once the command is sent.
2. **The columns are the match set's configuration** (`workspace_columns`, for each side the canonical fields its grid shows, in order). Without it, a default: transaction date, reference, description, amount and currency, and the status. The builder edits it; the match set's page lists it. A person can hide, reorder and resize columns on screen, and a saved view keeps that.
3. **Saved views,** per match set: each side's filters and sort, and its columns, under a name.
   - A view is its author's. Its author may share it with everyone who reads the match set's results; only its author changes or deletes it.
   - `matching_views` in Postgres (migration 0024): `GET` and `POST /matching/sets/{id}/views`, `PUT` and `DELETE /matching/views/{view_id}` (with `If-Match`). At most 50 views per person per match set. Each change is an audit event.
4. **Suggestions worked in bulk.** The Suggestions tab and the Matches tab let a person pick groups and confirm, reject or unmatch them together.
   - `POST /matching/sets/{id}/commands:batch`: up to 100 commands in one entity, checked together and recorded together. If one is refused, none is recorded, and the answer names each refused command and why. Each command is then what 15b-2 made it: approved first where it must be, applied by the next run, which the batch starts once.
   - One idempotency key for the batch.
5. **The library's counts:** each card shows, for each entity the caller reads, the latest run (its status, when, and what it matched, suggested and left open), and what waits for people: the suggestions the latest run left, the open exceptions and the commands waiting for a second person. All from Postgres: the library reads nothing from the lake.
6. **In the browser suite with axe:** the workspace with both sides, a match by hand picked across the two grids with its difference shown as it changes, a view saved and applied again, and suggestions confirmed in bulk, applied by the next run.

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

## 15b decisions

> **Written 2026-12-10,** after 15c. 15b is built in three parts, each with its own gate: **15b-1** reads the results, **15b-2** adds the people's commands, **15b-3** adds reason codes, comments and exceptions.
>
> **15b-1 as built (2026-12-10):** [ADR-0033](../adr/0033-matching-results.md) records decision 1, with two changes: a group's members and an item's moves carry their entity too, and the read path reads stored dates, ints and timestamps ([stage-15b1-summary.md](stage-15b1-summary.md)).
>
> **15b-2 as built (2026-12-10):** [ADR-0034](../adr/0034-matching-commands.md) records decisions 2 to 4, with five changes: a rejected group is `rejected`; hold and release need no second person; a failed run's commands wait for the next run; the app checks a command when it is made as well as the run when it applies it; and a match by hand that leaves a difference always waits for a second person ([stage-15b2-summary.md](stage-15b2-summary.md)).
>
> **15b-3 as built (2026-12-10):** [ADR-0035](../adr/0035-matching-reasons-comments-exceptions.md) records decision 5, with three changes: the threshold counts from the item's transaction date, not from when it was first seen; reason codes may be for any of the six commands, and the match set says which must give one; and an exception may also be looked into, and a resolved one opened again ([stage-15b3-summary.md](stage-15b3-summary.md)).

1. **Results through the read path,** for one match set in one entity, with `matching.read`. The read path queries one table at a time, so `match.items` gains its current version's fields: the entity, currency, amount, dates, references and text a person reads. Every run writes them with the item (a `ddl_apply` migration adds the columns), and the read path reads results as it reads the ledger, on both of its backends.
   - `GET /api/v1/matching/sets/{id}/items?entity_id=`: the items, filtered by side, status, currency, dates, amounts and text, sorted, a page at a time by cursor, with the count and the total by currency of everything the filter finds.
   - `GET /api/v1/matching/sets/{id}/groups?entity_id=&status=`: the groups (the suggestions waiting, the live matches, the broken and superseded), each with its rule, type, difference and member count.
   - `GET /api/v1/matching/groups/{group_id}?match_set_id=`: a group's members as each version was matched, and `GET .../items/{item_id}/history`: an item's versions and its state log.
   - On the match set's page: its suggestions, its matches and its open items, as lists that page; the workspace (15d) puts both sides side by side later.
2. **Commands, as the roadmap designed them (D6):** recorded in Postgres with their audit events, and applied to the lake by the match set's single writer, the next run.
   - **Confirm or reject a suggestion:** a confirmed group stays matched for good (`confirmed`); a rejected one is superseded, and its items are held for a person.
   - **Match by hand:** items of the match set's sides, open or held, each named with the version the person saw. The group is `manual`, with its difference recorded.
   - **Unmatch a live group:** automatic, confirmed or manual. Its items reopen, held for a person, so the next run doesn't make the same match again.
   - **Hold and release:** an open item set aside from automatic matching, with a reason; released, the next run may match it.
   - Each command names the items as the person saw them (their versions). The run re-checks that each item is still in the state the command expects and its version is unchanged; if not, the command is refused with the reason, and nothing of it is applied.
3. **A run applies the commands first,** in the order they were made, then runs the waterfall over what is left open and not held, as 15a does.
   - A command started when no run of its match set and entity is in progress starts one; otherwise it waits for the next.
   - The job's result names each command's outcome: applied, or refused with its reason. The app records it when it settles the run, and the command's audit event follows.
   - A held item keeps its hold across runs until a person matches it, or releases it, or its source corrects it (a correction reopens it, as in 15a).
4. **Separation of duties.**
   - Commands need `matching.command`: match preparers and controllers of the entity.
   - A manual match whose difference is not zero, and unmatching a confirmed or manual group, wait for a second person with `matching.approve` (match approvers and controllers), never the one who asked. Only then does a run apply it.
   - Both limits are the match set's own (`manual_match` in its specification): the largest difference a manual match may have, whether it must be in one currency, and whether every manual match needs a second person.
5. **Reason codes, comments and exceptions (15b-3).**
   - A match set's reason codes are configuration: each with its label and the commands it applies to (manual match, unmatch, reject, hold). A command that needs a reason takes one of them.
   - Comments on items and groups are Postgres rows, audited, and shown beside them.
   - An exception is an item left open past the match set's threshold (days since it was first seen). Exceptions are kept in Postgres from each run's results, with an owner, a status (open, investigating, resolved) and a resolution. They are listed by owner, and assigned and resolved with an audit event.
6. **In the browser suite with axe:** a suggestion confirmed and another rejected, a manual match approved by a second person, a group unmatched, each applied by the next run and read back.

## Gate 15b (outline)

- The stand-in: commands applied first, refused when the state or a version changed, holds kept across runs, the waterfall never remaking an unmatched match. Every command's outcome in the result line; a rerun writes nothing.
- The app: the read path's queries held to the reference evaluator; the commands' API with idempotency, separation of duties, audit events and the authorization matrix; a run started by a command.
- On the stack: a command applied end to end and read back.
- Regression: every earlier gate's steps.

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
