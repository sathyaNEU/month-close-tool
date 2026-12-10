# ADR-0041: journal rules

Status: proposed with Stage 16b-1, 16b-2 and 16b-3. Date: 2026-12-10. Implements 16b of [stage-16-plan.md](../stages/stage-16-plan.md) ("16b decisions", as detailed on 2026-12-10), part by part: 16b-1, the rule as configuration; 16b-2, running it; and 16b-3, rules on screen.

## Context

Matching and reconciliations find what the ledger still needs:

- a matched group whose two sides differ: a payment provider's fee, a rounding;
- an item left open for months that will never match: a write-off;
- a reconciliation's adjustment: an entry the preparer has found the GL needs.

Until Stage 16 a person drafted each of those journals. 15e-3 let them pick items and draft one, but someone still had to do it every time. BlackLine's Journal Entry makes these journals from rules, and either posts them directly or sends them for review.

The journal workflow's rules hold for these journals as for any other: maker-checker, separation of duties, the approval matrix, and the period's state ([ADR-0016](0016-journal-workflow.md)).

## Decision

### The rule (16b-1)

- **A journal rule is configuration** (`journal_rule`, resource `journal-rules`). It belongs to its entity, as recurring journals do: authoring, approving and activating it needs the role there. It names:
  - **what it reads**, one of:
    - `match_differences`: a match set's matched groups, active or confirmed, whose difference isn't zero;
    - `match_open_items`: a match set's items on one side still open more than a number of days after their date, up to an amount per currency if it names one;
    - `reconciliation_adjustments`: a reconciliation profile's adjustment items still listed, that no journal books or only a cancelled one;
  - **the journal it makes of each:** a template, an owner who prepares it, a description each journal starts with, header values, and two lines. The source's amount goes to the first line's account (a debit when it is positive) and the balancing line to the second, each with its dimensions and line values. They can't be the same account with the same dimensions.
  - **its period:** the source's own date, the reconciliation's period (only for adjustments), or the first open period;
  - **its posting:** `review` or `direct`.
- **The approval matrix's bypass gains `rules`.** A rule journal may skip approval only when the rule posts directly, the matrix allows it, and the journal is within the same caps per currency as recurring journals and reversals. Each such journal is flagged and listed, as bypassed journals are.
- **Saving checks** a rule against the latest live configuration:
  - Its journal is checked as one of its template's would be: the template allows both accounts, the chart has them and the dimension set's requirements are met. An issue on a line is reported at the rule's line, `/amount_line` or `/balancing_line`.
  - Its source must exist: a match set that matches in the rule's entity, or a reconciliation profile that reconciles there.
- **Activating** checks the same against active configuration. It also needs:
  - an owner who may prepare journals in the entity (`journal.prepare` through a role there, groups included);
  - for `direct`, a matrix that lets rule journals bypass approval.
- **What an active rule uses stays.**
  - A template, match set or reconciliation profile set it uses can't be retired.
  - A new version of a match set that no longer matches in the rule's entity can't be activated. Neither can a new version of a profile set that drops the rule's profile for its entity.
  - A chart that drops one of its accounts, or an entity set that drops its entity, is refused as it is for recurring journals.
- **Everywhere a kind is registered:**
  - the configuration store, its migration (0028) and bundles, which import a rule after what it reads;
  - the schema snapshots and two samples (cash reconciliation adjustments, and payment provider fee differences posting directly);
  - the UI's kinds, where a rule is edited as JSON until 16b-3's builder.

### Running a rule (16b-2)

- **A run is queued, and the scheduler runs it.**
  - A journal preparer in the rule's entity queues a run for a period (`POST /api/v1/journal-rules/{rule_id}/runs`). One run waits at a time for a rule, entity and period: asking again answers the one waiting.
  - A matching run that settles queues one, as the system, for each active rule that reads its match set in its entity, for the entity's first open period.
  - A scheduler task (`journal-rules`, at the poll interval) claims queued runs oldest first, at most five a tick, with `SKIP LOCKED`, so instances share them. It has the read path, which settling a matching run doesn't. A run left running by an instance that stopped is failed after an hour, with "queue it again".
- **Reading**, outside any transaction:
  - for differences, the match set's matched groups (active or confirmed) with a difference: two ranges of `match.groups` (below and above zero) at one version, then the day each group's match cleared, from its items at one version of `match.items`. A group in several currencies has no difference of its own and is left;
  - for open items, the side's items still open more than the rule's days before the period's end, at one version of `match.items`, up to the rule's cap per currency;
  - for adjustments, the profile's adjustment items on the period's reconciliation, from Postgres.

  A source dated after the period's end waits for a later run. A source that a live journal books (any not cancelled), or a listed reconciling item holds, is passed over. A run reads at most 20,000 candidates and books at most 500, oldest first, and says when more wait. The versions it read are on the run.
