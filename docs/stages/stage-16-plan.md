# Stage 16 plan: Journal Entry

> **Written 2026-12-10,** after Stage 15. The parity analysis's Journal Entry table ([docs/plan/blackline-parity.md](../plan/blackline-parity.md), section 2) is the scope: what it marks partly built or missing. Workday is the first ERP connector (decided 2026-12-10), built in Stage 22. Until the real inputs arrive (CLAUDE.md rule 14), this stage builds the posting adapter against a stand-in, as that decision says.

Journals already go through the whole workflow: keyed in a grid or imported, routed by the approval matrix, approved at up to three levels, posted to the ledger in Databricks in runs, and confirmed by the ERP. Recurring journals, batches and automatic reversals are built. Event-driven definitions write the subledger through the `journal_ref` stand-in.

What's missing is mostly around that core:

- **The configuration is JSON.** Templates, the approval matrix and the journaling definitions are edited as text on Administration's configuration pages.
- **Nothing makes journals from the close's own results.** Matching's differences and open items, and reconciliations' adjustments, become journals only when a person drafts them, one at a time (15e-3).
- **Nothing for the people around a journal:** no comments, no links, and the next approver hears of a journal only when the first reminder comes.
- **Posting stops at the ledger:** no adapter for an ERP, no check before posting, no rejection, no file extract.
- **Configuration can't be moved** from one install to another, a test install to production say, except by retyping it.

## Five parts

- **16a, the builders and moving configuration:** journal templates and the approval matrix built on screen, in the new design, under the same maker-checker as now; configuration exported from one install and imported into another as drafts.
- **16b, journal rules:** journals made from matching results and from reconciliation items by rules people configure, each journal reviewed before posting or posted directly as its rule says, in the period its rule says, and linked to what it came from.
- **16c, posting to the ERP:** an adapter that checks journals before posting, posts them and reverses them, against a stand-in ERP; the ERP's rejections; file extracts of posted journals for ERPs without a connector; imports that submit what passes.
- **16d, comments, links and the next approver:** comments and links on a journal, and the people who may approve its next level told when it reaches them.
- **16e, the journaling definitions on screen:** event types, account mappings and automated journal definitions built on screen, with the period each journal books in stated in words, and a catalog of what they can read.

**The order:** a, b, c, d, e. The builders come first, as they did for matching: they are what people see of the configuration. 16b follows 15e-3 directly, from the same results. The posting adapter comes before Stage 22's Workday connector needs it. 16e is the largest builder (the definitions' expressions), and nothing else waits on it.

## 16a decisions

1. **A template builder** in the new design, on the template's configuration page, beside the JSON:
   - General: the id, the name, the description.
   - Header columns and line columns: a row each, with its id, label, type, whether it is required, a default (read-only columns need one), the values it allows (text columns), its longest length (text) and whether it may be negative (numbers). Rows are added, removed and moved.
   - Accounts: the account types, ranges and codes a journal may use, picked from the active chart; none means every postable account.
   - Limits: the most lines, the amount from which a document is required, the shortest description, the currencies besides the functional one, and whether journals reverse automatically.
   - The server's issues are shown on the field they name, as the matching builders show theirs (`BuilderFrame`).
2. **An approval matrix builder**, the same way:
   - Thresholds: one row per currency, with the amounts from which level 2 and level 3 approve, in the currency's units.
   - Routing rules: an ordered list, each with the entities, templates and accounts it applies to and the levels it requires at least.
   - Risk scoring: each factor's weight, the bands, the windows, the round amount and the sensitive accounts.
   - Reminders and the journals that may skip approval.
3. **Routing rules gain two conditions,** for the workflow scenarios BlackLine chooses approvers by:
   - an amount from which the rule applies, compared with the journal's functional total;
   - header column values: the rule applies when a header column holds one of the values it lists.

   A journal frozen at submit keeps the rules that matched, as now.
