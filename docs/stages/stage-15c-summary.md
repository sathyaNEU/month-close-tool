# Stage 15c summary: the Matching module and its builders

## What this part delivers

The second part of Stage 15, Transaction Matching ([stage-15-plan.md](stage-15-plan.md)), and the one the owner asked to see: where match sets and their pass rules are, and building them on screen ([ADR-0032](../adr/0032-matching-builders.md)).

- **A Matching module** in the navigation:
  - **The match set library.** Each set the person may see, with its entities, sources, pass rules and active version, and its last run in each of their entities.
  - **A match set's page.** Its active version as a reader sees it: the sources and their scopes, the pass rules in order with each condition as a sentence, the timing rules, owners and schedule. It also lists the set's runs in the entity, with **Run now** for a match preparer or controller there.
  - **The data sources.** Each shows its landing table, the columns that identify a row, each field's mapping, the rows kept, the sign and how new rows are found.
  - **The runs** of every match set in the entity.
- **The builders.** A data source and a match set are built on screen. Each is a new one, the next version of an active one, or a draft being edited. They go through the same maker-checker as before: an author saves and submits, and a second person approves and activates.
  - **A data source:** its landing table, chosen from the platform's tables, which starts the row identity from the table's own and maps each field from a column with its name. Then each field's mapping (the required ones first), the rows kept, the sign and how new rows are found.
  - **A match set:**
    - its name, kind, entities, owners and schedule;
    - each side's data source and scope;
    - the pass rules, added, removed and moved up or down;
    - the timing rules.
  - **Each pass rule** has its kind, sides, outcome, policy for ambiguous candidates, grouping keys for 1:M and M:1, and work limits. Each of its conditions has an editor of its own kind (equal keys, text, dates within a window, amounts, signs, currencies, any expression), with its sentence beside it.
  - **Changing a rule's sides or kind** carries its expressions along. Changing a condition's mode keeps only the fields that mode takes. So the draft is always what the server would read.
  - **The specification as JSON** is a tab away. It can be given back to the forms or saved as it is.
- **The rule language in words.**
  - Expressions show and are typed as text, such as `coalesce(b.reference_2, b.reference)`, `eq(a.text_1, 'stripe')` or `'2026-09-30' as date`. The UI reads the text into the stored JSON and prints it back exactly.
  - A picker beside every expression offers the side's fields, or the table's columns.
  - Text that doesn't read says where it stops, and saving waits for it.
- **The server stays the judge.** A draft that fails comes back with each problem said where it is, such as "Pass rule 2, condition 1, left: ...".
- **One catalog for the builders,** `GET /api/v1/matching/catalog`, from the contracts. It lists the landing tables with their columns, the item fields, the rule language's functions and every choice a match set offers, so the UI hard-codes none of them.
- **The configuration pages** send data sources and match sets to their builders for new versions and drafts. Every other kind keeps the JSON editor.

## How it was checked

- **UI unit and component tests:**
  - the text form's round trip on every template and default data source;
  - the sentences;
  - every change the builder makes to a draft;
  - the expression input: reading as typed, holding saving up, following a value changed from outside, and the field picker.
- **App tests:** the catalog against the contracts, and the library's visibility and last runs.
- **The browser suite, with axe:**
  - a match set read and run;
  - a data source and a match set built on screen by alice. The half-built draft comes back with its problems, a scope that doesn't read holds saving up, and a rule is renamed. dave approves and activates each, alice runs the match set, and its totals show;
  - both are retired at the end.

## Changes from the plan

ADR-0032 lists them. Business calendars aren't in the catalog: they are lake data, so a calendar's name is typed. The configuration pages hand data sources and match sets over to the builders.

## Packages

None new: the builders use Mantine, which was already approved.
