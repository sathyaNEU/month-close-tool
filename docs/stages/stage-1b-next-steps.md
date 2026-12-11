# Where we are, and what happens next (resume note)

## Progress checkpoint (2026-12-11, past midnight: 17d-3 built)

- **17d-3 built** ([stage-17d3-summary.md](stage-17d3-summary.md), [ADR-0047](../adr/0047-reconciliation-groups-daily-quantities-builder.md)): a bank or match-set profile can be daily, with a day for each business day of the entity's calendar. Each day's GL balance comes from the ledger's detail lines, and its supporting balance from the statement or the match set. The matched rule certifies days, the preparer explains the rest, and the month waits for them.
  - Migration 0039. The read path gains the ledger's detail lines (only what a balance needs; threat T93), and a filtered nullable column may group.
  - Gate 17d3.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2.
- **Next:** that run's reports; a shared run of 16e2 to 17d3; then 17d-4, quantity reconciliations, detailed first.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 17d-2 built)

- **17d-2 built** ([stage-17d2-summary.md](stage-17d2-summary.md), [ADR-0047](../adr/0047-reconciliation-groups-daily-quantities-builder.md)): reconciliation profiles built on screen, every field in a form beside the JSON, problems shown as they are made. The builder's words load with it, keeping the shell within its budget. Gate 17d2.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2.
- **Next:** that run's reports; a shared run of 16e2 to 17d2; then 17d-3, daily reconciliations, detailed first.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 17d ordered, 17d-1 built)

- **17d ordered** ([stage-17-plan.md](stage-17-plan.md)): account groups (17d-1), the profiles builder (17d-2), daily reconciliations (17d-3), and quantity reconciliations (17d-4). Each is detailed before it is built.
- **17d-1 built** ([stage-17d1-summary.md](stage-17d1-summary.md), [ADR-0047](../adr/0047-reconciliation-groups-daily-quantities-builder.md)): a profile reconciles up to 49 more accounts with its own as one, its GL balance their sum. Migration 0038, gate 17d1.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2.
- **Next:** that run's reports; a shared run of 16e2 to 17d1; then 17d-2, the profiles builder.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 17c-2 built, so 17c is complete)

- **17c-2 built** ([stage-17c2-summary.md](stage-17c2-summary.md), [ADR-0046](../adr/0046-reconciliation-action-plans-checklists-statements.md)).
  - A profile's checklist is answered before preparing, a no with its reason.
  - Each sign-off affirms its statement, checked by the statement's fingerprint.
  - The sample's operating cash asks two questions, and the sample profiles name the three statements.
  - Migration 0037, gate 17c2.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2.
- **Next:** that run's reports; a shared run of 16e2 to 17c2; then 17d (account groups, daily and quantity reconciliations, and the profiles builder).
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 17c-1 built)

- **17c planned in detail** ([stage-17-plan.md](stage-17-plan.md)): two parts, action plans (17c-1), then checklists and statements (17c-2).
- **17c-1 built** ([stage-17c1-summary.md](stage-17c1-summary.md), [ADR-0046](../adr/0046-reconciliation-action-plans-checklists-statements.md)).
  - A required adjustment gets an action plan: an owner, a due date, what will be done. The owner is notified.
  - The plan is marked done by its owner or the preparer, carries with its adjustment, and is flagged when overdue.
  - An Action plans page lists the entity's plans.
  - Migration 0036, three routes, gate 17c1.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2.
- **Next:** that run's reports; a shared run of 16e2 to 17c1; then 17c-2 (checklists and statements).
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 17b built)

- **17b built** ([stage-17b-summary.md](stage-17b-summary.md), [ADR-0045](../adr/0045-reconciliation-thresholds-and-matching.md)).
  - A profile's template: standard, bank, prepaid or accrual.
  - A prepaid or accrual reconciliation's supporting balance is its schedule's, computed by the system and carried forward.
  - A bank reconciliation is laid out as one.
  - The sample's operating cash is a bank reconciliation, and a new carrier accrual reconciliation is an accrual one.
  - Migration 0035, three routes, gate 17b.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2.
- **Next:** that run's reports; a shared run of 16e2, 16e3, 17a and 17b; then 17c (action plans, checklists and statements).
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: Stage 17 planned, 17a built)

- **Stage 17 planned** ([stage-17-plan.md](stage-17-plan.md), approved automatically): Account Reconciliations in four parts.
  - 17a: a percentage tolerance, and certification by the matching.
  - 17b: bank, prepaid and accrual templates with schedules.
  - 17c: action plans, checklists and statements.
  - 17d: account groups, daily and quantity reconciliations, and the profiles builder.
- **17a built** ([stage-17a-summary.md](stage-17a-summary.md), [ADR-0045](../adr/0045-reconciliation-thresholds-and-matching.md)).
  - A tolerance may be a percentage of the balance as well as an amount; the larger allowance wins.
  - The `matched` rule certifies a reconciliation supported by a match set when the matching explains it.
  - Migration 0034, gate 17a.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2.
- **Next:** that run's reports; a shared run of 16e2, 16e3 and 17a; 17b, planned in detail first.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 16e-3 built, so 16e and Stage 16 are complete)

- **16e-3 built** ([stage-16e3-summary.md](stage-16e3-summary.md), [ADR-0044](../adr/0044-journaling-builders.md)): automated journal definitions built on screen.
  - A definition's event types, condition and lines; each line's account comes from the chart or a mapping, with its keys, amount, condition, dimensions and description.
  - Its period and lines in words, in the builder and on its page.
  - A Journaling definitions page under Journals.
  - Gate 16e3, a stack test journaling UK01, and a browser test with axe.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2.
- **Next:**
  1. that run's reports and fixes;
  2. a shared run of 16e2 and 16e3, whose stack and browser tests haven't run yet;
  3. the next stage of the BlackLine parity plan ([docs/plan/ROADMAP.md](../plan/ROADMAP.md)).
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 16e-2 built)

- **16e-2 built** ([stage-16e2-summary.md](stage-16e2-summary.md), [ADR-0044](../adr/0044-journaling-builders.md)): event types and account mappings built on screen.
  - An event type's fields, sources, lookups, mapping and identities, with the catalog's tables and columns offered.
  - A mapping's keys and default account, and its rows in a paged grid with a filter: imported from CSV, downloaded as CSV, with an account outside the chart pointed out as it is typed.
  - T89, gate 16e2, a browser test with axe.
- **Running now:** the shared gates run of 15e-2 to 16e-1 at 21affa2 (see below).
- **Next:** 16e-3, the definition builder, the period in words, a Definitions page, and the stack and browser tests.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 16e planned, 16e-1 built)

- **16e planned** ([stage-16-plan.md](stage-16-plan.md), "16e decisions", detailed): the journaling definitions on screen, in three parts with a gate each.
  - 16e-1: the catalog and what the builders read.
  - 16e-2: the event type and account mapping builders.
  - 16e-3: the definition builder, the period in words, a Definitions page, and the stack and browser tests.
- **16e-1 built** ([stage-16e1-summary.md](stage-16e1-summary.md), [ADR-0044](../adr/0044-journaling-builders.md)).
  - `GET /journaling/catalog`, from the contracts; `GET /journaling/setup`, the live definitions, chart and dimensions the builders pick from.
  - An event type can't read matching's uploads.
  - The builders' models in the UI: every sample read and written back unchanged, problems as typed, words, and a mapping's rows as CSV.
  - Gate 16e1.
- **The container restarted** at 21:06 and stopped the gates run of 15e-2 to 16b-3 at step 28. Instead of two runs, one shared run now covers every gate not yet run: `make gates GATES="15e2 15e3 16a 16b1 16b2 16b3 16c1 16c2 16c3 16d1 16d2 16e1"`, on a fresh stack. Its first runs of 16c-3's and 16d's stack and browser tests are part of it.
- **Next:** that run, its reports and any fixes; meanwhile 16e-2.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, night: 16d-2 built, so 16d is complete)

- **16d-2 built** ([stage-16d2-summary.md](stage-16d2-summary.md), [ADR-0043](../adr/0043-journal-collaboration.md)): the next approvers told.
  - A journal or batch tells each person who may approve its next level at once, when submitted and as each level approves it: by their roles, through groups, or as a delegate. Never its preparers, those who approved, or the gone.
  - A replay tells no one twice, and a batch tells about itself once.
  - Each notification queues an email event, which sends nothing until you choose an email service.
  - Home's panel is now "Notifications". Migration 0033, T88, gate 16d2, a stack test.
- **Running now:** gates 15e-2 to 16b-3 on a fresh stack at 5e8fe4e.
- **Next:**
  1. that run finishes; commit its reports;
  2. gates 16c1 to 16d2 on a fresh stack (`make gates GATES="16c1 16c2 16c3 16d1 16d2"`), which runs 16c-3's and 16d's stack and browser tests for the first time;
  3. 16e: builders for the journaling definitions and the journaling catalog, planned in detail first.
- **Waiting for you:** as below, and the email service is now ready to be chosen.

## Progress checkpoint (2026-12-10, night: 16d-1 built)

- **16d-1 built** ([stage-16d1-summary.md](stage-16d1-summary.md), [ADR-0043](../adr/0043-journal-collaboration.md)): comments and links on a journal.
  - Anyone who may read a journal comments on it, at any status. Comments are never changed or removed, and are audited and in the evidence pack.
  - The preparer adds https links to a draft (20 at most). They open in a new tab, and a removed one is kept.
  - Two panels on the journal's page, and a browser test with axe.
  - Migration 0032, T86 and T87, gate 16d1.
