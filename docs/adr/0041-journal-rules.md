# ADR-0041: journal rules

Status: proposed with Stage 16b-1. Date: 2026-12-10. Implements 16b of [stage-16-plan.md](../stages/stage-16-plan.md) ("16b decisions", as detailed on 2026-12-10), part by part: this record covers 16b-1, the rule as configuration, and 16b-2 and 16b-3 add to it.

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

## Consequences

- A rule reads a match set or a profile set by id. A match set renamed, or a profile moved to another set, needs a new rule version.
- The sample matrix now lets rule journals bypass approval. It still caps them per currency, as it caps recurring journals.
- 16b-1 makes no journal: the rule waits for 16b-2's runs.

## Changes from the plan

1. **A rejected journal releases nothing.** The plan said a rejected or cancelled journal lets its source go. Journals have no rejected status: rejection sends one back to draft, which still holds its source until it is cancelled.
2. **Rules after a matching run go through a due list and a scheduler task** (16b-2), because settling a run has no read path.
3. **Journals gain `original_period`** for a prior-period adjustment (16b-2).
4. **An open-items rule may cap the amount it books per currency**, leaving larger items open for a person.