4. **Approvers stay roles in the entity,** granted to people or to groups (13a), with delegations. A rule that needs particular people grants a group the approver role. Named approvers per rule aren't added.
5. **Configuration moves between installs as a bundle:**
   - `GET /api/v1/configuration/export` gives the active versions of the kinds asked for, that the caller may read: each with its kind, id, version, effective date, content hash and specification, and the bundle's own hash.
   - `POST /api/v1/configuration/import` takes a bundle. It checks each item's hash against its specification and the kind's rules as saving does, then makes the next draft version of each configuration whose specification differs from the latest there, all or nothing. Unchanged ones are skipped.
   - A dry run says what an import would make. The drafts are then submitted, approved and activated in the receiving install as any other: an import never activates anything.
   - Importing needs `config.author`, and each import is one audit event naming the items and the bundle's hash. A bundle is 5 MiB and 500 items at most.
   - Administration gains Export and Import.

## 16b decisions

1. **A journal rule is configuration** (`journal_rules`, entity-scoped, under maker-checker). It names:
   - what it reads:
     - a match set's matched groups with a difference, to book the difference;
     - a match set's items open past a number of days on a side, to book them;
     - or a reconciliation profile's adjustment items without a journal;
   - the journal template, and the accounts and dimensions of its lines: the source's amount to one account, and the balancing line to another, as 15e-3's hand-off does;
   - its period, from three choices:
     - the source's own date (the group's clearing date, the item's date);
     - the reconciliation's period;
     - or the first open period;
   - and its posting:
     - `review`: the journal is submitted and routed by the matrix as any other;
     - `direct`: approved without approval, which the matrix must allow (a new `bypass.rules`, with its caps per currency). A journal above the cap is routed normally.
2. **One journal per source item or group, per rule,** never twice. The journal is linked to what it came from: matching items through `journal_match_items`, reconciliation items through their `journal_id`. A second run of the rule makes nothing for what it booked already. A rejected or cancelled journal lets its source go, as 15e-3's links do.
3. **A period that no longer takes entries** books in the first open period after it, and the journal says it is a prior-period adjustment, with the period it belongs to, as the subledger does.
4. **Running a rule:**
   - on demand by a journal preparer in the entity, for a period;
   - and, for matching rules, after each matching run of the match set settles.

   Each run is recorded with what it read, what it made and what it skipped, and audited. It reads matching results through the read path at one version, as 15e-3's refresh does.
5. **The journals' source is `rule`,** with the rule and its version on the journal, and they show on screen as made by a rule. Their preparer is the rule's owner, named in the rule, who must hold `journal.prepare` in the entity. A journal made by a rule is never approved by its owner.
6. **A rule builder** in the new design, with the template's accounts and the source's fields offered.

*Detailed 2026-12-10, before building it, in three parts, each with its own gate:*

- **16b-1, the rule as configuration.**
  - The contract (`journal_rule`, resource `journal-rules`, entity-scoped as recurring journals are):
    - It names its id, name, entity, owner, journal template and a description that each journal starts with.
    - Its source is one of:
      - `match_differences`: a match set's matched groups (active or confirmed) whose difference isn't zero;
      - `match_open_items`: a match set's items on one side still `open` more than a number of days after their date, at most an amount per currency if it names one;
      - `reconciliation_adjustments`: a reconciliation profile's adjustment items still listed, with no journal or a cancelled one.
    - Its lines: the source's amount to one account, debit when it is positive, and the balancing line to another, each with the dimensions the chart asks of it, as 15e-3's hand-off makes them.
    - Its period is `source_date`, `reconciliation_period` (adjustments only) or `first_open`.
    - Its posting is `review` or `direct`.
  - The matrix's bypass gains `rules`, under the same caps per currency as recurring journals and reversals.
  - Saving and activating check:
    - the template is live and allows both accounts, and the chart and dimensions take them;
    - the match set matches in the rule's entity, or the profile set covers it with that profile;
    - the owner holds `journal.prepare` in the entity;
    - `direct` needs the active matrix's `bypass.rules`.

    Retiring a template, a match set or a profile set is refused while an active rule uses it. The new kind goes everywhere a kind is registered: the contracts, a migration, the configuration store, bundles, schemas, samples (two), the UI's kinds and the tests.
