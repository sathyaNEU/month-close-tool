# ADR-0040: the journal builders, and configuration moved between installs

Status: proposed with Stage 16a. Date: 2026-12-10. Implements 16a of [stage-16-plan.md](../stages/stage-16-plan.md), with the changes the build made, listed at the end.

## Context

The journal workflow's configuration was JSON:
- the templates, with their header and line columns, allowed accounts and limits;
- the approval matrix, with its thresholds, routing rules, risk scoring, reminders and bypass.

Administration edited it as text, under maker-checker ([ADR-0016](0016-journal-workflow.md), [ADR-0022](0022-the-enterprise-ui.md)). BlackLine builds both on screen, and chooses approvers by amount, entity and other fields of the journal.

Configuration also couldn't move between installs, a test install to production say, except by retyping it. Each install keeps its own versions under maker-checker, with content hashes ([ADR-0014](0014-governance-kernel.md)).

## Decision

### The builders

- **A template builder and a matrix builder** in the new design, on Administration's configuration pages, beside the JSON. They are built the way 15c's matching builders are ([ADR-0032](0032-matching-builders.md)): the forms and the specification on two tabs, the server's issues shown where they are, and saving a draft that still goes through maker-checker.
  - The template's panels:
    - general;
    - header columns and line columns: each with its id, label, type, required, read-only, default, allowed values, longest length and sign, added, moved and removed;
    - accounts: types, codes and ranges;
    - limits.
  - The matrix's panels: thresholds by currency, routing rules (ordered), risk scoring, reminders, and the journals that may skip approval.
- **Each builder reads any version back as it is:** a specification the forms don't change comes back the same, amounts exact (`*_minor` as BigInt, as the API client reads them).

### Routing rules' new conditions

- **A routing rule may also ask for an amount and header values** (BlackLine's workflow scenarios' amount and other fields):
  - `amount_from_minor`: from which total debits, in each functional currency it lists. A journal in a currency the rule doesn't list isn't matched by it.
  - `header`: a header column and the values that make the rule apply. A journal without the column isn't matched.
  - A journal frozen at submit keeps the rules that matched, as before.
- **The configuration's checks:**
  - a rule's header column must be one its templates have (one some template has, when it names none);
  - its amounts must be in currencies the matrix has thresholds for;
  - a template's next version can't drop a header column that the active matrix's rules naming it route on.
- **Approvers stay roles in the entity,** granted to people or to groups ([ADR-0028](0028-roles-granted-to-groups.md)), with delegations. A rule that needs particular people grants a group the approver role.

### Moving configuration

- **Export** (`GET /api/v1/configuration/export`) gives the active versions of the kinds asked for that the caller may read:
  - each item carries its kind, id, version, effective date, content hash and specification;
  - the bundle carries its own hash over the items;
  - the items are ordered so that what is referenced comes first;
  - 500 items at most, and each export is audited (`configuration.export`).
- **Import** (`POST /api/v1/configuration/import`) takes a bundle, all or nothing:
  - It checks the bundle's hash, and each item's hash over its specification as sent. A bundle changed on the way is refused whole.
  - It parses each item by this install's rules, which may add defaults the exporting install didn't have.
  - It makes the next draft of each configuration whose specification differs from the latest version here, in dependency order. Unchanged ones are skipped.
  - A draft takes effect from the bundle's date, or the day after the version active here if that is later, so it can be activated.
  - Each item is authored as its author would author it here (`config.author` where it lives). One refused item refuses the bundle, naming it.
  - Nothing is activated: the drafts go through maker-checker here.
  - Each import is audited (`configuration.import`, with the drafts it made), as is each draft. A bundle is 5 MiB at most.
- **A dry run** does all of it in a savepoint that is rolled back, and answers what an import would make.
- **On screen:** Administration's Configurations page has Export or import. It exports the kinds chosen to a file, checks a file with a dry run, lists what it would make, then imports it and links the drafts.

## Consequences

- A singleton kind (the chart, the entity set, the matrix, the close's configurations) exported under another id than the one active here comes in as a new configuration, which can't be activated beside the active one. The person retires one or imports under the same id; the dry run shows which.
- A bundle carries configuration only. People, their roles, periods and data are not configuration and never move.
- An install's configuration can now be kept in a repository as bundles, reviewed, and imported: the hashes say it arrived as it left.
- The hashes catch a bundle damaged on the way or edited by hand. They aren't a signature: a bundle edited with its hashes worked out again is kept out by maker-checker here, since nothing imported is active (threat T69).
- Reconciliation profiles are on Administration's configuration pages now. They had been left off them since 8c-1, editable only through the API. A test holds the UI's kinds to the API's.

## Changes from the plan

1. **A dry run, and dates moved forward.** The plan had an import make drafts. A person sees first what it would make, and a draft is dated so it can be activated after the version active here.
2. **Hashes over the specification as sent.** The plan said each item's hash is checked against its specification. It is checked over the specification as exported, not as this install parses it: a newer install that adds defaults would otherwise refuse honest bundles.
3. **Reconciliation profiles on Administration**, found missing when the export listed the kinds.