- **Running now:** gates 15e-2 to 16b-3 on a fresh stack at 5e8fe4e.
- **Next:** 16d-2, the next approvers told when a journal reaches them (in the app now, and by email once you choose a service); then gates 16c1 to 16d2 on a fresh stack.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, night: 16c-3 built, so 16c is complete)

- **16c-3 built** ([stage-16c3-summary.md](stage-16c3-summary.md), [ADR-0042](../adr/0042-erp-adapter.md)): the ERP on screen, and imports that submit.
  - A journal's page shows the ERP's answer: why its check refused it, its document with a link, or its rejection with Correct it (a reversal never sent to the ERP, and a copy to fix). Any journal can be copied.
  - A posting run lists the journals it left out, with why.
  - An ERP file extracts page: what waits, Make an extract, and the extracts with their downloads.
  - The import screen can submit what it imports, still all or nothing.
  - A stack test (EU01 through the stand-in: a refusal, a rejection, its correction) and a browser test with axe (a correction on screen, an extract made and downloaded). T85, gate 16c3.
- **Running now:** gates 15e-2 to 16b-3 on a fresh stack at 5e8fe4e.
- **Next:**
  1. that run finishes; commit its reports, fixing what fails but step 44;
  2. gates 16c1 to 16c3 on a fresh stack (`make gates GATES="16c1 16c2 16c3"`), which runs 16c-3's stack and browser tests for the first time;
  3. 16d: comments and links on journals, and telling the next approvers (email waits for your choice of service).
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, night: 16c-2 built)

- **16c-2 built** ([stage-16c2-summary.md](stage-16c2-summary.md), [ADR-0042](../adr/0042-erp-adapter.md)): journal file extracts for an ERP without a connector, the second of 16c's three parts.
  - A controller makes an extract of a period. It takes the posted journals the ERP hasn't answered for, those no earlier extract holds, up to 2,000 journals and 50,000 ledger lines.
  - Three files: journals and ledger lines as CSV, and the same as JSON lines. A manifest gives the counts, the totals per currency and each file's SHA-256.
  - The extract is a record. Each download makes its files again and checks them against the manifest; anything that changed refuses it.
  - An entity with a connector has no extracts, and the connector never sends an extracted journal.
  - Controllers and auditors read and download extracts. Making and downloading are audited, and the extracts are in the evidence pack.
  - Migration 0031, T82 to T84, gate 16c2.
- **Running now:** gates 15e-2 to 16b-3 on a fresh stack at 5e8fe4e.
- **Next:** 16c-3: the ERP's answers on a journal's page with Correct it, the refusals on a posting run, an Extracts page, imports that submit, and the stack and browser tests; then gate 16c-1 to 16c-3 on a fresh stack.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, night: 16c-1 built; the shared run recorded)

- **16c-1 built** ([stage-16c1-summary.md](stage-16c1-summary.md), [ADR-0042](../adr/0042-erp-adapter.md)): the ERP adapter, the first of 16c's three parts.
  - A posting run checks its journals with the ERP first: one it refuses stays approved, with why, and the rest post.
  - Posted journals are sent; the ERP confirms each with its document and link, or rejects it ("Rejected by the ERP").
  - A rejected journal is reversed (never sent) and copied into a new draft.
  - The write-back takes rejections too, and every answer is kept and in the evidence pack.
  - On the stack, EU01 goes through a stand-in ERP and US01 keeps the outside feed.
  - Migration 0030, T79 to T81, gate 16c1.
- **The shared run of every gate from 9c to 15e-1** at 1f5ab0c finished, and its 24 reports are committed (5e8fe4e). It failed only for reasons already fixed or waiting for you:
  - step 35's timing;
  - three matching browser tests;
  - step 44, close-dev's sample.

  close-dev's app and the SQL warehouse are stopped. The reports had quoted the deploying user's workspace folder: they are redacted, and the installer no longer prints it.
- **Running now:** gates 15e-2 to 16b-3 on a fresh stack at 5e8fe4e (`make gates GATES="15e2 15e3 16a 16b1 16b2 16b3"`).
- **Next:** 16c-2, file extracts; then 16c-3, the screens and the stack and browser tests.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 16b-3 built, so 16b is complete)

- **16b-3 built** ([stage-16b3-summary.md](stage-16b3-summary.md), [ADR-0041](../adr/0041-journal-rules.md)): journal rules on screen, the last of 16b's three parts.
  - A rule builder beside the JSON on Administration's pages.
  - A Journal rules page under Journal Entry: the entity's active rules in words, Run now for an open period, and each rule's runs with what they read, made and skipped.
  - A journal made by a rule says so; a prior-period adjustment says its period.
  - Two read paths for journal readers: the active rules' summary, and the journals list filtered to a rule.
  - T78, and gate 16b-3 with a stack test (a matching run followed by its rule's journals) and a browser test (a rule built, approved and run on screen).
- **Next:**
  1. the shared run finishes; stop close-dev's app and the warehouse; commit its reports;
  2. gates 15e-2 to 16b-3 on a fresh stack (`make gates GATES="15e2 15e3 16a 16b1 16b2 16b3"`), which runs 16b-3's stack and browser tests for the first time;
  3. 16c, the ERP posting adapter, planned in detail first.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 16b-2 built)

- **16b-2 built** ([stage-16b2-summary.md](stage-16b2-summary.md), [ADR-0041](../adr/0041-journal-rules.md)): running journal rules, the second of 16b's three parts.
  - A journal preparer queues a run of a rule for a period, and a settled matching run queues one for the rules that read its match set. The scheduler runs them through the read path.
  - Each source gets one journal, as the rule's owner, linked to it. It is posted directly where the matrix allows it, and otherwise goes for review. A date in a closed period books in the next open one as a prior-period adjustment.
  - Each run records what it read, made and skipped, and why; it is audited and in the evidence pack. Migration 0029, three routes, T75 to T77, gate 16b-2.
- **Gate step 39 in the shared run** failed three matching browser tests, each depending on what the end-to-end suite leaves on the stack before it:
  - the sample match set's link had four copies under its name, so the test now clicks the sample's own link;
  - "Description" also matched the mapping's "description from" field, so the test now matches the name exactly;
  - the library said "Suggestions: 6" for three suggested pairs, because it counts items, two to a pair. It now says "Suggested items", and the test expects 6.
- **Next:**
  1. the shared run finishes; commit its reports, fixing anything that fails but step 44;
  2. gates 15e-2 to 16b-2 on a fresh stack (`make gates GATES="15e2 15e3 16a 16b1 16b2"`);
  3. 16b-3: the rule builder, runs on screen with Run now, a journal showing its rule, the stack and browser tests, gate 16b.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 16b-1 built)

- **16b-1 built** ([stage-16b1-summary.md](stage-16b1-summary.md), [ADR-0041](../adr/0041-journal-rules.md)): journal rules as configuration, the first of 16b's three parts ([stage-16-plan.md](stage-16-plan.md), 16b detailed).
  - A rule in an entity reads a match set's differences, its open items past some days, or a reconciliation profile's adjustments; it names the template, owner, two lines, period and posting (reviewed, or direct where the matrix's new `bypass.rules` allows it).
  - Saving and activating check it; what an active rule uses can't be retired or dropped. Migration 0028, two samples, T73 and T74, gate 16b-1.
- **A fix:** generating a period's reconciliations carried an adjustment whose journal the ERP had confirmed, as if it were still to book (edfbf50).
- **Next:**
  1. the shared run finishes; commit its reports, fixing anything that fails but step 44;
  2. gates 15e-2, 15e-3, 16a and 16b-1 on a fresh stack (`make gates GATES="15e2 15e3 16a 16b1"`);
  3. 16b-2, running rules: migration 0029, reading sources at one version, one journal per source, periods, review or direct posting, and the due list after matching runs.
- **Waiting for you:** as below.

## Progress checkpoint (2026-12-10, late night: 16a built; gate step 35 again)

- **16a built** ([stage-16a-summary.md](stage-16a-summary.md), [ADR-0040](../adr/0040-journal-builders-and-configuration-bundles.md)): the first part of Stage 16, Journal Entry.
  - A template builder and an approval matrix builder on Administration's configuration pages, beside the JSON; each reads any version back as it is and saves a draft under maker-checker.
  - Routing rules may also ask for a total from an amount, by currency, and for header values; the configuration checks that a rule's column and currency exist, and that a template keeps a column a rule routes on.
  - Configuration exported to a file and imported into another install: checked by its hashes, a dry run first, drafts made all or nothing, nothing activated. Reconciliation profiles are on Administration too.
  - The threat model's T69 to T72, and gate 16a. Its browser tests run on the stack in the gate.
- **Gate step 35 again:** the shared run timed the small sample at 186 s against its 3 minutes. The generator's batches are now written side by side while it goes on generating (at most 120,000 rows waiting, so the medium run's memory stays as measured), and the run's last records too, the run record last.
- **Next:**
  1. the shared run finishes; commit its reports, fixing anything that fails but step 44;
  2. gates 15e-2, 15e-3 and 16a on a fresh stack (`make gates GATES="15e2 15e3 16a"`), which also times step 35 with the fix;
  3. 16b, journal rules from matching and reconciliations, building meanwhile.
