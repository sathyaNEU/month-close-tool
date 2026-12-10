# Stage 16e-1 summary: the journaling catalog and what the builders read

## What this part delivers

The first of 16e's three parts ([stage-16-plan.md](stage-16-plan.md), "16e decisions" as detailed on 2026-12-10). [ADR-0044](../adr/0044-journaling-builders.md) records it in "The catalog and what the builders read (16e-1)". It is the groundwork for the builders of event types, account mappings and automated journal definitions in 16e-2 and 16e-3. There are no new screens yet.

- **A journaling catalog** (`GET /api/v1/journaling/catalog`): everything a builder offers, taken from the contracts so it can't drift from them:
  - the landing tables an event type may read, with their columns, and the identity key a lookup into each must name;
  - the event's standard fields and which every source must map;
  - what a definition's expressions can read besides an event's fields;
  - the functions, the limits, and the forms of ids, codes, names and account codes;
  - which period statuses still take automated entries.
- **What the builders pick from** (`GET /api/v1/journaling/setup`): the latest live version of each event type, account mapping and definition, with the chart and the dimension set. They are exactly what the server checks a saved definition against. Up to 1,000 of each kind, with how many there are.
- **Matching's uploaded files aren't events.** An event type that reads them, directly or through a lookup, is refused when it is saved, and the catalog doesn't offer them.
- **The builders' models**, ready for the screens:
  - each kind read from any version and written back exactly as the server keeps it;
  - problems shown beside the field as they are typed;
  - a definition's period, accounts and lines in plain sentences;
  - a mapping's rows to and from a CSV file. Spreadsheet formulas are guarded, and a file with swapped columns is refused.
- Problems the server finds in these definitions are now put in words too: "Line 3, account, key 1 (for PSP_FEE)".
- Gate 16e1.

## How it was checked

- **The app** (`test_journaling_catalog.py`, 6 tests):
  - the catalog matches the contracts: every landing table but the uploads, identity keys, fields, functions, limits and period statuses;
  - the setup shows a draft's new version in place of the active one and leaves out a retired mapping;
  - each definition's mappings and accounts are listed, along with the chart and dimension set;
  - the setup keeps to its bound while counting everything, and is empty when nothing is configured;
  - someone without configuration access gets neither route;
  - an event type that reads the uploads is refused on save.
- **The contracts:** an uploads source and an uploads lookup are each refused, and every sample still validates.
- **The UI** (`journalingSpecs.test.ts` 11 tests, `mappingCsv.test.ts` 5):
  - all 13 sample event types, 16 definitions and 5 mappings read and write back unchanged;
  - more than 200 expressions in them print and read back the same;
  - no problems are found in any sample, and broken copies show each problem at the right place;
  - the period, account and line sentences;
  - CSV with quotes, commas, line breaks, a byte-order mark, spaces, blank lines, wrong headers and too many rows.
- The route inventory, the authorization matrix (with both new routes) and the replay of every POST still pass.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
