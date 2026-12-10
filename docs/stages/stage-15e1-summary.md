# Stage 15e-1 summary: uploaded files as a data source

## What this part delivers

Files people upload, matched as a data source's rows ([stage-15-plan.md](stage-15-plan.md), "15e decisions"; [ADR-0037](../adr/0037-uploaded-files-as-data-sources.md)). On 2026-12-10 the owner decided that a data source for matching is an uploaded file or a table in Databricks; this part is the first.

- **A data source of files.** In the data source builder, a source reads either a landing table or files people upload.
  - An upload source declares its file's layout: each column's header in the file, the name its expressions use (taken from the header until edited), its type (text, amount, date or whole number) and whether every row must give it.
  - Its row identity, mapping and filter read those columns and the entity a file is uploaded for. The server checks them against the layout's types, as it checks a table source against its table.
- **Uploading a file.** A match preparer or controller uploads a CSV file or an Excel workbook on the source's page, for the working entity: 10 MB and 50,000 rows at most.
  - Every row is checked against the layout: a missing required value, a value of the wrong type, or a row identity already on an earlier line rejects the row, with why. Columns the layout doesn't name are ignored.
  - A file missing a required column, or with no row accepted, is refused whole, its problems listed by line.
  - The upload keeps its accepted rows and its rejects, which download as CSV.
- **Its rows land in the lake** through a job of their own, one upload of a source and entity at a time. The page shows each upload's rows accepted and rejected and whether they have landed.
- **The match sets that read the source run by themselves** once its rows have landed.
  - A row uploaded again with the same identity is a correction: its item's next version, matched again.
  - Each entity's rows are its own, so the same key in two entities is two items.

## How it was checked

- **The contract:** an upload source's layout and identity, its mapping typed against the layout, and only an upload source reading the uploads table (15 cases).
- **The reference engine:** rows typed by the layout, the latest upload of an identity winning in its entity, and a row uploaded again becoming its item's next version.
- **Spark, on a local lake:**
  - Migration V014 makes the uploads table as its contract says.
  - The upload_ref job writes an upload's rows once, and a retry writes none. It refuses an upload whose rows its ingest doesn't show, and a fenced writer writes nothing.
  - The match_ref job matches an uploaded row with the generator's payout it copies, and a correction breaks the match.
- **The app:**
  - A file is checked against its layout. A header's case and spaces don't matter, and a workbook reads as CSV does.
  - Rows are rejected with why, kept, and offered as CSV that a spreadsheet won't run as formulas.
  - A file with no row accepted is refused.
  - Uploading needs `matching.upload`; auditors and approvers read only.
  - One ingest of a source and entity runs at a time, and another waits its turn. Each is settled from the job's count, refused or failed with the reason, and the match sets reading the source run.
  - Every new POST replays byte for byte, and the authorization matrix covers the four new routes. Every list is paged, and migration 0025 goes down and up again with the app's privileges intact.
- **On the stack:** a copy of the bank template whose side b reads uploads. alice uploads a credit for one of tiny's payouts and a row she got wrong. The good row lands through the job, and the bad one is kept with why. The match set runs by itself and matches the credit with its payout. carol can't read the upload.
- **In the browser, with axe:**
  - an upload source laid out in the builder, and approved and activated by a second person;
  - a file uploaded on its page: its good row landed, and its bad one offered as CSV;
  - a file missing a column refused, with why.
- **The threat model** has T61 to T63:
  - personal data in uploaded files, accepted for now;
  - crafted files;
  - uploads read across entities or by the wrong role.

## Changes from the plan

ADR-0037 lists them:

- 10 MB and 50,000 rows, within the app's request limit.
- The integration client may upload.
- A second upload of a source and entity waits its turn.
- The rejects' CSV neutralizes formulas.

## Needs your decision

- **Personal data in uploaded files (T61).** A file's values are kept as people send them; the 11d tokenization covers the generator's rows, not a file's. Tokenizing the layout's columns marked personal as a file is read would close it. Until then, an administrator should leave personal columns out of a layout.

## Packages

None new.