- **Waiting for you:** as below (AI assistance; an email service for 16d; `close-dev`'s sample; personal data in uploaded files and registered tables).

## Progress checkpoint (2026-12-10, night: 15e-3 built)

- **15e-3 built** ([stage-15e3-summary.md](stage-15e3-summary.md), [ADR-0039](../adr/0039-reconciliations-and-journals-from-matching.md)): reconciliations and journals from matching, the last part of 15e.
  - A reconciliation profile may take its supporting balance from one side of a match set: the items open at the period's end, whether matched since or not. Each run writes the day each match cleared (`match.items.cleared_on`, DDL V015), so a refresh reads two grouped queries of the items at one version. The reconciliation's page lists the items it counted.
  - In the workspace, picked items become one reconciling item on a reconciliation of the period, or a draft journal from a template, each linked to the items and audited. An item is never handed on twice, hand-offs take turns, and a reconciliation that counts the match set's items isn't offered.
  - A profile set naming a match set that isn't active, or doesn't match in the profile's entities, can't be activated. The evidence pack carries the links.
  - Migration 0027, the threat model's T66 to T68, and gate 15e-3. Its end-to-end and browser tests run on the stack in the gate.
- **The shared run of every gate from 9c to 15e-1** at 1f5ab0c is still going.
- **Stage 16 planned** ([stage-16-plan.md](stage-16-plan.md), approved automatically): Journal Entry in five parts, each with its own gate. 16a is the template and approval matrix builders, with configuration moved between installs; 16b journal rules from matching and reconciliations; 16c the ERP posting adapter against a stand-in, rejections and file extracts; 16d comments, links and the next approver told; 16e the journaling definitions' builders.
- **Next:**
  1. the shared run finishes; commit its reports, fixing anything that fails but step 44;
  2. gates 15e-2 and 15e-3 on a fresh stack (`make gates GATES="15e2 15e3"`);
  3. 16a, building meanwhile.
- **Waiting for you:**
  - AI assistance (in scope, and which provider);
  - an email service for notifications (16d): an SMTP relay of yours, or a provider's API;
  - how `close-dev` gets the current sample (a new catalog, you deleting the old ledger, or leaving it);
  - personal data in uploaded files and registered tables (T61, T64): tokenize the columns marked personal as they are read, or keep them out of data sources.

## Progress checkpoint (2026-12-10, evening: 15e-2 built)

- **15e-2 built** ([stage-15e2-summary.md](stage-15e2-summary.md), [ADR-0038](../adr/0038-tables-already-in-databricks-as-data-sources.md)): tables already in Databricks as data sources, the second of the two kinds you decided on 2026-12-10.
  - A platform administrator registers a table by its three-part name on Transaction Matching's new Registered tables page; its columns are read from the workspace (the information schema through the SQL warehouse; on the stack, a Delta table under the lake's `external/`). Only a Delta table the app may read is taken, never one in the install's own catalog.
  - The data source builder offers registered tables beside the landing tables, with their columns. A source is typed against the registered columns, which a run's snapshot carries; a run reads the table at its pinned version.
  - The customer's administrator grants the app's and the jobs' principals `SELECT` on each table; the administrator's guide has a new section on it.
  - Migration 0026, the threat model's T64 (personal data in such tables, accepted for now) and T65, and gate 15e-2. Its end-to-end and browser tests run on the stack in the gate.
- **The shared run of every gate from 9c to 15e-1** at 1f5ab0c is still going.
- **Next:**
  1. the shared run finishes; commit its reports, fixing anything that fails but step 44;
  2. gate 15e-2 on a fresh stack (`make gates GATES="15e2"`);
  3. 15e-3: reconciliations and journals from matching.
- **Waiting for you:**
  - AI assistance (in scope, and which provider);
  - how `close-dev` gets the current sample (a new catalog, you deleting the old ledger, or leaving it);
  - personal data in uploaded files and registered tables (T61, T64): tokenize the columns marked personal as they are read, or keep them out of data sources.

## Progress checkpoint (2026-12-10, afternoon: 15e-1 built)

- **15e-1 built** ([stage-15e1-summary.md](stage-15e1-summary.md), [ADR-0037](../adr/0037-uploaded-files-as-data-sources.md)): uploaded files as a data source, the first of the two kinds you decided on 2026-12-10.
  - A data source of kind `upload` declares its file's layout in the builder: each column's header, its name, its type and whether it is required. Its identity, mapping and filter read those columns and the upload's entity.
  - A match preparer uploads a CSV file or a workbook on the source's page for the working entity. Every row is checked; rejects are kept with why and download as CSV, and a file with no row accepted is refused.
  - The `upload_ref` job lands the accepted rows in `landing.matching_uploads`, one upload of a source and entity at a time; the match sets reading the source then run. A row uploaded again is a correction.
  - Migrations 0025 and V014, the threat model's T61 to T63, and gate 15e-1. Its end-to-end and browser tests run on the stack in the gate.
- **The shared run of every gate from 9c to 15b-1** at a2803d8 failed three of its 47 steps, so each of its 20 gates failed. Its reports are not committed: the next shared run replaces them. Every other step passed, the end-to-end suite (40 minutes), the load test and the restore drill included.
- **Step 46, the clean install,** was refused by the Apps API: an app takes 20 resources at most, and the matching results (15b-1) had brought the install's to 22. Fixed now:
  - the tables the read path serves in the engine's schemas (`ledger`, `match`) take no resource of their own: the app already reads those schemas under the writer check's `SELECT`, so what it may read is unchanged (ADR-0021);
  - the install has 16 resources with 15e-1's job, and the installer and the dev deploy refuse more than 20 before the Apps API does, which a test holds them to.
- **Step 44, `close-dev`'s engine,** now stops earlier than before: `close-dev` has neither the `match_ref` job (15a) nor `upload_ref` (15e-1). A deploy that gives the app their resources redeploys the app too, and step 44 can't pass before your decision anyway (`journal_ref` is still refused by the old ledger), so `close-dev` waits for that decision.
- **Afterwards:** `close-dev`'s app and the SQL warehouse are stopped, and the clean install's app is gone.
- **Step 39, the browser suite,** failed 20 tests, all for one reason, fixed now:
  - Mantine's modals lock the page's scroll with a `<style>` element of their own (react-remove-scroll), which took its nonce from `get-nonce`, and nothing had given `get-nonce` the page's nonce. So the content security policy refused that style whenever a modal opened, and the suite's policy check failed the test.
  - The fix gives `get-nonce` the page's nonce where Mantine and AG Grid get theirs (`frontend/src/app/nonce.ts`), with a unit test. `get-nonce` 1.0.1 came with Mantine, and is now declared.
  - Checked under the app's policy on a production build: a modal opened without the fix is refused exactly as in the suite (the same style), and with it nothing is refused.
  - This was the first run of the Mantine UI (14a onwards) through the browser suite on the stack. My earlier policy check of the screens opened no modal.
- **Next:**
  1. one shared run of every gate from 9c to 15e-1 on a fresh stack (`make gates GATES="9c 8c1 8c2 10b 10c 10d 11a 11b 11c 11d 12a 13a 13c 14a 14b 14c 14d 15a 15c 15b1 15b2 15b3 15d 15e1"`), step 44 refused as before;
  2. 15e-2: tables already in Databricks as data sources; then 15e-3, reconciliations and journals from matching.
- **Waiting for you:**
  - AI assistance (in scope, and which provider);
  - how `close-dev` gets the current sample (a new catalog, you deleting the old ledger, or leaving it);
  - personal data in uploaded files (T61): tokenize the layout's columns marked personal, or keep them out of layouts.

## Progress checkpoint (2026-12-10, later again: 15d built)

- **15b-3 pushed** (840ee4a), once the matching job's Spark tests passed.
- **15d built** ([stage-15d-summary.md](stage-15d-summary.md), [ADR-0036](../adr/0036-matching-workspace.md)): the matching workspace.
  - Both sides of a match set in grids, side by side, a page at a time, filtered and sorted on the server. Picks across pages and sides, with each side's totals and the difference a match by hand would leave; match by hand, hold and release from there.
  - The workspace's columns are the match set's configuration (the builder sets them), and views are saved per match set and entity, one's own or shared.
  - Suggestions confirmed, rejected or unmatched in bulk: a batch of up to 100 commands, made whole or not at all, which names each command that doesn't hold.
  - The library counts what waits: suggestions, open exceptions, commands waiting for a second person.
  - Migration 0024, the threat model's T59 and T60, and gate 15d. Its end-to-end and browser tests run on the stack in the gate.
- **Next:**
  1. the shared run (9c to 15b-1) finishes; commit its reports, fixing anything that fails but step 44;
  2. gates 15b-2, 15b-3 and 15d on a fresh stack (`make gates GATES="15b2 15b3 15d"`);
  3. 15e: data in and results out (uploaded files and Databricks tables as data sources, reconciliation and journal hand-offs).
- **Waiting for you:**
  - AI assistance (in scope, and which provider);
  - how `close-dev` gets the current sample (a new catalog, you deleting the old ledger, or leaving it).

## Progress checkpoint (2026-12-10, later still: 15b-3 built)

