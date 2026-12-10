# ADR-0038: tables already in Databricks as data sources

Status: proposed with Stage 15e-2. Date: 2026-12-10. Implements 15e-2 of [stage-15-plan.md](../stages/stage-15-plan.md) ("15e decisions"), with the changes the build made, listed at the end.

## Context

On 2026-12-10 the owner decided that a data source for matching is either an uploaded file ([ADR-0037](0037-uploaded-files-as-data-sources.md)) or a table already in Databricks. A customer's bank feed, processor settlements or ERP extract usually already lands in their workspace, in a catalog of their own. Until 15e-2, a data source read only the landing tables the platform's contracts declare.

The same constraints hold as for every other input:

- A run reads pinned inputs, so a retry reads what its first attempt read ([ADR-0031](0031-matching-runs.md)).
- A data source version is typechecked when it is saved, against the columns it reads ([ADR-0032](0032-matching-builders.md)).
- The engine never reads the control plane: what a run needs travels in its snapshot.
- The platform's own tables (the ledger, the match results, the vault) are never anyone's input.

## Decision

- **A data source may name a table by its three-part name** (`catalog.schema.table`, each part lower-case letters, digits and underscores, up to 63 characters), once a platform administrator has registered it. A two-part name is still a landing table's key.
  - The contract types the source against the columns registered for the table, as the workspace names their types: `tinyint`, `smallint`, `int` and `bigint` (and `integer`, `long`) as `bigint`; `decimal(p,s)` as `decimal`; `timestamp` and `timestamp_ntz` as `timestamp`; `string`, `date` and `boolean` as themselves. Floating point and nested types are never read: amounts come from decimals.
  - A source naming a table that isn't registered is refused (`unknown_table`).
- **The registry** (`matching_tables`, migration 0026) keeps each table's name, its columns as the workspace gave them (name, type, nullable; 500 at most), who registered it and when, and who read its columns again and when. An install keeps 200 tables at most.
  - `POST /api/v1/matching/tables` registers one; `POST .../{name}:refresh` reads its columns again; `POST .../{name}:remove` removes one no data source version names, short of retired or rejected ones (a 409 naming those that do). Each needs `matching.tables` at GLOBAL, which platform administrators hold, and each is an audit event (`matching.table.register`, `.refresh` with the columns added and removed, `.remove`).
  - Changes need the row's ETag, its version and when it was registered: a table removed and registered again has a new one.
  - `GET /api/v1/matching/tables` lists them with their column counts, and `GET .../{name}` reads one with its columns, each with the rule language's type where the rules read it. Both need `config.read`.
  - Registering and refreshing read the columns from the workspace before any transaction. A table the app can't read as Delta is a 404; a name in the install's own catalog, or a table with no column the rules read, a 422.
- **Reading a table's columns** is a narrow lookup on the read path, as the rates and calendars are (`close_platform.query.tables`):
  - **on Databricks** through the SQL warehouse: the `system.information_schema`'s `tables` (its `data_source_format` must be `DELTA`) and `columns`, in their order, the name only as statement parameters. The information schema shows the app's service principal only what it was granted.
  - **on the stack**, which has no metastore, a registered table is a Delta table in the lake under `external/<catalog>/<schema>/<table>`, read through the read path's Spark session.
  - **never the install's own catalog:** the resolver refuses such a name before any read, on both backends.
- **A run** carries the registered columns of the tables its data sources read in its snapshot (`tables`), so the engine never reads the registry, and a version saved before a refresh is typed as the run reads it. The `match_ref` job pins each registered table's Delta version as it pins a landing table's, and reads it at that version: by its Unity Catalog name on Databricks, at its path on the stack. A snapshot without a table's columns is refused.
- **Grants are the customer's.** Their administrator grants `USE CATALOG`, `USE SCHEMA` and `SELECT` on each table to the app's service principal, which reads its columns, and to the jobs' principal, which reads its rows. The [administrator's guide](../ops/administrator-guide.md) says how. The installer grants nothing outside the install's own catalog.
- **On screen:**
  - Transaction Matching has a Registered tables page. Anyone who reads configuration sees each table, its column count, who registered it and who last read its columns, and each table's columns with the type the rules read it as. A platform administrator registers a table by its name (a malformed one is refused before it is sent), reads its columns again, and removes it after a confirmation.
  - The data source builder offers registered tables beside the landing tables, in a group of their own, and reads a picked table's columns when it is picked: the identity key, the mapping and the filter offer them as a landing table's.

## Consequences

- A registered table's columns can change under it. A refresh records the columns added and removed. A data source version is typechecked against the columns when it is saved, and a run against those its snapshot carries, so a run of a version whose columns went away fails when it binds rather than reading wrong values.
- The jobs read a registered table as it is: the 11d tokenization covers the generator's landing data, not a customer's tables. The threat model records it as an accepted gap (T64). An administrator maps no personal column; only the mapped fields become an item's.
- The `match_ref` stand-in reads the whole table at its pinned version, as it reads a landing table, and keeps the rows of the run's entity that the source's filter keeps. Reading only what is new, by the source's incremental setting, waits for the Spark job that replaces the stand-in (CLAUDE.md rule 9).
- The writer check ([ADR-0024](0024-compliance-evidence.md)) doesn't cover a registered table: it is an input, the customer's, written by whatever writes it.
- A view, or a table that isn't Delta, can't be registered: a run must pin the version it reads. A customer who wants a narrower or masked input makes a Delta table of it.

## Changes from the plan

1. **The list carries counts, not columns,** and one table's columns are read by name. The plan had the builders' catalog offer registered tables with their columns; with 200 tables of up to 500 columns, that would send several megabytes to every builder. The catalog stays the contracts' own, and the builder reads a picked table's columns.
2. **The information schema, not `DESCRIBE`,** on Databricks: it answers through the same warehouse statement API as every read-path lookup, with the name as parameters, and shows the app's principal only what it was granted.
3. **On the stack a registered table lives in the lake's `external/`,** written by the jobs container (`tools/stack_external_table.py`), since the stack has no workspace. The browser suite's sample data writes one (`sample_ext.bank.statement_lines`).
4. **The ETag includes when the table was registered,** so a table removed and registered again can't be changed with an ETag from before.
5. **Whole reads, not incremental ones.** The plan had the stand-in read a registered table "incrementally by its declared column"; it reads no input incrementally yet, landing tables included, so a registered table is read whole at its pinned version too.
