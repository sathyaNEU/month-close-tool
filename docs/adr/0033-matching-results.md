# ADR-0033: matching results through the read path

Status: proposed with Stage 15b. Date: 2026-12-10. Implements 15b-1 of [stage-15-plan.md](../stages/stage-15-plan.md) ("15b decisions", 1), with the changes the build made, listed at the end.

## Context

Stage 15a's runs write a match set's state to the lake: `match.items` (each item's status and group), `match.groups`, `match.group_items`, the append-only `match.item_versions` and `match.item_state_log`. Nobody could read them: the app kept only each run's totals. The read path (ADR-0005, ADR-0009) reads one registered table per query, scoped to the caller's entities by a column, with string and bigint values only. The matching tables had no entity column apart from item versions, an item's fields were only in its versions, and dates, ints and timestamps were outside the read path's types.

## Decision

- **Each table carries what its reader needs, by migration V012** (`ALTER TABLE ... ADD COLUMNS`, so the columns are nullable).
  - `match.items` gains its current version's fields: entity, currency, amount, dates, references, text, numbers, and the landing row's identity key. Every run writes them with the item, from the version row it writes, or else the latest one.
  - `match.groups` gains its entity and its member count. `match.group_items` and `match.item_state_log` gain their entity.
  - A row from before V012 has no entity, so the read path doesn't see it. Its match set's next run fills in its items' rows and its live groups once, and a rerun after that writes nothing, as before.
- **The read path reads a stored type as one of its own.** A queryable column may name the type its table stores:
  - a `date` is read as its ISO string, whose order is the dates' order;
  - an `int` is read as a bigint;
  - a `timestamp` is read as its microseconds since the epoch (`UNIX_MICROS`): exact, in time order, and the same whatever a session's time zone.
  - Both executors convert as they read: the DataFrame backend in a projection, the SQL renderer in a subquery. Specs, filters, cursors and results still hold only strings and bigints, and the reference evaluator is unchanged. A test holds the three executors to each other on stored types.
- **What the read path holds as not null.** A visible row (one with an entity) was written by a run that also wrote an item's currency, amount and transaction date (a landing row without them is rejected when it is read) and a group's size. So the read path declares those columns not null, and can sort and group by them.
- **Four queryable tables:** `match.items`, `match.groups`, `match.group_items` and `match.item_state_log`, each scoped by its entity column.
- **The API** (`matching.read` in the entity):
  - `GET /matching/sets/{id}/items?entity_id=`: items filtered by status, side, currency, transaction dates and amounts (both inclusive) and the start of the reference, sorted by date, amount or last change, a page at a time. The first page also gives the count and total, by currency, of everything the filter finds.
  - `GET /matching/sets/{id}/groups?entity_id=&status=`: groups, the latest changed first.
  - `GET /matching/sets/{id}/groups/{group_id}?entity_id=`: a group with its members as it holds them, each with its item as it is now.
  - `GET /matching/sets/{id}/items/{item_id}/history?entity_id=`: an item and every move the runs made it, in time order. Timestamps are ISO 8601 in UTC.
- **On screen:** a match set's page shows its results in the working entity: the suggestions waiting for a person, the matches, and the open items with their totals, each a page at a time. A group and an item each have a page of their own.

## Consequences

- Results read the lake as the ledger does, on Spark Connect locally and on a SQL warehouse in Databricks, with no join and no new service.
- An item's fields are written twice, in its version and its current row: the lake trades space for one-table reads.
- A group's id names the run that made it, so a run and a plan of the same rows agree on which items each match holds, not on its id.

## Changes from the plan

- **Every table that needs an entity got one.** The plan named only `match.items`. A group's members and an item's moves are read scoped to an entity too, so V012 adds the column to `match.groups`, `match.group_items` and `match.item_state_log` as well.
- **Stored types.** The plan assumed the read path could read the items as they are. It reads only strings and bigints, so it now converts dates, ints and timestamps as it reads.
