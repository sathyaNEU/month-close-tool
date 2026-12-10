# Stage 15e-2 summary: tables already in Databricks as data sources

## What this part delivers

Tables already in a customer's workspace, matched as a data source's rows ([stage-15-plan.md](stage-15-plan.md), "15e decisions"; [ADR-0038](../adr/0038-tables-already-in-databricks-as-data-sources.md)). On 2026-12-10 the owner decided that a data source for matching is an uploaded file or a table in Databricks; this part is the second.

- **A registry of tables.** A platform administrator registers a table by its three-part name on Transaction Matching's new Registered tables page.
  - Its columns are read from the workspace when it is registered. Only a Delta table the app may read is taken, never one in the install's own catalog.
  - The page lists each table with its column count, who registered it and who last read its columns. Each table's columns show with the type the matching rules read them as; floating-point and nested columns aren't read.
  - An administrator reads a table's columns again after they change, and removes a table once no data source names it. Each step is audited.
- **A data source reading one.** The data source builder offers registered tables beside the landing tables. Picking one reads its columns, which the row identity, the mapping and the filter then offer. The server checks the source against the registered columns, as it checks a landing table's.
- **A run reads it** at the Delta version it pinned, typed by the columns the run's snapshot carries, so the engine never reads the registry.
- **Grants stay the customer's.** The administrator's guide has a new section: grant the app's and the jobs' service principals `SELECT` on each table, with `USE CATALOG` and `USE SCHEMA`, then register it.

## How it was checked

- **The contract:** a source naming a registered table typed against its registered columns; the workspace's types as the rules read them; only a three-part name is a registered table; the resolvers name it in the lake or in Unity Catalog, never in the install's own catalog (19 cases).
- **The reference engine:** a registered table's rows become items typed by its registered columns, and a run without them is refused.
- **Spark, on a local lake:** the match_ref job reads a registered table under the lake's `external/` at the version it pinned and matches its line with a payout; a run whose snapshot lacks the table's columns is refused.
- **The column lookups:**
  - on the stack's Spark, a Delta table's columns in order, NOT NULL kept, and none for a table that isn't there;
  - on a SQL warehouse, against a stand-in for the statement API: the information schema's columns, the name only as parameters, and none for a table that isn't Delta or the app can't see;
  - on both, a name that isn't three parts, or is in the install's own catalog, refused before any read; more than 500 columns refused;
  - on the dev workspace, the same statements against the real information schema, for the read path check's own table.
- **The app:**
  - Registering reads the columns first: a 404 for a table the app can't read, a 422 for one in the install's own catalog or with no column the rules read, a 409 for one registered already. A configuration author registers nothing.
  - The list carries column counts; one table is read with its columns and their rule types.
  - Reading the columns again records those added and removed; a change without the ETag, or with a stale one, is refused, and a table registered anew has a new ETag.
  - A source naming a table that isn't registered is refused, and one mapping a date from an amount too. A table a source names can't be removed.
  - A run's snapshot carries the registered columns of the tables its sources read.
  - Every new POST replays, the authorization matrix covers the five new routes, every list is paged or bounded, and migration 0026 goes down and up again with the app's privileges intact.
- **On the stack:** a Delta table written to the lake's `external/` (`tools/stack_external_table.py`, in the jobs container). dave registers it, its columns read through the read path; alice can't. alice's data source reads it, and her match set's first run finds it empty. A credit for one of tiny's payouts is appended, and the next run, pinned to the table's new version, matches it with its payout. The table can't be removed while the source names it.
- **In the browser, with axe:** the sample table registered on its page, a malformed name refused before it is sent and one that isn't there refused by the server; its columns and which the rules read; the builder offering it beside the landing tables with its columns; removed again.
- **The threat model** has T64 and T65:
  - personal data in a registered table, accepted for now;
  - a data source made to read a table it shouldn't, or the registry flooded.

## Changes from the plan

ADR-0038 lists them:

- The list carries column counts, and a table's columns are read by name, rather than every table's columns in the builders' catalog.
- The information schema on Databricks, through the read path's warehouse.
- On the stack a registered table lives in the lake's `external/`, since the stack has no metastore.
- The ETag includes when a table was registered.
- A registered table is read whole at its pinned version, as landing tables are: incremental reads wait for the Spark job.

The builder's "Landing table" field is now "Table", since it offers registered tables too.

## Needs your decision

- **Personal data in registered tables (T64)** joins T61's question: 11d's tokens cover the landing data the platform writes, not a customer's tables. Until a decision, an administrator maps no personal column.

## Packages

None new.
