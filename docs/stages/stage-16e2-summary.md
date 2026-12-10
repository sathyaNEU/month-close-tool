# Stage 16e-2 summary: the event type and account mapping builders

## What this part delivers

The second of 16e's three parts ([stage-16-plan.md](stage-16-plan.md), "16e decisions" as detailed on 2026-12-10). [ADR-0044](../adr/0044-journaling-builders.md) records it in "The event type and account mapping builders (16e-2)".

- **Event types are built on screen.** Administration's configuration pages for an event type (new, next version, edit) now open a builder, with the JSON on its own tab:
  - its id, code and description;
  - the amounts and attributes it carries. Taking one out also takes it out of every source's mapping;
  - its sources. Each has a landing table from the catalog (its columns are listed), a condition for the rows it keeps, and up to 4 lookups into other tables. A lookup asks for one expression for each column of that table's identity key, and starts from the columns of the same name;
  - each source's mapping, field by field, with the three fields every source needs marked as required. Each expression offers the columns it can read;
  - its identities, the checks every event must pass.
- **Account mappings are built on screen** the same way:
  - its keys, what each key value means;
  - a default account, picked from the chart;
  - its rows in a grid: 50 a page, with a filter, rows added and removed;
  - a spreadsheet's rows imported from a CSV file, added or replacing what is there, and the rows downloaded as CSV for editing in a spreadsheet.

  An account that isn't in the chart, a combination given twice, or a row with a missing value is pointed out as it is typed.
- **Saving is checked by the server.** The builders' own checks only help as one types. A mapping whose rows came from a file is checked against the chart like any other.
- Threat T89 (formulas in the downloaded CSV, and files with swapped columns), gate 16e2, and a browser test with axe.

## How it was checked

- **The UI** (Vitest; 149 tests in all):
  - `builders.render.test.tsx` (4 tests):
    - both builders show a sample and write it back unchanged;
    - a new event type starts with a source and points out what the contract would refuse;
    - a mapping takes its rows from a CSV file, points out an account that isn't in the chart and clears it once corrected, and refuses a file with swapped columns.
  - `builders.test.ts` (4 tests): a field taken out leaves every mapping; new sources get free ids; keys and rows stay in step; the filter.
- **The app:** a mapping naming an account the chart lacks is refused when saved.
- **In the browser, on the stack** (`journaling.spec.ts`, with axe):
  - alice builds a mapping, imports three rows from a CSV file, corrects an account typed with a letter O, and saves it as a draft;
  - she builds an event type with a source, a lookup into the orders and its whole mapping, and saves it. The server accepts every expression.

  It runs on the next fresh-stack gate run.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