- **16b-2, running a rule.**
  - Migration 0028:
    - journals: `source` takes `rule`; they gain the rule and its version, and `original_period` for a prior-period adjustment;
    - `journal_rule_runs`: each run's trigger, period, the versions read, what it read, made and skipped, with why;
    - `journal_match_groups`: a group's link to the journal that books its difference, insert-only like `journal_match_items`;
    - `journal_rules_due`: what a settled matching run leaves for the rules that read its match set.
  - **Reading.** Outside any transaction, through the read path, each table at one version pinned by its first read:
    - the groups with a difference (two ranges, below and above zero), then their items' `cleared_on` by group id;
    - the side's open items older than the cut-off;
    - or, from Postgres, the adjustment items.

    A run takes at most 500 sources; the rest wait for the next run, and the run says so.
  - **Making.** Each source gets its own short transaction, as recurring journals do:
    - It takes the same turn as people's hand-offs: the advisory lock per match set and entity, or the reconciliation's row.
    - It skips a source a journal that isn't cancelled already holds.
    - It creates the journal as the owner (source `rule`), links the source, and submits it to be routed. Under `direct` the journal is approved by the bypass when the matrix allows it and its total is under the cap; otherwise it is routed like any other.
    - A source whose journal the checks refuse is skipped with why; the others go on.
  - **Periods.** The source's period when it takes automated entries. Otherwise the first open period after it, dated that period's first day, with `original_period` set: a prior-period adjustment, shown as one.
  - **Triggers.**
    - A journal preparer runs a rule for a period (`POST /api/v1/journal-rules/{rule_id}/runs`); runs are listed and read back.
    - Settling a matching run leaves a due row for each active rule reading its match set in its entity; a scheduler task, which has the read path, runs them as the system.
    - Each run is one audit event, and each journal is audited as it is created.
  - The evidence pack carries the runs, and the journals' rule and original period.
- **16b-3, on screen, and the gate.**
  - The rule builder: the source and its fields, the template, the accounts and dimensions from the chart, the period and the posting.
  - A rule's runs, with Run now.
  - A journal made by a rule says so, with its version, and a prior-period adjustment says which period it belongs to.
  - The gate's tests:
    - on the stack, a matching run followed by its rule's journals;
    - in the browser with axe, a rule built on screen through maker-checker and run for a period.

  ADR-0041 and the threat model's rows follow.

Changes from the outline above:
- A rejected journal goes back to draft (there is no rejected status), so only a cancelled journal lets its source go.
- Rules after a matching run go through a due list and a scheduler task, because settling has no read path.
- Journals gain `original_period`.
- An open-items rule may cap the amount it books per currency.

> **16b-1 as built (2026-12-10):** [ADR-0041](../adr/0041-journal-rules.md) records the rule as configuration, with the four changes above. A match set's or profile set's new version that drops what an active rule reads can't be activated, as well as retired.

> **16b-2 as built (2026-12-10):** [ADR-0041](../adr/0041-journal-rules.md) records running a rule ([stage-16b2-summary.md](stage-16b2-summary.md)). The due list became queued runs: a settled matching run queues a run as a person does, and the scheduler runs both. The migration is 0029. A run reads at most 20,000 candidates and books at most 500.

> **16b-3 as built (2026-12-10):** [ADR-0041](../adr/0041-journal-rules.md) records rules on screen ([stage-16b3-summary.md](stage-16b3-summary.md)): the rule builder, a Journal rules page under Journal Entry with Run now, a rule's runs, and its journals. Two additions: the journals list takes a rule (`rule_id`), and journal readers get the entity's active rules from `GET /api/v1/journal-rule-summary`, since they needn't read configuration. The stack's test makes its rule read a match set's open items, whose payouts the sample data leaves open, rather than differences.

## 16c decisions

1. **An ERP adapter** behind three calls: check journals, post them, and reverse one. The adapter is chosen per install. The stack's is a stand-in ERP that keeps what it is sent, refuses what its rules refuse, and answers as an ERP would. Workday's is Stage 22.
2. **Checking before posting:** a posting run asks the adapter to check each journal before the job writes the ledger: that its accounts and dimensions are known to the ERP, and its period open there. A journal the ERP would refuse stays approved, with the ERP's reason on it, and the rest post.
3. **The ERP's answers:**
   - `POST /posting/status` takes a rejection beside a confirmation: a status, the ERP's message, and a link to its document, as the concept map describes ([docs/domain/blackline-concept-map.md](../domain/blackline-concept-map.md)).
   - A rejected journal shows the ERP's message and is corrected through a reversal and a new journal: the ledger keeps what it posted.
