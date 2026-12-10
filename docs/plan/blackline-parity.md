# BlackLine parity: what Closewise has, what it lacks, and the stage that closes each gap

Written on 2026-12-10, when you set the direction: Closewise replaces BlackLine, so it needs every BlackLine feature, on screen and through an API. This analysis compares the two module by module, and orders the stages after Stage 14 (the design system and shell).

**Sources.** BlackLine's public API specifications, served to anonymous visitors on its developer portal (https://developer.blackline.com/apis), and its public product pages (https://www.blackline.com/products/). Its product documentation needs a customer login, so screen-level behaviour comes from public pages and partners' walkthroughs. The research notes behind this analysis stay private, in `research_notes/` (rule 5). BlackLine's own names for things are used where a finance team knows them (match set, pass rule, data source, reason code, automated journal definition, supporting item), because the people moving from BlackLine will look for them.

**How to read the tables.** Each row is a BlackLine capability, in our words, then what Closewise has now:

- **Built:** in the platform, through the API and on screen.
- **Partly:** in the model and the API but not on screen, or a simpler form of it.
- **Missing:** not there.

The last column is the stage that closes the gap.

## Where BlackLine's building blocks are in Closewise today

You asked where the match set, the pass rules and the automated journal definitions are. They exist, but only as configuration:

- **Data sources, match sets and their pass rules** are maker-checker configuration (Stage 5's configuration API). Authors write them as JSON under Administration, Configurations, and approvers approve them there. Stage 3's reference matcher runs them, and it scored no false automatic match and full recall on the sample data. But nothing runs a match set on the stack yet, and none of it is built on screen. That is why the walkthrough didn't show them.
- **Automated journal definitions** are configuration as well, of one kind: event-driven. An accounting event (an order paid, a payout sent) is turned into journal lines by a definition's line templates, with accounts looked up in account mappings. The journaling stand-in runs them, and the journals go straight to the ledger. BlackLine's other kinds, journals from matching results and from reconciliation items, aren't built, and there is no builder screen.
- **The model is close to BlackLine's, and ahead of it in places.**
  - Pass rules already cover one-to-one, one-to-many, many-to-one and many-to-many matching, netting within one side, and chains.
  - Tolerances cover amount, date (in business days), text (including fuzzy), sign and currency (including converted amounts).
  - In-transit rules play the part of BlackLine's unmatched filtering.
  - A rule can search combinations of items whose total matches one item, like BlackLine's dynamic grouping.

The gaps are what a person does with the model: building it on screen, running it, working the results, and feeding reconciliations and journals from them.

## 1. Transaction Matching (Stage 15)

| BlackLine capability | Closewise now | Stage |
|---|---|---|
| Data sources: a typed table per feed, with its columns, a unique key, and designations (date, amount, account) | **Partly.** A data source maps a landing table's columns to the canonical item through expressions, with an identity key, a filter, a sign convention and incremental reads. Written as JSON; no builder. | 15c |
| Data source rules: ordered filter-and-set rules that enrich rows | **Missing.** Mappings can compute columns, but there are no ordered conditional assignments. | 15c |
| Getting data in: file uploads, an API that pushes rows (with an import record and its rejects), scheduled imports | **Missing.** Data lands in Databricks landing tables only, by the platform's founding constraint. You decided on 2026-12-10: a data source is an uploaded file or a table in Databricks; rows aren't pushed one by one through the API. | 15e |
| Match sets: sources, scope, entity, account, owners, schedule | **Partly.** In the model: up to three sources, each with a scope, entities, preparer and reviewer, manual or daily schedule. JSON only; nothing runs it. | 15a, 15c |
| The match set library: counts by status, last and next run, clone, export, groups of match sets | **Missing.** | 15d |
| Pass rules: match keys, tolerances, grouping, order, automatic or suggested | **Partly.** The model covers all of it, and more (fuzzy text, business-day windows, currency conversion, chains). No builder; a rule can't be switched off or cloned on its own (a new match set version changes it). | 15c |
| Manipulations (left, right, mid, upper, lower, date format, absolute, round, inverse) | **Partly.** The expression catalogue has substring, upper, lower, trim, normalize, date parsing, absolute and negation; rounding is missing. | 15c |
| Unmatched filtering (setting in-transit items aside) | **Partly.** In-transit rules in the model; nothing runs them. | 15a |
| Manual match criteria: what people may match by hand | **Missing.** | 15b |
| Reason codes, on matches and on exceptions | **Missing.** | 15b |
| Running a match set, on demand or on a schedule, with its job status | **Missing.** Designed: a stand-in job on the reference matcher, as journaling's. | 15a |
| Statuses: open, matched automatically, suggested, matched by hand, partly matched, set aside | **Partly.** The matching tables hold them; nothing writes them yet. | 15a, 15b |
| The workspace: both sides filtered and searched, saved views, match and unmatch by hand, accept or reject suggestions, comments, action items | **Missing.** | 15b, 15d |
| From the workspace: a reconciliation item, or a journal, made from selected items | **Missing.** | 15e |
| Feeding reconciliations: a data source mapped to an account, items carried as supporting items, in-transit items carried into the period | **Missing.** | 15e |
| Feeding journals: automated journal definitions of the matching kind (by match status, reason code, rule; variance journals) | **Missing.** | 16 |
| Matching suggested by AI, with a confidence score and its reasoning | **Missing.** | Needs your decision 3 |
| Very high volumes (billions of transactions a month) | **Partly.** The Spark engine is the design for volume; its rule compiler stays unwritten in these sessions (rule 9), so the stand-in serves sample volumes. | After rule 9 lifts |

## 2. Journal Entry (Stage 16)

| BlackLine capability | Closewise now | Stage |
|---|---|---|
| Journal templates: header and line columns, required fields, allowed accounts, line limits, attachments required above an amount | **Partly.** All in the model and enforced. Written as JSON; no template builder. | 16 |
| Workflow scenarios: approvers chosen by amount, entity and other fields | **Partly.** The approval matrix: thresholds by level and currency, up to 200 routing rules, risk scoring, reminders. JSON only. | 16 |
| Journals keyed in a grid, validated before submission | **Built.** | 14a (moving to the new design) |
| Journals imported from a spreadsheet | **Built.** Auto-certifying the rows that pass validation is missing. | 16 |
| Recurring journals | **Built.** | 14a |
| Automated journal definitions from events (data in, journals out) | **Partly.** Event-driven definitions run in the journaling stand-in; no builder screen. | 16 |
| Automated journal definitions from matching results and from reconciliation items | **Missing.** | 16 |
| A definition's journals reviewed before posting, or posted directly; period logic (which period a journal books in) | **Missing.** Generated journals post to the ledger directly. | 16 |
| Definitions exported and imported, to promote them between environments | **Partly.** Configuration is versioned JSON with a content hash; no export or import step. | 16 |
| Batches: related journals approved and posted together, never partly | **Built.** | 14a |
| Approval levels, rejection with a reason, recall, reversal, automatic reversal | **Built.** | 14a |
| Comments and hyperlinks on a journal; email to the next approver | **Partly.** Attachments and in-app notifications; no comments, links or email. | 16 |
| Posting to the ERP: check before posting, post, reverse, through a web-service connector or a file extract | **Partly.** Journals post to the ledger in Databricks; an ERP confirms through `POST /posting/status`. No connector and no extract. | 16, then 22 (Workday first, decided on 2026-12-10) |

## 3. Account Reconciliations (Stage 17)

| BlackLine capability | Closewise now | Stage |
|---|---|---|
| A reconciliation per account and period: prepare, review, approve, send back, reopen, reassign | **Built.** | 14b (moving to the new design) |
| Supporting items in classes (required adjustment, timing, list component), with ages | **Built.** Three kinds, four age buckets. | 14b |
| Thresholds for the unexplained difference | **Partly.** An amount per currency; a percentage is missing. | 17 |
| Automatic certification | **Partly.** Zero balance, no activity, and within tolerance of last period. BlackLine's matching-driven criteria (bank reconciliation matched, in-transit items agree) wait for Stage 15. | 17 |
| Risk rating, frequency, a further approver for high risk | **Built.** | 14b |
| Balances refreshed from the ledger, and from subledgers | **Built.** The supporting-balances job reads stored value, seller payables and the PSP balance. | 14b |
| Templates: bank, subledger, amortizing (prepaid), accrual | **Partly.** Entered and subledger-fed only; no amortization or accrual schedules, no bank template. | 17 |
| Action plans on required adjustments | **Missing.** | 17 |
| Certification checklists and statements | **Missing.** | 17 |
| Account groups (one reconciliation for several accounts) | **Missing.** | 17 |
| Daily reconciliations; reconciliations of quantities, not money | **Missing.** | 17 |

## 4. Task Management (Stage 18)

| BlackLine capability | Closewise now | Stage |
|---|---|---|
| A close checklist each period, with due dates counted in business days from period end | **Built.** | 14b |
| Dependencies between tasks; automatic tasks checked by the system | **Built.** | 14b |
| Preparer and reviewer, send back, reopen, reassign; reminders and escalation | **Built.** | 14b |
| Holiday calendars and time zones | **Partly.** Due dates count business days from the platform's calendars, and dates follow each entity's time zone; a calendar can't yet be chosen per entity on the checklist. | 18 |
| A hierarchy of tasks (groups and sub-tasks) | **Missing.** | 18 |
| Tasks that depend on reconciliations and journals | **Partly.** Automatic tasks check that journals are settled, suspense is clear, the GL balances and ties to the ERP, flux is reviewed and reconciliations are certified. A task can't yet wait on one particular reconciliation or journal. | 18 |
| Time expected against time taken | **Missing.** | 18 |
| Comments that carry forward, and documents on a task | **Missing.** | 18 |
| Lists of what the auditors asked for (PBC lists) | **Missing.** | 18 |

## 5. Variance Analysis (Stage 19)

| BlackLine capability | Closewise now | Stage |
|---|---|---|
| Rules for which movements need an explanation: amount and percentage thresholds, by account type, with overrides | **Built.** | 14b |
| Explanations and their review | **Built.** | 14b |
| Comparisons beyond the prior period (prior year, budget, forecast) | **Missing.** | 19 |
| Variance groups (accounts analysed together) and routing to the people who explain them | **Missing.** | 19 |

## 6. Intercompany (Stage 20)

| BlackLine capability | Closewise now | Stage |
|---|---|---|
| Creating intercompany transactions: cross-charges, allocations, invoices, the journals on both sides | **Missing.** | 20 |
| Balancing and resolving: matching across entities and currencies, disputes, corrections | **Partly.** A match set can be of the intercompany kind in the model; nothing else. | 20 |
| Netting and settlement: multilateral netting, payment instructions, FX postings | **Missing.** | 20 |

## 7. Reports and dashboards (Stage 21)

| BlackLine capability | Closewise now | Stage |
|---|---|---|
| Dashboards: certification status, items past due, unreconciled balances, with drill-down | **Partly.** Home's dashboard (14a); drill-down from the ledger to its lines. | 21 |
| Financial statements and the trial balance, drilled to journals and reconciliations | **Partly.** Trial balance, roll-forward and lines; no statements. | 21 |
| Reports run on demand or on a schedule, exported as CSV, PDF or Excel | **Missing.** | 21 |
| Evidence for auditors | **Built.** The period's evidence pack, with the audit chain's verification. | 14c |

## 8. Platform and administration

| BlackLine capability | Closewise now | Stage |
|---|---|---|
| Entities, periods, currency rates, users | **Built.** | 14c |
| Roles, each scoped to entities | **Built.** Roles are granted to people or to the identity provider's groups (13a), each in an entity or everywhere. | 14c |
| Teams and team levels | **Missing.** Groups cover part of it. | 22 |
| Segregation of duties, delegation, access reviews, leavers | **Built.** | 14c |
| An audit trail no one can change | **Built.** A hash chain, verified on demand. | 14c |
| Locks on closed periods | **Built.** | 14b |
| Connectors to ERPs (SAP, NetSuite, Oracle, Workday), and SFTP | **Missing.** | 22: Workday first (decided on 2026-12-10) |
| AI agents (preparing reconciliations, explaining variances, suggesting matches) | **Missing.** | Needs your decision 3 |

## 9. The public API

BlackLine's API is REST, with JSON for its newer resources and tab-separated rows for its older imports. Tokens come from an OAuth password grant that uses a person's API key. It has 24 specifications, and they publish rate limits and a deprecation policy. Its public API doesn't reach everything: there is no way to list or work matching transactions, to prepare or certify a reconciliation, or to read tasks (the tasks API only writes), and there are no webhooks.

Closewise's API is the product's own API: every screen is built on it, so everything a person does can be done through it. That puts it ahead of BlackLine's in reach. Its gaps:

| Capability | Closewise now | Stage |
|---|---|---|
| REST and JSON under `/api/v1`, described by OpenAPI | **Built.** 229 paths. | Each stage adds its module's |
| Paging, problem details for errors, idempotency keys, ETags for concurrency, correlation ids | **Built.** | |
| Access for integrations: a service account with its own token (OAuth client credentials) | **Missing.** People sign in through the Apps proxy; machine clients were planned for Stage 13 and not built. | 22 |
| Bulk ingestion of rows into a data source, with an import record and its rejects | **Missing.** | 15e: a file uploaded through the API, with its import record and rejects (decided on 2026-12-10) |
| Webhooks: events sent to subscribers (a match run finished, a journal posted) | **Missing.** The outbox already records events. | 22 |
| Report exports through short-lived download links | **Missing.** | 21 |
| Published rate limits and a deprecation policy | **Partly.** The app sheds load under pressure; no published limits or policy. | 22 |

## The stages after Stage 14

| Stage | What it builds |
|---|---|
| **15, Transaction Matching** | 15a running match sets; 15b results and commands (manual matching within the criteria, unmatching, suggestions accepted or rejected, reason codes, setting items aside, comments, exceptions with an owner); 15c the builders (data sources, match sets, pass rules, on screen); 15d the matching workspace and the match set library; 15e getting data in, and feeding reconciliations |
| **16, Journal Entry** | Builders for templates, the approval matrix and automated journal definitions; definitions from matching results and from reconciliation items; review before posting and period logic; comments and links; export and import of definitions; the ERP posting adapter (check, post, reverse) and file extracts |
| **17, Account Reconciliations** | Templates (bank, amortizing, accrual), percentage thresholds, matching-driven auto-certification, action plans, certification checklists, account groups, daily and quantity reconciliations |
| **18, Task Management** | Task hierarchy, dependencies on reconciliations and journals, time tracking, comments and documents, PBC lists, calendars per entity |
| **19, Variance Analysis** | Comparison bases (prior year, budget), variance groups, routing |
| **20, Intercompany** | Create, balance and resolve, net and settle |
| **21, Reports and dashboards** | Dashboards with drill-down, statements, scheduled reports, exports |
| **22, The API for integrations** | Service accounts, webhooks, published limits and deprecation policy, teams; the Workday connector first |

Each stage builds its screens in the new design and its API together, with the browser suite and axe, as Stage 14 does.

## Decided on 2026-12-10

1. **Getting data into matching.** A data source is either a file uploaded to Closewise (on screen, or through the API
   as a file) or a table already in Databricks. Rows are not pushed one by one through the API. An uploaded file lands
   in a table Closewise owns in Databricks, so the platform's founding constraint holds, and each upload gets its own
   import record, with its rows and its rejects. Built in 15e.
2. **ERP connectors.** Workday first. Until the real inputs arrive (rule 14), Stage 16 builds the posting adapter
   (check, post, reverse) against a stand-in, and the file extract; Stage 22 the Workday connector.
3. **The rest of BlackLine's suite** (consolidation, compliance testing, invoice-to-cash) is not required: the stages
   above, the close's modules, are the scope.
4. **New packages for the design:** the Inter typeface and the Tabler icons may be added where the work needs them
   (CLAUDE.md rule 3).

## Needs your decision

1. **AI assistance.** BlackLine's agents suggest matches, draft reconciliations and explain variances, each with a
   confidence score and its reasoning. Building them needs a model provider, which means a new service and new
   packages. Should it be in scope, and if so, which provider?