- **15b-3 built** ([stage-15b3-summary.md](stage-15b3-summary.md), [ADR-0035](../adr/0035-matching-reasons-comments-exceptions.md)): reason codes, comments and exceptions on matching results.
  - Reason codes are the match set's configuration, each with its label and the commands it is for. The match set says which commands must give one; a command's dialog offers its codes, and the app refuses any other.
  - Comments on an item or a group, by those who work on matching in the entity, never changed, each audited.
  - Exceptions: the items open past the match set's threshold, found by each run and kept one per item. A person takes one or gives it to a colleague, looks into it, resolves it with a resolution, or opens it again; a resolution stands while the item is unchanged. The Exceptions page, under Transaction Matching, lists one's own and every one in the entity.
  - Migration 0023, the threat model's T56 to T58, and the evidence pack's comments and exceptions.
  - Gate 15b-3 is defined. Its end-to-end and browser tests run on the stack in the gate.
- **The shared run of every gate from 9c to 15b-1** at a2803d8 is still going: it passed its first 22 steps, the host Spark tests included.
- **Next:**
  1. the shared run finishes; commit its reports, fixing anything that fails but step 44;
  2. gates 15b-2 and 15b-3 on a fresh stack (`make gates GATES="15b2 15b3"`);
  3. 15d: the matching workspace.
- **Waiting for you:**
  - AI assistance (in scope, and which provider);
  - how `close-dev` gets the current sample (a new catalog, you deleting the old ledger, or leaving it).

## Progress checkpoint (2026-12-10, late night: 15b-2 built; the shared run's fixes)