4. **File extracts** for an ERP without a connector:
   - each entity's posted journals of a period, with their lines, as CSV and as JSON lines, in a versioned layout;
   - each with a manifest: the count, the totals and the files' hashes;
   - made on demand by those who may post, listed with who made them and when, and downloaded;
   - an extract is a record: it can be made again, and each says which journals it holds.
5. **An import may submit what it creates:** the importer asks for it on the import screen, and the journals, still checked all or nothing, are submitted and routed as if each were submitted by hand.

*Detailed 2026-12-10, before building it, in three parts, each with its own gate:*

- **16c-1, the adapter, the stand-in ERP, and checking before posting.**
  - **The adapter** (`close_app.erp`) has three calls, each over many journals and idempotent by journal and revision:
    - `check`: each journal is acceptable, or refused with the ERP's code and message;
    - `post`: each is accepted with a document id and a link, or rejected with a code and message;
    - `reverse`: a document is reversed, answered the same way.

    The install chooses its adapter (`CLOSE_ERP_ADAPTER`):
    - `none`, the default: nothing is checked, and an outside feed writes documents back through `POST /posting/status`, as today;
    - `standin`, the stack's;
    - Workday's comes in Stage 22.

    Calls go out with a timeout, never inside a database transaction, and each journal's last answer is kept.
  - **The stand-in ERP:** a small service on the stack (`services/erp_standin`, FastAPI, already a dependency), with its own state:
    - its chart: the sample chart's accounts less a few, so that some journals are refused;
    - each entity's ERP periods, open or closed;
    - the documents it is sent, kept;
    - a rule that rejects journals above an amount, configurable per entity, so that a test can see a rejection after a check passed.

    It answers as an ERP would: document ids, links to them, codes and messages, the same answer to the same journal and revision.
  - **Checking before posting:**
    - A posting run asks the adapter to check its candidates before it freezes them, outside the transaction.
    - A journal the ERP refuses stays approved, with the ERP's reason and when on it, and the run lists it as skipped with why. The rest post.
    - The next run checks it again.
  - **Posting to the ERP:** with an adapter, a scheduler task sends journals posted to the GL and not yet sent.
    - An accepted journal becomes `erp_confirmed`, with its document id and link.
    - A rejected one becomes `erp_rejected`, a new status, with the ERP's message.
    - Without an adapter, the outside feed does this.
  - **The write-back** (`POST /posting/status`) takes a rejection beside a confirmation: a status, the ERP's message and a link to its document, as BlackLine's write-back has them.
  - **Correcting a rejection:** an `erp_rejected` journal is reversed in the GL, and the reversal isn't sent to the ERP, which never took the original. Its corrected copy is a new draft. The ledger keeps what it posted.
  - Migration 0030 (statuses, ERP columns, `erp_postings` keeping every call's answer), evidence pack, audit, threat rows, gate 16c1.
- **16c-2, file extracts** for an ERP without a connector.
  - An extract is a record: the entity, the period, the posted journals it holds (each id with its content hash), who made it and when, and a manifest. The manifest gives the count, the totals per currency and each file's SHA-256, in layout version 1.
  - Its files are made again from the record on download and checked against the manifest: journals and lines as CSV, and the same as JSON lines. The app holds no object-store keys and keeps no copies.
  - `POST /api/v1/journal-extracts` (`journal.post`, by those who may post), a list a page at a time, one extract, and its download as a ZIP. Each extract is audited.
  - Gate 16c2.
- **16c-3, on screen, imports that submit, and the gate.**
  - A journal shows the ERP's answer: its document with a link, or its rejection with the message, and Correct it (reverse, and a copy as a draft).
  - A posting run lists what the ERP's check refused, with why.
  - An Extracts page: make one for a period, list them, download.
  - The import screen asks whether to submit what it creates. The import is still all or nothing, and the submission too: one journal that can't be submitted refuses the import, with why.
  - The gate's tests:
    - on the stack, a run where the ERP refuses one journal and posts the rest, a rejection after posting, and its correction;
    - in the browser with axe, a rejected journal corrected, and an extract made and downloaded.

> **16c-1 as built (2026-12-10):** [ADR-0042](../adr/0042-erp-adapter.md) records the adapter ([stage-16c1-summary.md](stage-16c1-summary.md)). The adapter covers named entities (`CLOSE_ERP_ENTITIES`): on the stack EU01 goes through the stand-in and US01 keeps the outside feed. The stand-in keeps its documents in memory. Correcting a rejection uses a new copy route (`POST /journals/{id}:copy`).

> **16c-2 as built (2026-12-10):** ADR-0042's "File extracts (16c-2)" records the extracts ([stage-16c2-summary.md](stage-16c2-summary.md)). An extract takes the period's posted journals that the ERP hasn't answered for and no earlier extract holds, so each journal goes into one extract. An entity with a connector has no extracts, and the connector never sends a journal an extract holds. Reading and downloading extracts needs `journal.export`.

> **16c-3 as built (2026-12-10):** ADR-0042's "On screen, and imports that submit (16c-3)" records it ([stage-16c3-summary.md](stage-16c3-summary.md)). A journal's page shows the ERP's answer and Correct it; a posting run lists what it left out, with why; an ERP file extracts page; and an import may submit what it creates, still all or nothing. Copy is offered on every journal. 16c is complete.

## 16d decisions

1. **Comments on a journal,** from anyone who may read it: 1 to 4,000 characters, never changed or removed (the app's role can't), shown on the journal's page with who wrote them and when, and in the period's evidence pack.
2. **Links on a journal:** up to 20, each an `https` address and a label, added and removed by its preparer while it is a draft, as attachments are; the page opens them in a new tab.
3. **The next approver is told:** when a journal is submitted, and when a level approves it, each person who may approve its next level in the entity (by their roles, through groups, or as a delegate) gets a notification at once. The reminders follow as now.
4. **Email waits for a transport:** the notification is written to the outbox, so an email can be sent from it when an email service is chosen, without changing the workflow.

*Detailed 2026-12-10, before building it, in two parts, each with its own gate:*

- **16d-1, comments and links on a journal.**
  - **Comments:**
    - Anyone who may read a journal may comment on it, at any status: 1 to 4,000 characters of plain text.
    - A comment is never changed or removed. `journal_comments` is insert-only for the app's role.
    - The journal's page lists the comments, oldest first, with who wrote each and when: the first 500, and a journal with more says so.
    - Each comment is audited (`journal.comment`).
  - **Links:**
    - Up to 20 live links on a journal, each an `https://` address (2,000 characters at most) and a label (1 to 200).
    - The preparer adds and removes them while the journal is a draft, as attachments are. A removed link is kept, marked removed.
    - The page opens a link in a new tab, without the app as its referrer (`noopener noreferrer`).
    - Adding and removing are audited.
  - **Routes:**
    - `GET` and `POST /journals/{id}/comments`: reading and writing both need `journal.read`, since a comment is part of the review;
    - `GET` and `POST /journals/{id}/links`, and `POST /journals/{id}/links/{link_id}:remove` (`journal.prepare`).
  - The period's evidence pack carries both, and the page shows them in two panels.
  - Migration 0032, gate 16d1, with a browser test: a comment and a link added on screen, with axe.
- **16d-2, the next approvers told.**
  - **When:** a journal or a batch is submitted, or a level approves it.
  - **Who is told:** each person who may approve the next level in its entity, by their own roles or through a group (`effective_roles`), and each person they have delegated to for that entity and day. Not:
    - the preparer;
    - anyone who has already approved this submission;
    - anyone the workspace says is gone.
  - **How:** a notification (`approval_needed`), at once, in the same transaction as the step. The dedup key is journal, submission, level and person, so a step replayed tells no one twice. The reminders follow as now.
  - **Email waits for a transport:** each notification also writes an outbox event (`notification.email`, its aggregate the person). Its handler sends nothing until an email service is chosen, and logs that it didn't. Choosing one then changes only the handler.
  - Gate 16d2, with a stack test: a journal submitted on the stack tells its level-1 approvers, and its approval tells level 2's.

> **16d-1 as built (2026-12-10):** [ADR-0043](../adr/0043-journal-collaboration.md) records comments and links ([stage-16d1-summary.md](stage-16d1-summary.md)). The links list reads the first 200, removed links included, so a draft's history can't make it grow without end.

> **16d-2 as built (2026-12-10):** ADR-0043's "The next approvers told (16d-2)" records it ([stage-16d2-summary.md](stage-16d2-summary.md)). The helpers for who holds an action and for writing notifications moved into `close_app.journals.notices`. Home's panel is now "Notifications". 16d is complete.

## 16e decisions

1. **Builders for the journaling definitions,** in the new design:
   - event types: their sources, lookups, filters and mapping;
   - account mappings: their keys and accounts in a grid, with rows imported from a CSV file;
   - automated journal definitions: the event types, the condition, and the lines with their accounts and amounts.
   The expressions use 15c's expression input and its typechecking.
2. **A journaling catalog** (`GET /api/v1/journaling/catalog`), as matching's: the landing tables and their columns an event type may read, the event fields, and the functions.
3. **Each definition states its period in words:** the month of the event's accounting date, or the first open period after it when that month no longer takes entries, as a prior-period adjustment.
4. **The subledger still posts directly.** A journaling run's lines are the subledger's, controlled by the run: its snapshot, its totals and the tie-outs. Review before posting is for the journals rules make (16b).

*Detailed 2026-12-10, before building it, in three parts, each with its own gate:*

- **16e-1, the catalog and what the builders read.** The server's part, and the client's models, without screens yet.
  - **The journaling catalog,** `GET /journaling/catalog`, as matching's: computed from the contracts once, and readable by anyone who may read configuration somewhere (`config.read`). It holds:
    - the landing tables an event type may read, each with its columns, their types in the rule language, and the identity key a lookup into it names;
    - the event's standard fields, their types and which every source maps;
    - the declared fields' types: amounts are whole minor units, attributes text;
    - what a definition's expressions read besides an event's fields: its code and the policy switches;
    - the functions; the sides; the limits (sources, lookups, amounts, attributes, identities, event types, lines, a mapping's keys and rows); the forms of codes, names, accounts and ids;
    - the period statuses that take automated entries.
  - **What the builders pick from,** `GET /journaling/setup` (`config.read` somewhere): the latest live version of each event type, account mapping and definition, the chart's accounts and the dimension set, as the server's save checks see them. Up to 1,000 of each kind, by id, with how many there are. It gives:
    - each event type's fields, and each source's table and accounting date;
    - each mapping's keys and its number of rows;
    - each definition's event types and lines;
    - each with its version and status.
  - **Matching's uploads aren't events.** An event type can't read `landing.matching_uploads`, as a source or through a lookup, and the catalog doesn't offer it.
  - **The client's models:**
    - the three kinds read from JSON and written back as the server keeps them;
    - their problems as typed;
    - the period and the lines in words;
    - a mapping's rows read from and written to CSV. Written cells that a spreadsheet would run as a formula are guarded, as extracts' are.
  - **Problems in words:** a source's lookups, an event type's identities, a definition's lines and keys, and a mapping's rows.
  - **Tests:**
    - the app: both routes, who may read them, their bounds and contents;
    - the contracts: uploads refused;
    - Vitest: every published sample of the three kinds read and written back unchanged, with its expressions printed and read back the same; the words; CSV with quotes, commas, line breaks, a byte-order mark and the guard.
  - Gate 16e1.
- **16e-2, the event type and account mapping builders,** in the builders' frame (forms beside the JSON, problems where they are, saving held while an expression doesn't read), from a configuration's new, next-version and edit pages.
  - **An event type:**
    - its id, code and description;
    - its amounts and attributes, as lists of names checked as typed;
    - its sources, 1 to 10. Each has an id, a landing table from the catalog, and a filter. It has lookups (0 to 4: an alias, a table, and one expression for each column of that table's identity key, offered as the lookup is added). Its mapping has one expression input for each of the event's fields: the three every source maps are required, the rest optional. The inputs offer the source's columns and each lookup's (`<alias>_<column>`).
    - its identities: 0 to 20, each a name and a condition over the event's fields.
  - **An account mapping:**
    - its id, description, keys (1 to 6, each saying what its values mean) and default account, picked from the chart's active, postable accounts;
    - its rows in a grid of inputs, 50 a page, with a filter, rows added and removed;
    - rows imported from a CSV file (a header naming each key, then `account`), added to the rows or replacing them, and the rows downloaded as CSV;
    - problems shown as typed: an account not in the chart or not postable, a key combination twice, a row with the wrong number of values.
  - A browser test with axe: a mapping built on screen with rows from a CSV file, and an event type's next version built on screen, each saved as a draft and its JSON as expected.
  - Gate 16e2.
- **16e-3, the definition builder, the period in words, and the definitions on screen.**
  - **A definition:**
    - its id, name and event types, picked from the live ones;
    - its condition;
    - its lines, 2 to 40. Each has an id, a side, and an account: one from the chart, or a mapping with one expression for each of its keys, labelled with what the key means. Each also has an amount, a condition, and dimensions from the dimension set (the ones its account's type requires flagged), and a description.
    - The inputs offer the fields every chosen event type has, the event's code and the policy switches.
  - **Its period in words,** in the builder and on its page, for each event type and source: it books in the month of the source's accounting date. When that month takes no more automated entries (soft-closed, closed or locked), it books in the first open period after it, as a prior-period adjustment that keeps its own period.
  - **On a definition's page:** its lines in words ("Debit 6030 Payment processing fees (operating expense) with `amount_fee`, when …") beside the JSON.
  - **A Definitions page under Journals:** definitions, event types and account mappings, each with its status and version, what it uses and what uses it, and links to its page and builder.
  - **A stack test:** a definition as the builder writes it, taken to active, UK01 journaled with it, its lines in the ledger, then retired. No other test journals UK01. The stand-in pins an entity to the configuration it was first journaled with, so on a stack that has journaled UK01 before, the test checks those lines and journals nothing.
  - A browser test with axe: a definition built on screen, with one line's account from the chart and one from a mapping, its period in words, saved as a draft and its JSON as expected.
  - Gate 16e3. [ADR-0044](../adr/0044-journaling-builders.md) records 16e.

> **16e-1 as built (2026-12-10):** ADR-0044's "The catalog and what the builders read (16e-1)" records it ([stage-16e1-summary.md](stage-16e1-summary.md)). The setup's three kinds are read from one snapshot. A problem the server finds in a definition names the event type it was checked for, "(for PSP_FEE)", and the words keep it at the end.

> **16e-2 as built (2026-12-10):** ADR-0044's "The event type and account mapping builders (16e-2)" records it ([stage-16e2-summary.md](stage-16e2-summary.md)). A name taken out of an event type's amounts or attributes also leaves every source's mapping. The mapping builder's account cell offers the chart's codes as one types. T89 covers formulas in the downloaded CSV.

> **16e-3 as built (2026-12-10):** ADR-0044's "The definition builder, the period in words, and the definitions (16e-3)" records it ([stage-16e3-summary.md](stage-16e3-summary.md)). The page is "Journaling definitions", at `/journaling`. The stack test's definition covers UK01's card payments: one line's account from the PSP receivable mapping, the other 2020. It was run first through the reference engine on the tiny data. 16e is complete, and with it the Stage 16 plan.

## Gates (outline)

Each part has its own gate, `make gate-16a` and so on, with every earlier gate's steps as regression:

- **16a:** the builders round-trip every sample template and the sample matrix (forms to JSON and back); the routing rules' new conditions in the contract and the router; export and import (hashes checked, drafts made, unchanged skipped, all or nothing, a dry run, limits, audit); in the browser with axe: a template and a matrix built on screen through maker-checker, and a bundle exported and imported.
- **16b:** rules from matching differences, open items and reconciliation adjustments; one journal per source; the periods; review and direct posting with the bypass and its cap; on the stack, a matching run followed by its rule's journals.
- **16c:** the adapter's three calls against the stand-in; a journal refused at the check stays approved; rejections; extracts and their manifests; an import that submits.
- **16d:** comments and links, append-only and on the evidence; the next approvers told at submit and approval, delegates included.
- **16e:** the definitions' builders round-trip every sample; the catalog; a definition built on screen and run on the stack.

## Needs your decision

1. **An email service** for notifications (16d): an SMTP relay your organization runs, or a provider's API. Either is a new outbound connection from the app, and a provider's is a new package. Until then, notifications stay in the app.