- **Making**, one source per short transaction:
  - It takes the same turn as people's hand-offs: the advisory lock per match set and entity, or the reconciliation item's row. Then it looks again, and passes over a source someone booked meanwhile.
  - The journal is made from the rule as its owner prepares it: source `rule`, with the rule's id and version. The owner must still hold `journal.prepare` in the entity; otherwise the source is skipped, with why.
  - It is linked to its source:
    - a group through `journal_match_groups` (new, insert-only), with the difference it books;
    - an item through `journal_match_items`;
    - an adjustment through its `journal_id`.
  - It is submitted and routed by the approval matrix. Under `direct`, it is approved by the bypass instead (flagged, as any bypass is) when the matrix lets rule journals skip approval and its total is within the cap.
  - A journal whose submission is refused (a document it needs, a rate not published, a route the matrix doesn't have) stays a draft with its owner, linked, and the run says why.
  - A source whose journal the checks refuse is skipped with why, and the others go on. A run lists 200 skips at most and counts them all.
- **Periods.** A journal is dated as the rule says. When that date's period no longer takes automated entries, it books on the first day of the first open period after it, as a prior-period adjustment: `original_period` names the period it belongs to. When no later period is open, the source is skipped, with why.
- **The record:**
  - `journal_rule_runs` keeps each run (it can't be deleted): its trigger (a person, or the matching run), the period, the rule's version, the versions it read, what it read, made and skipped with why, whether more wait, and its outcome.
  - A run is audited when a person queues it (`journal_rule.queue`) and when it finishes (`journal_rule.succeeded` or `journal_rule.failed`). Each journal is audited as any other.
  - Journal readers in the entity read the runs: `GET /api/v1/journal-rules/{rule_id}/runs` and `GET /api/v1/journal-rule-runs/{run_id}`.
  - The period's evidence pack carries its runs and the groups' links. Its journals carry the rule, its version and the original period.

### On screen (16b-3)

- **A rule builder** on Administration's configuration pages, beside the JSON, as 16a's builders are. It offers:
  - the source's kinds;
  - the match sets that match in the rule's entity, or the reconciliation profiles that reconcile there;
  - for open items, the side (named by its data source), the days and the caps per currency, in each currency's major units;
  - the entity's active templates;
  - each line's account from the template's, with the dimensions the chart asks of it and the template's line values;
  - the header values;
  - the dating and the posting.

  It tells what the contract would refuse before saving, and a draft goes through maker-checker as any configuration does. The owner is entered by id, with their name shown.
- **Journal rules,** a page under Journal Entry, for the people who prepare and read an entity's journals: its active rules, each in words with its latest run. A new endpoint serves it for journal readers in the entity, since they needn't read configuration: `GET /api/v1/journal-rule-summary?entity_id=`.
  - A journal preparer there runs a rule for one of the entity's open periods (Run now).
  - A rule's page lists its runs a page at a time, with what each read, made and skipped, and why. It refreshes while a run waits or runs, and links to the journals the rule made.
- **The journals list takes a rule** (`rule_id`), read from the rule's index (`journals_by_rule`), which the volume test checks with 20,000 journals.
- **A journal made by a rule says so,** with the rule's id and version and a link to its page. A prior-period adjustment says which period it belongs to.

## Consequences

- A rule reads a match set or a profile set by id. A match set renamed, or a profile moved to another set, needs a new rule version.
- The sample matrix now lets rule journals bypass approval. It still caps them per currency, as it caps recurring journals.
- 16b-1 makes no journal: the rule waits for 16b-2's runs.
- A rule's journals are its owner's. While the owner can't prepare journals in the entity, its runs make nothing and say why. A person can still book what a rule would.
- A run after a matching run is for the entity's first open period. What cleared after that period waits for a run of a later one: a person's, or the matching run after the period closes. What cleared in a period that is closed books as a prior-period adjustment.
- Journal readers see their entities' active rules, what each reads and the accounts it books to, as they see the journals the rules make. Configuration readers also see every version.
- The builder offers the profiles of each profile set's latest version. Activating checks the rule against the active configuration, so a profile only a draft set has is refused then.

## Changes from the plan

1. **A rejected journal releases nothing.** The plan said a rejected or cancelled journal lets its source go. Journals have no rejected status: rejection sends one back to draft, which still holds its source until it is cancelled.
2. **Rules after a matching run are queued runs that a scheduler task runs** (16b-2), because settling a run has no read path. The plan had a separate due list. A queued run serves the same purpose, and a person's run is queued the same way, so both are run, limited and recorded alike.
3. **Journals gain `original_period`** for a prior-period adjustment (16b-2). The migration is 0029, not the plan's 0028, which 16b-1 took.
4. **An open-items rule may cap the amount it books per currency**, leaving larger items open for a person.
