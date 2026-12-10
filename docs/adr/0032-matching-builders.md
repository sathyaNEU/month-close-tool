# ADR-0032: the Matching module and its builders

Status: proposed with Stage 15c. Date: 2026-12-10. Implements 15c of [stage-15-plan.md](../stages/stage-15-plan.md) ("15c decisions"), with the changes the build made, listed at the end.

## Context

Data sources and match sets are maker-checker configuration (Stage 5), stored as JSON and validated by the server: a data source is bound to its landing table and the canonical item fields, and a match set is checked by `match_set_issues`. Until 15c the only way to make one was the configuration editor's JSON, which shows nothing of what a match set does, and the only way to read one was the same JSON. Stage 15a made match sets run; nobody could see them.

## Decision

- **A Matching module in the navigation.**
  - The match set library: each set a person may see, with its entities, sources, pass rules and active version, and its last run in each of their entities.
  - A match set's page: its active version as a reader sees it (sources and scopes, the pass rules in order with each condition as a sentence, timing rules, owners, schedule) and its runs in the entity, with **Run now** for a match preparer or controller there.
  - The data sources, each with its table, identity, mapping, filter, sign and incremental reads; and the runs of every match set in the entity.
- **The rule language in words.** Expressions stay stored as JSON trees. The builders show and take them as a small text form, which the UI reads into the tree and prints from it, exactly both ways.
  - A call is `fn(args)`, and a column is `a.amount_minor` in a rule or `amount_text` in a mapping.
  - Strings are quoted (`'C'`, a quote inside doubled), and integers, decimals with a point, `true` and `false` are written as they are.
  - Every other literal is `value as type`, such as `'2026-09-30' as date` or `null as string`.
  - A column named `true`, `false` or `null` is double-quoted.
  - The round trip is tested on every expression of the templates and the default data sources.
- **One catalog for the builders,** `GET /api/v1/matching/catalog` (for `config.read`), from the contracts. It lists the landing tables with their columns and types, the canonical item fields, the functions with their signatures, the rule kinds (and which the stand-in runs), and every choice of a condition, a rule and a schedule. The UI hard-codes none of them.
- **The builders edit a draft of the stored model.** Every builder saves through the configuration API, and its maker-checker moves are unchanged.
  - A data source: its landing table, chosen from the catalog, which starts the row identity from the table's own and the mapping from columns that share a field's name. Then each canonical field's mapping (required fields first), the filter, the sign and incremental reads.
  - A match set:
    - its name, kind, entities, owners and schedule;
    - each side's data source and scope;
    - the pass rules, added, removed and reordered. Each rule has its kind, sides, outcome, ambiguity policy, grouping keys and limits, and its conditions, each with an editor of its own kind and its sentence beside it;
    - the timing rules.
  - A field picker beside every expression offers the side's canonical fields, or the landing table's columns, so the common case needs no typing.
  - The specification as JSON is one tab away, for reading and for what the forms don't cover. It can be given back to the forms or saved as it is.
- **A draft stays what the server would read.**
  - Changing a rule's kind or sides moves every expression that names a side with it. A self-netting rule reads one side; 1:M and M:1 rules group their many side.
  - Changing a condition's mode keeps only the fields that mode takes: a tolerance per amount mode, a pattern for `regex_extract_equals`, a measure for `fuzzy`, a calendar for business days, an FX tolerance for converted currencies.
  - Ambiguous automatic matches are allowed only where they apply.
- **The server stays the judge.**
  - The builder says what it can before saving: an id's form, a calendar's name, owners who are the same person.
  - An expression whose text doesn't read holds saving up until it does, or its input goes.
  - Everything else is the server's to check. A draft that fails comes back with each problem's path, which the builder says in words ("Pass rule 2, condition 1, left").
- **Where the builders live.** `/matching/sets/new`, `/matching/sets/{id}/new?from={version}` and `/matching/sets/{id}/edit?version={version}`, and the same under `/matching/data-sources`. The configuration pages send the two kinds there for new configurations, next versions and drafts. Every other kind keeps the JSON editor.

## Consequences

- A match set can be built, read and run without reading JSON, and a reviewer approving one reads it as sentences.
- The catalog changes only with a release, so it is computed once per process.
- The text form is the UI's: the API keeps JSON, and an API client never needs the text form.
- 15c adds no new third-party package.

## Changes from the plan

- **Business calendars aren't in the catalog.** They are data in the lake (`ref.calendars`), not contracts, so a calendar's name is typed, and the builder checks only its form.
- **The configuration pages hand over to the builders.** "Start the next version" and editing a draft of a data source or match set open its builder, not the JSON editor.
