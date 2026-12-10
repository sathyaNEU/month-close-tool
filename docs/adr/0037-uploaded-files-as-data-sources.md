# ADR-0037: uploaded files as a data source's rows

Status: proposed with Stage 15e-1. Date: 2026-12-10. Implements 15e-1 of [stage-15-plan.md](../stages/stage-15-plan.md) ("15e decisions"), with the changes the build made, listed at the end.

## Context

On 2026-12-10 the owner decided that a data source for matching is either an uploaded file or a table already in Databricks. Rows are not pushed one by one through the API. Until 15e, a data source read one of the landing tables the generator writes ([ADR-0031](0031-matching-runs.md), [ADR-0032](0032-matching-builders.md)). A file from a bank portal, a card processor or a spreadsheet kept by hand had no way in.

The same constraints hold as for every other input:

- The app holds no object-store keys, so it never writes the lake itself.
- A run reads pinned inputs, so a retry reads what its first attempt read ([ADR-0031](0031-matching-runs.md)).
- People change their minds: a row sent again with another value must be a correction, not a second item.

## Decision

- **An upload source is a data source of kind `upload`** (`kind` defaults to `table`, so every earlier version reads as before).
  - It declares its file's layout (`file_columns`, up to 60): each column's name, which expressions use; its header in the file; its type (text, amount, date or whole number); and whether every row must give it.
  - Names are distinct and none is `entity_id`. Headers are distinct, case and spaces aside, and none is blank.
  - The identity key names layout columns. The mapping and the filter are expressions over the layout and `entity_id` (the entity the file was uploaded for), typechecked against the layout's types as a table source's are against its columns (`binding.source_columns`).
  - Only an upload source reads `landing.matching_uploads`. A table source can't name it, and the builders' catalog doesn't offer it: read as a table, it would show every upload source's rows in every entity, untyped.
- **Uploading** needs `matching.upload`, held by match preparers and controllers in the entity, and by the integration client. Uploads are read with `matching.read`; whoever uploaded a file also reads it and its rejects while they may still upload there, so a feed that sends files sees how each landed without reading the results.
  - `POST /api/v1/matching/uploads?data_source_id=&entity_id=&file_name=` takes the file as the body: CSV (UTF-8), or an XLSX workbook, whose first sheet is converted in the sandboxed child that journal imports use. A file is 10 MB and 50,000 rows at most, and goes to the version of the source that runs.
  - The header names the columns, case and surrounding spaces aside; a required column missing refuses the file. Columns the layout doesn't name are ignored.
  - Each row is checked against the layout: a required value empty, a value of the wrong type, the identity key incomplete, or the identity key on an earlier line rejects the row, with why.
  - Amounts may have thousands separators and a sign; dates are ISO (`2026-11-30`). Values are kept as canonical text: amounts without separators, dates as ISO.
  - A file with no row accepted is refused (422), with its first 20 problems by line. Otherwise the upload is kept with its accepted rows and its rejects (`matching_uploads`, `matching_upload_rows`, `matching_upload_rejects`, migration 0025), and audited (`matching.upload`).
  - Rows and rejects never change once written: the app's role can't update or delete them.
  - The rejects download as CSV (`/rejects.csv`), each with its line and why. A reason quotes the file, so one that starts like a spreadsheet formula gets a leading apostrophe.
  - A replay of the same key returns the first answer without reading the file again.
- **The ingest** lands the accepted rows in `landing.matching_uploads`, one Delta table for every upload source, partitioned by source and append-only.
  - Each row holds its source, its entity, its upload, its line, when it was uploaded, and its values as canonical JSON text.
  - The `upload_ref` job writes them. It runs under the lease `upload:<source>.<entity>`, so one upload of a source in an entity lands at a time; another waits as `received` until it can start.
  - The job reads the rows as the jobs' read-only role through `job_upload_rows`, a security-barrier view that shows an upload's rows only while its ingest runs, as `job_config_snapshots` shows a run's snapshot.
  - It writes with an insert-only merge on the source, entity, upload and line, so a retry writes nothing twice.
  - When the job reports, the app settles the upload:
    - `ingested` when the job wrote every accepted row;
    - `refused` with the job's reason;
    - `failed` when the job failed, reported another upload, or a short count.
  - Each outcome is an audit event (`matching.upload.<status>`). The next waiting upload of the source and entity then starts.
- **A run reads an upload source's rows** for its entity from `landing.matching_uploads`, pinned at the table's version as any input is.
  - It types each value by the layout, then maps the rows as it maps a landing table's.
  - The entity leads the identity key, so the same key uploaded in two entities is two items.
  - In each entity, the latest upload of an identity key is its row (by upload time, then the upload and the line). A row uploaded again with other values is a correction: the item's next version, matched again.
  - When an upload is ingested, the app starts a run of each active match set that reads the source in the entity, unless one is in progress (its next run reads the rows).
- **On screen:**
  - The data source builder has a kind switch and a file-layout editor: a column's name comes from its header until it is edited, and the identity key is picked from the layout.
  - An upload source's page shows its layout and the uploads in the working entity, newest first and paged. Each shows its rows accepted and rejected (the rejects as a CSV link) and whether its rows have landed.
  - A match preparer uploads a file there, and a refused file lists its problems by line.

## Consequences

- A file replaces nothing. An upload adds rows, and a key's latest upload wins, so a row can be corrected but not withdrawn by uploading again. Excluding a row is the filter's job, or a person's hold.
- The rows are kept twice: in Postgres, as the upload's record, and in the lake, where runs read them. The lake's copy is append-only, its writer the `upload_ref` job, its commits naming their run. The writer check ([ADR-0024](0024-compliance-evidence.md)) still covers only the engine's match and ledger tables: `landing.matching_uploads` is a landing table, an input.
- Uploaded files can hold personal data, which the 11d tokenization does not cover: the generator tokenizes its own rows, but a file's values are kept as people send them. The threat model records it as a gap (T61). An administrator who maps personal columns should leave them out of the layout.
- The accepted rows stay in Postgres after they land: up to 50,000 a file. Purging a landed upload's rows there, once the lake holds them, is left for a later part, with 12a's retention rules; the upload's record, digest and rejects stay.
- Values are text until a run types them, so a layout's type can be corrected in a new version of the source without uploading again, as long as the values read as the new type.

## Changes from the plan

1. **10 MB and 50,000 rows,** not 20 MB and 100,000. The app refuses any request body over 16 MiB (Stage 11b), and 10 MB is an attachment's limit too. A larger extract is split into files, each of which adds its rows.
2. **The integration client may upload too:** a feed that sends files through the API needs no person's role. It reads the uploads it sent, and no others.
3. **The lease is per source and entity,** and a second upload waits as `received`. The plan named one ingest at a time without saying how a second waits.
4. **The rejects' CSV neutralizes formulas,** as the evidence exports do.