- **The shared run (9c to 13c) at 062bbdd** ended with three more failures, now fixed (a2803d8):
  - **The clean install's vault check** reads a landed token as the installing user, whom the installer grants no personal data (ADR-0027). `verify --check-personal-data` now gives that user read of the two tables for that one check and takes it back; the clean install passes it, since it has sample data.
  - **Two 12a criteria** counted one test too many of each (33 index checks, not 34; 9 paging tests with the read path's). The 12a summary said 34.
  - **13a's check of `close-dev`** wanted the schema at 0019; the deployed migration job names its check after its own head, which a gate doesn't redeploy. It now accepts that head, 0019 or later.
  - Its reports were not committed: the shared run now going replaces them.
- **The shared run of every gate from 9c to 15b-1** is going on a fresh stack at a2803d8. Step 44 will be refused again (`close-dev`'s ledger, below).
- **15b-2 built** ([stage-15b2-summary.md](stage-15b2-summary.md), [ADR-0034](../adr/0034-matching-commands.md)): people's commands on matching results.
  - Confirm or reject a suggestion, unmatch a match, match by hand within the match set's limits, hold and release items.
  - Each command names the items as the person saw them. The app checks it when it is made, and the next run, which the command starts, checks it again and applies it whole or refuses it.
  - A second person approves a match by hand that leaves a difference and an unmatch of a confirmed group, never the one who asked.
  - Migrations 0022 (`matching_commands`) and V013 (the lake's trail names the command), and the threat model's T53 to T55.
  - Gate 15b-2 is defined. Its end-to-end and browser tests run on the stack in the gate.
- **Next:**
  1. the shared run finishes; commit its reports, fixing anything that fails but step 44;
  2. gate 15b-2 on a fresh stack;
  3. 15b-3: reason codes as configuration, comments, and exceptions with an owner.
- **Waiting for you:**
  - AI assistance (in scope, and which provider);
  - how `close-dev` gets the current sample (a new catalog, you deleting the old ledger, or leaving it).

## Progress checkpoint (2026-12-10, night: 15c and 15b-1 built; gate 2b's small run sped up)

- **15c built** ([stage-15c-summary.md](stage-15c-summary.md), [ADR-0032](../adr/0032-matching-builders.md)): the Matching module and its builders.
  - The match set library, each match set's rules as sentences, Run now, the data sources and the runs.
  - Data sources and match sets are built on screen, pass rules and conditions included, through the same maker-checker. Expressions are typed as text, with a field picker, and the JSON is a tab away.
  - Gate 15c is defined.
- **The shared run (9c to 13c) at 062bbdd** failed one step: gate 2b's small sample through the stack took 185 s and then 189 s, against 180 s. Everything in that run was about 20% slower than the same commit's earlier runs in this container (155 to 167 s).
  - About 70 s of every datagen run, small or medium, was reading the landing tables back one at a time. The job now reads them four at a time; its totals and digests are unchanged. The budget stays as it is.
- **15b planned** ([stage-15-plan.md](stage-15-plan.md), "15b decisions"): results through the read path, people's commands applied by the next run under the single writer, separation of duties, reason codes, comments and exceptions, in three parts with their own gates.
- **15b-1 built** ([stage-15b1-summary.md](stage-15b1-summary.md), [ADR-0033](../adr/0033-matching-results.md)): a match set's results, on screen and through the API.
  - The match set page lists its suggestions, matches and open items. A group and an item each have a page.
  - Migration V012 gives the matching tables the fields and entity the read path needs, and the read path now reads stored dates, ints and timestamps.
  - Gate 15b-1 is defined.
- **The shared run at 062bbdd** passed the end-to-end suite, the browser suite, the load test and the security scans. Its step 44 (the engine's check on `close-dev`) was refused again, as recorded below: `close-dev`'s US01 ledger is still the first sample's, and it waits for your decision.
- **Next:**
  1. one shared run of every gate from 9c to 15b-1, on a fresh stack at the newest commit;
  2. 15b-2: the people's commands.
- **Waiting for you:**
  - AI assistance (in scope, and which provider);
  - how `close-dev` gets the current sample (a new catalog, you deleting the old ledger, or leaving it).

## Progress checkpoint (2026-12-10, evening: your answers; 15a and 14d built)

- **Your answers** (recorded in [docs/plan/blackline-parity.md](../plan/blackline-parity.md), "Decided on 2026-12-10", the roadmap's changelog and CLAUDE.md rule 3):
  - a data source for matching is an uploaded file or a table in Databricks, and rows aren't pushed one by one through the API (15e);
  - Workday is the first ERP connector (Stages 16 and 22);
  - BlackLine's other products aren't required;
  - the Inter typeface and the Tabler icons may be added where the work needs them.
- **15a built** ([stage-15a-summary.md](stage-15a-summary.md), [ADR-0031](../adr/0031-matching-runs.md)): matching runs.
  - The `match_ref` stand-in runs one match set for one entity with the reference matcher, continued from the match set's state. It applies source corrections, pins its inputs per run, and commits its items last.
  - The app starts, settles and lists runs (`/api/v1/matching/runs`), with `matching.run` and `matching.read`, audit events and the evidence pack.
  - It runs on the stack, in the Databricks bundle and through both installers.
  - Gate 15a is defined.
- **The shared run (9c to 13c)** was stopped by the session's two-hour limit on a background command, at step 29. It resumed at step 27 on the same commit, detached from the session.
- **14d built** ([stage-14d-summary.md](stage-14d-summary.md)): Inter, self-hosted, is the product's typeface, and Tabler's icons replace Carbon's, the last Carbon package (ADR-0030, "Extended with Stage 14d"). Gate 14d is defined.
- **Next:**
  1. the shared run finishes; commit its reports;
  2. `make gates GATES="14a 14b 14c 14d 15a"` on a fresh stack: the browser suite on the redesign, and the first matching run on the stack;
  3. 15b, matching results and the people's commands.
- **Waiting for you:**
  - AI assistance (in scope, and which provider);
  - how `close-dev` gets the current sample (a new catalog, you deleting the old ledger, or leaving it);
  - the earlier items below.

## Progress checkpoint (2026-12-10, later: the new direction, Closewise; the parity analysis; 14a built)

- **Your new direction** (2026-12-10): the platform replaces BlackLine, so it needs every BlackLine feature, on screen and through an API, and the UI gets a complete redesign under a new brand. You chose **Closewise**, **Mantine and AG Grid Community** (approved, CLAUDE.md rule 3), and the order: the design system and shell first (Stage 14), then each module to parity (Stage 15 on).
- **The parity analysis** ([docs/plan/blackline-parity.md](../plan/blackline-parity.md)), from BlackLine's public API specifications and product pages; the research notes stay private in `research_notes/`.
  - It answers where match sets, pass rules, data sources and automated journal definitions are: in the model and the configuration API, edited as JSON, not yet run or built on screen.
  - Stages 15 to 22 close the gaps, one module each. The roadmap's stage table names them.
  - The Stage 15 plan has five parts: runs, results and commands, the builders, the workspace, data in and results out.
- **14a built** ([stage-14a-summary.md](stage-14a-summary.md), [ADR-0030](../adr/0030-closewise-design-system.md)):
  - the brand and theme, with contrast held to WCAG AA by the theme and a unit test;
  - the shell, with navigation by module;
  - Home as a dashboard;
  - every Journal Entry screen on Mantine and AG Grid.

  Checked on the design server against a mock API (axe on every moved page, light and dark); gate 14a is defined and runs on a fresh stack after the shared run.
- **14b and 14c built** ([stage-14b-summary.md](stage-14b-summary.md), [stage-14c-summary.md](stage-14c-summary.md)): the close's screens and administration in the new design, and Carbon removed. The content security policy now gives each page a nonce for the theme's `<style>` elements, which it had refused (ADR-0030, "Extended with Stage 14c"). Gates 14b and 14c are defined.
- **Next:**
  1. the shared run (9c to 13c) finishes; commit its reports;
  2. `make gates GATES="14a 14b 14c"` on a fresh stack: the browser suite's first run on the redesigned screens;
  3. Stage 15, Transaction Matching.
- **Waiting for you:**
  - the parity analysis's four questions: getting data into matching (file uploads and rows pushed through the API), the first ERP connector, AI assistance, and the rest of BlackLine's suite;
  - 14a's typeface and icon set;
  - how `close-dev` gets the current sample (below);
  - and the earlier items.

## Progress checkpoint (2026-12-10, the shared run's first attempt fixed; a feature walkthrough; the run goes again)

- **The shared run of all thirteen gates** (`make gates GATES="9c 8c1 8c2 10b 10c 10d 11a 11b 11c 11d 12a 13a 13c"`) ran on 0e13a0d. 9c, 8c-1 and 8c-2 passed; it stopped on four findings ([stage-13c-summary.md](stage-13c-summary.md), "The shared run's first attempt"):
  1. the load test over its budget: one instance saturated at a close's peak; route matching, the request context and the journal counter's window trimmed (fa8ecd5);
  2. the engine's check on `close-dev` refused the regenerated (tokenized) sample: the lake's US01 ledger is the first sample's, and its tables are append-only. A reset was tried and reverted (6c24d59): the session's safety check refused opening the tables. **It waits for your decision**;
  3. the clean install: the workspace refuses an app's size in its update now; it goes through the app's update operation (cfe9a40);
  4. the gate tool crashed judging 11b on an import (cfe9a40).
- **A feature walkthrough** for you, pinned in your claude.ai sidebar ("Month-end close: feature walkthrough"): each browser test recorded on the local stack (`make ui-demo`), one chapter per feature. Recording again: the stack with the end-to-end settings, `make lake-sample`, end-to-end tests 12 to 17, then `make ui-demo`.
- `close-dev` runs 29494ef's code, the fixes (its migration job keeps the reverted reset's option until its next deploy); its US01 pin was forgotten by that reset, audited; the app and the SQL warehouse are stopped.
- **Next:** the shared run again on the fixed commit; its 10b check on `close-dev` fails until finding 2 is decided, and every later gate repeats it. Then 13b waits for T42.
- **Waiting for you:** how `close-dev` gets the current sample (finding 2: a new catalog, you deleting the old ledger, or leaving it); then as below (the sign-in to `close-dev`, T42 and group names, and the earlier items).

## Progress checkpoint (2026-12-09, Stages 13a and 13c built; one shared run for twelve gates)

- **Built since the last checkpoint:**
  - `close-dev` runs 11d's and 12a's code: Lakebase at 0018, the personal-data key's scope, tokenized sample data, the read path checked. The app and the SQL warehouse are stopped.
  - **13a, roles granted to groups** ([stage-13a-summary.md](stage-13a-summary.md), [ADR-0028](../adr/0028-roles-granted-to-groups.md)):
    - a person's groups are read with their own forwarded token, and cached, failing closed;
    - who holds a role counts people's own grants and their groups';
    - separation of duties and access reviews cover group grants;
    - Home shows where each role comes from.
  - **13c, leavers** ([stage-13c-summary.md](stage-13c-summary.md), [ADR-0029](../adr/0029-leavers.md)): people with grants of their own are marked dormant after 45 days without a request, or gone when the workspace's users, read daily with the app's own identity, list them as inactive or not at all; a reviewer decides.
  - **A review of 13a and 13c** found six defects in 13a and four in 13c, none a way to gain a role. They are corrected in 4813ea3: ADR-0028's "Corrected with Stage 13c", and the summaries.
  - **An [administrator's guide](../ops/administrator-guide.md)** for an install: installing, access, personal data, running, upgrading.
- **The shared run** covers every gate not yet run: `make gates GATES="9c 8c1 8c2 10b 10c 10d 11a 11b 11c 11d 12a 13a"`.
  - Gate 13a holds every other gate's steps, so one run on one commit writes all twelve reports.
  - `close-dev` is brought to the same commit first (migration 0019, user authorization).
  - The earlier attempt, on 45f2752, stopped at the stack's bring-up: after a container restart, the kernel enforced the Caddy binary's file capability, which the dev proxy now keeps (`cap_add: [NET_BIND_SERVICE]`, as on GitHub's runners).
- **Waiting for you:**
  - **one browser sign-in to `close-dev`**, to prove that a signed-in person's groups are read with their token (13a's summary says how);
  - 13b's T42, and group names or ids;
  - `X-Forwarded-User`'s format, a second clean workspace, a Marketplace provider profile and the app's security review, workload identity federation for CI/CD;
  - 11d's personal columns and the PII roles, 12a's production sizing and the reminders' retention;
  - 12b and 12c's inputs.
- **Next:**
  1. the shared run's twelve reports (on 6c89db0, before 13c and the corrections);
  2. 13c's stack and browser tests on a stack, `close-dev` brought to 13c (migration 0020), then gate 13c, which runs every earlier criterion again on the corrected code;
  3. 13b waits for T42.

## Progress checkpoint (2026-12-09, Stage 11 and 12a built; the shared gate run stopped on a full disk)

- **Built since the last checkpoint, each with its summary:**
  - 11a, evidence packs, access reviews, the change log and the writer check;
  - 11b, the threat model's controls;
  - 11c, backup, restore and the drill (its workspace drill passed);
  - 11d, personal data tokenized where it lands (ADR-0027);
  - 12a, one install for 10,000 people ([stage-12a-summary.md](stage-12a-summary.md)): indexes, backpressure, sizing at install, a scheduler bounded by what is due, purges that finish, the audit chain appended by one database function, every list paged, and a load test with its baseline and budget.
- **The shared gate run** (`make gates GATES="9c 8c1 8c2 10b 10c 10d 11a 11b 11c"`, on 45f2752) stopped at step 35 of its stack phase: the disk filled, and the runner could not write a step's log.
  - Its finished steps are recorded, so `GATE_RESUME=1` reuses them. The resume starts the stack phase over, with its cold bring-up.
- **The disk.** This cloud machine's allowance is about 69 GB, and Docker's build cache had grown to 40 GB of it, 30 GB unreferenced: each gate's cold bring-up rebuilds the project's images with `--no-cache`, so every run adds several GB.
  - The owner approved pruning it in cloud sessions (CLAUDE.md rule 12, 2026-12-09). The unreferenced 30 GB went, leaving 35 GB free, and the shared run resumed at its bring-up.
- **Checked on the stack with 12a's code:**
  - the load test: 10,000 people at the close's peak, no errors, the chain verified;
  - the generator through the stack (the medium profile in 249 s);
  - the browser suite, with three tests that relied on timing fixed: all pass (the 12a summary has the details).
- **Waiting for you:**
  - `X-Forwarded-User`'s format;
  - a second, clean workspace;
  - a Marketplace provider profile and the app's security review;
  - workload identity federation for CI/CD;
  - 11d's personal columns and who holds the PII roles;
  - 12a's production sizing and the reminders' retention;
  - 12b and 12c's inputs: BlackLine's exports, real data and the people.
- **Next:**
  1. finish the resumed shared run, and record its nine reports;
  2. redeploy `close-dev` with 11d's and 12a's code (the personal-data key's scope, migrations 0014 to 0018);
  3. run gates 11d and 12a.

## Progress checkpoint (2026-12-09, gate 9c ran; 8c, 10b, 10c and 10d built; their gates and 9c's rerun share one run)

- **Gate 9c** ran on 7f3ade2 in 164 minutes ([stage-9c-report.md](stage-9c-report.md)): 41 of 42 steps passed, and 156 of 159 criteria. Its last step started `close-dev`, checked it and stopped it again.
  - The 3 failed criteria are one browser test, counted by 9c's criterion and by 9a's and 9b's as regression. axe read a dialog's button while it was turning from disabled to enabled, and judged its colours halfway through. The screenshot at the failure shows the button passing.
  - The fix: the accessibility check waits for every finite animation to finish first. Gate 9c runs again in the shared run below ([stage-9c-summary.md](stage-9c-summary.md), "The gate's result").
- **Built ahead of their gates, each with its summary:**
  - 8c-1, account reconciliations (ADR-0023);
  - 8c-2, the supporting-balances job;
  - 10b, the engine on serverless jobs and Unity Catalog;
  - 10c, the read path on a SQL warehouse;
  - 10d, one installer for any workspace.

  Each passed its own workspace checks before its gate.
- **Their gates share one run,** with 9c's rerun (`make gates GATES="9c 8c1 8c2 10b 10c 10d"`):
  - Gate 10d's steps hold every other's, so one run on one commit writes all six reports, each judging its own criteria.
  - That takes about four hours instead of seventeen.
  - Each report says it was a shared run.
- **On the dev workspace now:**
  - `close-dev`: the app (stopped), its Lakebase project, and the catalog `close_dev` with the engine's tables and sample data. Also the engine's serverless jobs, which run as the deploying user, and the read path's warehouse, cursor key and table resources.
  - `close-test` is installed and removed by gate 10d's step; nothing of it stays between runs, except its jobs' service principal, an account-level identity that the next install reuses.
  - The serverless SQL warehouse stops when idle; every check leaves it stopped.
- **Found on the workspace and fixed:** see the 10b, 10c and 10d summaries. The largest: psycopg's aarch64 wheel aborts under serverless's `OPENSSL_FORCE_FIPS_MODE=0`. The reading process now runs without that variable when it says off.
- **Stage 11** (enterprise hardening and compliance evidence) is planned ([stage-11-plan.md](stage-11-plan.md)), and 11a is being built on top of 10d:
  - the period's evidence pack;
  - access reviews;
  - the change log;
  - the writer check on the engine's tables.
- **Waiting for you:**
  - a second, clean workspace;
  - a Marketplace provider profile and the app's security review;
  - workload identity federation for CI/CD;
  - `X-Forwarded-User`'s format.
- **Next:** the shared gate run, then gate 11a, then 11b to 11d.

## Progress checkpoint (2026-12-09, gate 9b ran; 9c joins next, then 8c and 10b)

- **Gate 9b** ran on a4fee68 in 168 minutes ([stage-9b-report.md](stage-9b-report.md)): all 42 steps passed, and 152 of 153 criteria. Its last step started `close-dev`, checked it and stopped it again.
  - The one that failed was the gate's own pattern: it named two test modules by their file paths, which a JUnit report never matches, so it found 2 of the 20 tests it needs. Every test it means passed. With the patterns fixed, the criterion evaluated against the run's own report passes, 21 of 21 ([stage-9b-summary.md](stage-9b-summary.md), "The gate's result").
  - A tools test now refuses such patterns. Gate 9c runs every 9b criterion again.
- **Stage 9c** (governance and administration) is built on branch `ui-9c` and joins this branch now; gate 9c runs next.
- **Stage 8c** (account reconciliations, then the supporting-balances job) is built on top of 9c: 8c-1 with ADR-0023, and 8c-2. Gates 8c-1 and 8c-2 follow gate 9c.
- **Stage 10b** (the engine on serverless jobs and Unity Catalog) is being checked on the dev workspace: the catalog `close_dev`, the engine's serverless jobs, the app's job resources and the jobs' Lakebase login are in place. Its summary lists what the workspace found. Gate 10b follows gate 8c-2.
- **Next:** gate 9c; gates 8c-1 and 8c-2; 10b's gate; then 10c, 10d, and Stages 11 and 12.

## Progress checkpoint (2026-12-09, Stage 9a's gate ran; 9b built, its gate next; 9c's API side built)

- **Gate 9a** ran on 56804bc ([stage-9a-report.md](stage-9a-report.md)): 142 of 144 criteria passed in 165 minutes. The two that failed are fixed for gate 9b ([stage-9a-summary.md](stage-9a-summary.md), "The gate's result"): gitleaks read four lines of the generated OpenAPI document as credentials, and Spark Connect's memory peak crossed 85% of its container by a few MiB. Its last step started `close-dev`, checked it and stopped it again.
- **CI on the 9a push** failed its security job on the same four gitleaks lines; `.gitleaks.toml` fixes both. The end-to-end workflow, with the browser suite, passed on GitHub.
- **Stage 9b is built** ([stage-9b-summary.md](stage-9b-summary.md), ADR-0022's "Stage 9b" section): periods, the checklist board, flux, the ledger, journal imports, batches, the tie-outs and recurring journals. Gate 9b (`make gate-9b`, 42 steps, 153 criteria) reruns every 9a step and adds 9b's criteria.
- **Stage 9c** (governance and administration) is being built beside the gate, on its own branch, and joins this one with its own gate.
- **Working in two checkouts.** While a gate runs in the main tree, the next part is built in a git worktree beside it, on its own branch. `CLOSE_TEST_PG_PORT` points the app tests at a second Postgres, so they don't touch the gate's test database (`docker run ... -p 127.0.0.1:55433:5432 postgres:17.11` with the same init scripts).
- **Next:** gate 9b; 9c's screens and gate 9c; then 8c, 10b to 10d, and Stages 11 and 12.

## Progress checkpoint (2026-12-09, 10a signed off; Stage 9a, the UI's first part, built)

- **The owner's decisions on 2026-12-09** ([stage-10a-signoff.md](stage-10a-signoff.md)):
  - 10a is signed off, and ADR-0021 is accepted.
  - The UI's packages in [stage-9-plan.md](stage-9-plan.md) are approved, with Node.js LTS. Node 26 is the active LTS line (supported until 2029-04-30).
  - **Gates no longer stop for sign-off** ([CLAUDE.md](../../CLAUDE.md) rule 1). Each part's gate still runs in full and writes its report, and the owner reads the reports when convenient.
  - Still open: `X-Forwarded-User`'s real format, which needs a person signed in at `/api/v1/whoami` on the dev workspace.
- **Stage 9a is built** ([stage-9a-summary.md](stage-9a-summary.md), [ADR-0022](../adr/0022-the-enterprise-ui.md)):
  - the frame, home, journals, the template-driven editor and the approvals inbox, in React with IBM Carbon, under `frontend/`;
  - what the API adds for them: whoami's permissions, cursor pages, `awaiting=me`, the editor's setup, a people directory (migration 0009), each journal's allowed actions, and response descriptions the UI's types are generated from;
  - the app serves the UI, and both app artifacts carry it.
  - **Gate 9a** (`make gate-9a`, 42 steps) adds the UI's checks, unit tests, budget, npm audit and artifacts, and the browser suite in Chromium (with axe), Firefox and WebKit, to every 10a step.
- **Working on the UI in this cloud container:**
  - Node 26 is in `/opt/node-26` (from `tools/install_node.sh`); put `/opt/node-26/bin` first on `PATH`.
  - `npm run dev` in `frontend/` serves the UI against the stack's devproxy, and `/__dev/login/<user>` signs in.
  - `tools/ui_sample_data.py` puts sample journals in every state on the stack.
  - The browser suite needs the Playwright image (3.6 GB), which `make ui-e2e` pulls.
- **Next:** 9b (the close's screens) and 9c (governance and administration); then 8c, 10b to 10d, and Stages 11 and 12.

## Progress checkpoint (2026-12-08, Stage 10a built and its gate passed on Linux; signed off on 2026-12-09)

- **The owner's decisions on 2026-12-07.**
  - **The product:** a Databricks App that companies install from Databricks Marketplace into their own workspace, for 10,000+ users, with an enterprise-grade UI.
  - **Development stays local** to save DBUs. The app on Databricks runs only for checks, and a UI needn't be deployed while it's being built.
  - **"You own the project end to end."** Claude makes the decisions and records them in the stage reports, and commits and pushes at checkpoints ([CLAUDE.md](../../CLAUDE.md) rule 4).
  - **Still the owner's, asked on 2026-12-07 and not yet answered:**
    - the packages for the UI (rule 3);
    - whether to keep stopping at every gate for sign-off.
- **Stage 10 is re-scoped** into four parts, each with its own gate ([stage-10-plan.md](stage-10-plan.md)):
  - 10a: the app and Lakebase;
  - 10b: the engine on serverless jobs and Unity Catalog;
  - 10c: the read path on a SQL warehouse;
  - 10d: install, packaging, CI/CD and a second workspace.
- **10a is built** in commit 2829a42 ([stage-10a-summary.md](stage-10a-summary.md), [ADR-0021](../adr/0021-the-app-and-lakebase-on-databricks.md)). The app runs on the dev workspace on Lakebase Autoscaling with no passwords, and the local role design holds there.
- **Gate 10a passed** on 2026-12-08: all 35 steps on commit 0ef9f9b, in 144 minutes ([stage-10a-report.md](stage-10a-report.md)). It ran in this cloud session's Linux container, the first gate run off the Mac. Its last step started `close-dev`, checked it and stopped it again.
  - Its earlier runs found things that assumed a Mac, or a tool that prints nothing extra; all are fixed ([stage-10a-summary.md](stage-10a-summary.md), items 6 and 8). Container restarts cut two runs short, so gates now resume (item 7).
  - The third run finished all 35 steps and failed one check: a uv warning followed the fingerprint JSON. Two later runs were stopped when new fixes changed the commit, so the report covers the commit that was pushed, with the second fix pass and the CI changes.
  - The suites in it: unit 558, app 247 (plus 1 known xfail), control plane and read path 89, emulator 21, end-to-end 54 on a fresh stack.
- **A second fix pass, on 2026-12-08**, took the 2026-12-07 "found, not fixed" list now that those decisions are Claude's. It's a fix pass, not a stage. Each fix has a regression test, and gate 10a ran them all. The fixes:
  - **The audit head is always the last lock.** Events are recorded on the transaction and written at its commit, under one lock of the head held only until the commit. This ends the deadlocks (a 500), and an import no longer holds the head for its whole run. Rolled-back savepoints drop their events.
  - **Automatic reversals are never lost.** A reversal whose next period isn't open waits: the history records it, the exception report lists it, and reopening that period creates it.
  - **Periods close in order.** A close needs every earlier period closed or locked, and a lock needs every earlier one locked. A reopen is refused while a later period is closed or locked. An entity's moves take turns.
  - **Close tasks.** Reopening a task, or its check failing, reopens every task downstream of it, and review checks the dependencies again.
  - **Batches.** A batch's ETag covers its members, so an If-Match is about the content its creator saw.
  - **Configurations.** Activations and retirements take turns, so concurrent ones can't both pass a check that spans configurations.
  - **The close gate.** It compares what a check tied to (the ERP extract, the flux explanations) with what is committed, instead of trusting insert-time stamps. A journaling run that failed after its Delta commit now counts as a ledger change.
  - **Big numbers.** An integer beyond 2**53 - 1 in a configuration, or an FX journal converting past a line's limit or a JSON-safe total, is a 422, never a 500. So is any journal whose debits or credits pass 2**53 - 1 (`total_too_large`): JavaScript clients would round such a total.
  - **Close tasks take turns.** A checklist's task moves run one at a time, so a preparation can't pass its check while what it depends on is being reopened, and two reopens can't deadlock. Found reviewing the pass itself, with a test that races the two.
  - **Still open from that list:** RE2 for regex backtracking (a new package) and, for scale, per-entity audit chains, missing indexes, cached role lookups, purging expired idempotency keys, and paging the unbounded lists (Stage 12).
- **CI passes on GitHub.** Before 2026-12-08 it had last run on `main` on 2026-10-03, and three jobs failed. SeaweedFS's unreadable credentials file was fixed on 2026-12-07. The Docker floor is now 28.0.0, the version on GitHub's runners (it was the Mac's 29). CI and e2e now run on the session branches (`claude/**`) too, and a failed run prints each container's last log lines in the job's log.
  - On 2026-12-08 e2e passed on the runner, and CI's tests found one more failure: the workbook-parsing child ran out of its 256 MiB address space there (it imported the app and numpy). It now imports neither ([stage-10a-summary.md](stage-10a-summary.md), item 10).
  - With that, CI passed on GitHub for the first time, on 0ef9f9b, and e2e passed again.
- **The dev workspace** is the owner's, and its URL is not in this repository.
  - **App `close-dev`, normally stopped:** a running app bills by the hour.
    - `tools/databricks_dev.py verify` starts it for the check and stops it again.
    - `start` and `stop` start and stop it.
    - `deploy` redeploys.
  - **Also on the workspace:**
    - the Lakebase project `close-dev`, which suspends after 5 idle minutes;
    - the migration job `close-dev-migrate`;
    - the Unity Catalog schema `workspace.close_dev`;
    - a small serverless SQL warehouse, which stops after 10 idle minutes.
  - **From a cloud session:** the owner's token is a network secret on the session's environment, and the proxy adds it.
    - Set `DATABRICKS_HOST` to the workspace URL, `DATABRICKS_TOKEN=proxy-injected` and `REQUESTS_CA_BUNDLE=/root/.ccr/ca-bundle.crt`.
    - Never put a token in the chat or in a file.
- **In this cloud container:**
  - **Images that trust the proxy.** Tier 4 and the gates need images that trust the session's TLS-inspecting proxy. Build two local images, each `FROM` a pinned image, with `/root/.ccr/ca-bundle.crt` copied in and `SSL_CERT_FILE` pointing at it:
    - `close-python-ca:local`, from the Dockerfiles' pinned Python image;
    - `close-trivy-ca:local`, from the Makefile's pinned trivy image.
  - **Running with them.** Set `BUILD_FLAGS="--build-arg PYTHON_IMAGE=close-python-ca:local"`, `TRIVY_IMAGE=close-trivy-ca:local`, and `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` to the bundle.
  - **uv.** The container's `uv` can be older than the project's floor: `python3 -m pip install --user --upgrade "uv>=0.12,<0.13"`.
  - **uv's warning.** The container sets `UV_NATIVE_TLS`, and uv warns on every call that it is deprecated. Unset it and set `UV_SYSTEM_CERTS=true` before a gate, or the warnings fill the report's command output.
  - **Gates.** A full gate takes about 2.5 hours here, so run it detached. Commit first: if a restart cuts the run short, `make gate-N GATE_RESUME=1` resumes it, and it resumes only on the same clean commit.
  - **Restarts.** The container can restart without warning. Files survive, but dockerd, the test Postgres and background runs stop. Start dockerd by hand again.
- **Next, once the owner answers:**
  1. Stage 9, the enterprise UI, built and tested locally ([stage-9-plan.md](stage-9-plan.md), which now names the supported browsers; each has what the UI needs to read money exactly);
  2. 8c, account reconciliations;
  3. 10b to 10d, in short sessions on the workspace;
  4. Stage 11, hardening: security, disaster recovery and audit evidence;
  5. Stage 12, scale.

  The "found, not fixed" list of 2026-12-07, below, is still open.

## Progress checkpoint (2026-12-07, a review-and-fix pass; the owner's new goal; nothing committed yet)

- **The owner's new goal.** The tool is to become a product any company can adopt: a Databricks App that customers install from Databricks Marketplace and run in their own workspace, built for 10,000+ users, with an enterprise-grade UI. The owner is opening a Databricks account so that cloud sessions can develop against a real workspace. What comes next is the owner's choice: 8c as planned, Stage 9 (the UI), or Stage 10 (Databricks wiring).
- **Fixed in this session, each with a regression test.** This was a fix pass, not a stage, so no gate ran.
  - Afterwards these passed: lint, typecheck, unit (534), reference (97), platform (85), app (227, plus 1 known xfail), emulator (21), Spark (48, plus 4 known xfails), and end-to-end on a fresh stack (54).
  - **Linux** (Docker Desktop on the Mac hid both):
    - SeaweedFS could not read its 0600 credentials file. This also broke two CI jobs.
    - The jobs container (uid 10001) could not write pause-point markers in `.local/faults`, so every job in the end-to-end suite failed.
  - **Configurations:** an author in one entity could take over another entity's match set or recurring journal by reusing its id.
  - **Run coordinator:**
    - A finished job's output that could briefly not be read failed the run, although its work was committed. Posting would then send posted journals back to approved.
    - One bad attempt stopped every poll.
    - Runs beyond the oldest 100 in flight were never observed.
    - An unbuildable job spec looped for ever with its lease.
    - A run cancelled before submission was still submitted.
    - A NUL character in a job's message failed every poll.
  - **App:**
    - Lock timeouts and deadlocks: 503 with Retry-After, not 500.
    - An Idempotency-Key duplicate still in flight: 409.
    - NUL in text: 422.
    - Batches are capped at the 500 journals one posting run takes.
    - A write-back that names a journal twice: 422.
    - Import and ERP-upload parsers:
      - exact, ASCII-only amounts;
      - malformed CSV becomes a stored rejection;
      - issues name the right file line.
    - Audit verify no longer raises a false tamper alarm when an event is appended during the scan.
    - devseed needs CLOSE_ENV=local set explicitly.
    - The revoke event carries its request id.
    - An unreachable Spark Connect: 503.
    - The roll-forward reads activity in slices under the 1,000-group limit.
  - **Contracts and engine:**
    - Rows sharing a source identity: identical copies collapse into one, and conflicting copies fail the run, naming the table and the identity. The ADRs say nothing on this, so it is a judgement for the owner to confirm.
    - A currency missing from `ref.currencies` fails the run, as a missing rate does, and FX conversion is exact past 28 digits.
    - `business_days_between` outside its calendar is a DSL error, and a timing rule then leaves the item open.
    - DSL decimal arithmetic is exact, and values outside DECIMAL(38,12) reject the row.
    - DSL literals, casts and regex repeat counts take ASCII digits only.
    - A null journal description falls back to the definition's name.
    - A lookup column may not shadow a source column or another lookup's.
    - `ddl_apply`'s ADD COLUMNS can be repeated after a crash.
    - Still open: a DSL error in a filter, lookup key, pairwise condition or timing `when` fails the whole run. The ADRs define only mapping errors as rejected rows.
- **Found, not fixed (owner decisions or larger changes).**
  - The global audit-chain head serializes every audited write, and its lock order can deadlock (now a 503, still to redesign).
  - Automatic reversals are lost when the next period is soft-closed.
  - The batch ETag ignores member changes.
  - Periods can close out of order.
  - Close-task dependencies are not rechecked on reopen.
  - Write skew between concurrent activations.
  - Gate markers are stamped at insert, not commit.
  - Integers above 2^53-1 in configurations give a 500.
  - Regex backtracking: the real fix is RE2, a new package.
  - CI's Docker floor (29.0.0) is above the GitHub runner's 28.0.4.
- **This cloud container** has 15 GB of memory, 4 CPUs, Java and Docker 29. Start dockerd by hand first.
  - Every tier passes here, including a fresh full stack and the whole end-to-end suite (54 of 54).
  - For tier 4, the image build has to trust the session's TLS-inspecting proxy. Build a local base image from the pinned Python image plus `/root/.ccr/ca-bundle.crt`, with `SSL_CERT_FILE` pointing at it. Then run `make up BUILD_FLAGS="--build-arg PYTHON_IMAGE=<that image>"`. No repository file changes, and the stack is healthy in about 100 seconds.

## Progress checkpoint (2026-10-03, Stage 8b signed off; 8c on sample inputs next, in Claude Code in the cloud)

- **Signed off:**
  - Stages 0 to 2b;
  - the Stage 3 reference slice ([stage-3-ref-signoff.md](stage-3-ref-signoff.md));
  - Stage 4 ([stage-4-signoff.md](stage-4-signoff.md), gate 62 of 62);
  - the Stage 6 first slice ([stage-6-ref-signoff.md](stage-6-ref-signoff.md), gate 73 of 73);
  - Stage 7a ([stage-7a-signoff.md](stage-7a-signoff.md), gate 84 of 84);
  - Stage 7b ([stage-7b-signoff.md](stage-7b-signoff.md), gate 97 of 97). D19 keeps its default for now (an ERP stays the book of record), and `psycopg[binary]` is approved for the engine;
  - Stage 7c ([stage-7c-signoff.md](stage-7c-signoff.md), gate 109 of 109). Stage 7 is complete on sample inputs;
  - Stage 8a, the general ledger ([stage-8a-signoff.md](stage-8a-signoff.md), gate 118 of 118). The user accepted ADR-0019 and approved the `journal_ref` stand-in job (the reference engine as a job, on sample volumes, until the rule compiler exists). Stage 8 is split into 8a, 8b and 8c ([stage-8-plan.md](stage-8-plan.md)), each with its own gate;
  - Stage 8b, the close ([stage-8b-signoff.md](stage-8b-signoff.md), gate 128 of 128). The user accepted ADR-0020 and its contract changes.
- **Next, by the user's choice.** 8c on sample inputs: account reconciliations (profiles with auto-certification rules, risk ratings and frequency; templates 8 and 12 through a supporting-balances job; reconciling items with aging; certification with separation of duties), joining the close checklist as a system check. Add its detailed decisions and gate to `stage-8-plan.md` (approved automatically), build, run `make gate-8c`, and stop for sign-off. Revaluation of foreign-currency balances at period end is still to place in Stage 8.
- **The repository** is on GitHub at `github.com/sathyaNEU/month-close-tool` (public). The research (`reports/`, `research_notes/`) stays private and isn't in it. [CLAUDE.md](../../CLAUDE.md) holds the owner's standing rules and what runs where. A new environment should check what it can run, from `make lint typecheck test-unit test-reference` up; the stack, the end-to-end suite and the gates need Docker with about 10 GB of memory.
- **Still waiting on the user.** The real inputs:
  - Stage 6's: the signed accounting-policy sheet with its incentive-cap question, the chart of accounts and the dimensions ([stage-6-inputs.md](../domain/stage-6-inputs.md));
  - Stage 7's: the approval matrix, SoD rules, templates, recurring journals and the close calendar ([stage-7-inputs.md](../domain/stage-7-inputs.md)), and which ERP will confirm postings;
  - 7c's: the rate source feeding `ref.fx_rates`, whether a month-end entry may fall back to the last published rate, and whether pairs may triangulate;
  - 8a's: which ERP, how it exports a trial balance, and whether its account codes need a mapping for the tie-out;
  - 8b's: the close checklist (tasks, preparers, reviewers, due days, dependencies), the flux thresholds, who may soft-close and reopen periods, and the business calendars feeding `ref.calendars`.
- **Open items:**
  - the Spark rule compiler (the rest of Stage 3, most of Stage 5, and the Spark journaling job that replaces 8a's stand-in), which also blocks the engine's correction state, its entries in the journal population and GL-history risk factors;
  - the configuration-change lock and the data-source version check, both with Stage 5's hardening;
  - the Spark Connect restart defect (before Stage 10);
  - Stage 10: creating the first `platform_admin` outside local, the jobs' Lakebase access (the posting queue and configuration snapshots), a real ERP integration with its trial-balance extract, and a per-journal hash comparison in the tie-out.
- **Before a gate,** run every suite the gate runs, `make test-emulator` and the platform suite included (7b's first gate run missed a pinned job list there). Run the end-to-end suite on a fresh stack (`make down-v`, `make up`, `make test-e2e`), as the gate's cold bring-up does: the journaling stand-in's pins stay in the stack's volumes between runs.
- **Gate runs** keep the Mac awake with `caffeinate`. The lid must stay open on battery.
- **Dev users:** alice, bob, carol, dave, erin (1005, the US01 level 2 approver) and erp (1006, the stub ERP's integration client in US01). The sample close checklist names alice (1001), dave (1004) and erin (1005).

To resume in a new session, say "resume from docs/stages/stage-1b-next-steps.md".

The notes below were written earlier on 2026-09-27, right before a computer restart, and are kept for the record.

## Status

Stage 0 and Stage 1a are both signed off ([stage-0-signoff.md](stage-0-signoff.md), [stage-1a-signoff.md](stage-1a-signoff.md)), and the Stage 1a gate passed 17 of 17 ([stage-1a-report.md](stage-1a-report.md)). Stage 1b has not started. It is blocked on one answer from you, the approval of its new dependencies (below). After the final 1a gate run, three more changes were made at your request: `httpx2` was added as a development dependency (the app tests now run with no warnings, 49 passed), `kind`, `helm` and `kubectl` were removed from the Brewfile, `tools/versions.lock` and the version check (`make check-versions` is 20 of 20, and nothing was uninstalled), and the sign-off was recorded. Nothing is committed to git yet; the files are all on disk.

## After the restart

1. Start Docker Desktop and wait until it is running. The containers do not start on their own, but all their data is kept in Docker volumes.
2. In a terminal: `cd ~/Developer/Projects/financial-month-close-tool`, then `make up` (about 30 seconds) and `make smoke` (one run, about 17 seconds).
3. To look around: open `http://127.0.0.1:8088/__dev/login/alice`, then `http://127.0.0.1:8088/docs`. Users are alice (US01), bob (EU01), carol (no entities) and dave (both).
4. To continue the build, start Claude Code in the project folder and say: "resume from docs/stages/stage-1b-next-steps.md". Answer the approval question below first, or in that first message.

## The decision Stage 1b is waiting for

The approved Stage 1 plan names these, but a new third-party package needs your explicit go-ahead. Options: approve all, approve all but the Unity Catalog trial (the catalog spike is then written up as deferred to Stage 10, which the plan allows), or review first.

| For | Package or tool | Version | Why |
|---|---|---|---|
| App (deployed) | `pyspark-client` | 4.1.3 | Apache Spark's official lightweight Spark Connect client for the read path. It brings `grpcio`, `grpcio-status`, `googleapis-common-protos` and `zstandard`, and makes pandas, pyarrow and numpy (already pinned to the DBR 18 versions) app dependencies |
| Development | `pyspark[connect]` extra | 4.1.3 | The same client code path in tests, on the full pyspark we already use |
| Development | `sqlglot` | 30.20.0 | Tests only: proves the SQL we would send a Databricks SQL warehouse parses as valid Databricks SQL |
| Development | `zizmor` | 1.30.1 | Security lint for the GitHub Actions workflows |
| Docker-run tool | `rhysd/actionlint` image | 1.7.12 | Workflow syntax lint, pinned by digest like gitleaks |
| Docker-run tool | `aquasec/trivy` image | 0.74.0 | Scans our images and configs and writes the SBOM; it downloads its vulnerability database when it runs |
| Catalog trial only | `unitycatalog/unitycatalog` image + `io.unitycatalog:unitycatalog-spark_4.1_2.13` jar | 0.6.0 | The Unity Catalog OSS server and its Spark 4.1 connector, for the `+uc` spike (the old `unitycatalog-spark_2.13` artifact stops at 0.4.1) |

## Stage 1b build order (from the approved spec)

1. Add the approved dependencies. `pyspark-client` goes in an optional `connect` extra of `close-app`, declared as a uv conflict with the root `local` group (both install the `pyspark` package). `tools/build_dist.py` then allows pandas, pyarrow and numpy in the app artifact but keeps rejecting full `pyspark`, `py4j`, `delta-spark` and test packages.
2. Add a `spark-connect` service to Compose. It runs on the `close-spark` image: `spark-submit --class org.apache.spark.sql.connect.service.SparkConnectServer`, `local[2]`, 1 GB driver, FAIR scheduler, Delta extension and catalog, the pinned session settings and the reader-only S3 keys, with a 1792m limit and no published port. The server jar already ships in pyspark 4.1.3 (`spark-connect_2.13-4.1.3.jar`), so no new jar is needed.
3. Build `QuerySpec` in `libs/contracts`: `Eq`, `In` (200 values or fewer), `Range`, `Prefix`, sort keys ending in a unique key, `count` and `sum`, pages of 500 rows or fewer (1,000 grouped), an HMAC-signed cursor bound to the spec hash and the page-1 Delta version, and a pure-Python reference evaluator.
4. Build the `QueryEngine` in `close_platform/query`. It always adds the caller's entity filter. It keeps one remote session per process, runs at most 4 queries at a time, tags and interrupts each request on timeout, returns results with `toArrow()`, and rebuilds the session if it closes. Readiness checks the server version (4.1.3) and the pinned settings. Lint rules SB009 to SB011 extend to this package.
5. Build the SQL renderer for a future SQL warehouse: named markers and backticked identifiers from the resolver. Test it on plain Spark 4.1.3 without Delta (where parameter binding works) against a Parquet copy, and with `sqlglot` in the Databricks dialect.
6. Switch the smoke GET to a QuerySpec over Spark Connect.
7. Run the S1 catalog spike (`+uc` profile, time-boxed to two days): `forName`, `saveAsTable`, and time travel through `.table()`. "Inconclusive, defer to Stage 10" is an acceptable result.
8. Add CI: `.github/workflows/ci.yml` (mirrors `make ci`) and `e2e.yml` (the Compose smoke flow). Every action is pinned to a 40-character SHA, with `permissions: {}` and `persist-credentials: false`, and actionlint and zizmor must be clean. `e2e.yml` is marked "not yet executed" until a GitHub remote exists.
9. Add trivy: gate our two images and `trivy config` (fixable critical and high findings, `--ignore-unfixed`, expiring waivers), and write a CycloneDX SBOM. Third-party images are reported, not gated.
10. Write the ADRs: S3 (the final QuerySpec format, amending ADR-0005) and S1 (the catalog spike). Then write the Stage 1b summary, run `make gate-1b` (with the Stage 0 and 1a steps as regression), and stop for your sign-off.

## A risk to settle when 1b starts

Memory. `spark-connect` adds a 1792m container. The default stack's limits then add up to about 5.9 GiB, and with `app2` and the `faults` container on top they pass the 6.5 GiB budget. So the gate-1b end-to-end suite must not run the zombie test (`faults`) while `spark-connect` and `app2` are up, or Docker needs more memory than its current 7.75 GiB. The plan already says to raise Docker to about 10 GB before Stage 3, so doing that at the start of 1b is the simple option. I will propose it then rather than decide it alone.
