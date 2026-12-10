# Stage 15b-1 summary: matching results through the read path

## What this part delivers

The first part of 15b, the matching results ([stage-15-plan.md](stage-15-plan.md), "15b decisions"; [ADR-0033](../adr/0033-matching-results.md)). Until now a matching run's outcome was only its totals: what it decided was in the lake, out of anyone's reach. Now a match set's results can be read, on screen and through the API, in each entity a person may read matching in.

- **On a match set's page,** its results in the working entity:
  - the suggestions waiting for a person;
  - the matches;
  - the open items, with their count and total in each currency.

  Each list comes a page at a time. A group opens on a page of its own, with its members as it holds them and each item as it is now. So does an item, with its fields and every move the runs made it: from and to which status, in which group, why and when.
- **Through the API** (`matching.read` in the entity):
  - a match set's items: filtered by status, side, currency, transaction dates, amounts and the start of the reference, sorted by date, amount or last change, a page at a time, with the totals of all the filter finds;
  - its groups, the latest changed first;
  - a group and its members;
  - an item's history.
- **The lake carries what the reader needs.**
  - Migration V012 gives each item's current row its version's fields, each group its entity and size, and each group member and move its entity.
  - Every run writes them. A row written before V012 gets them from its match set's next run, once, and a rerun after that writes nothing, as before.
- **The read path reads dates, ints and timestamps.**
  - It knew only strings and bigints, so a queryable column can now name the type its table stores.
  - A date is read as its ISO string, an int as a bigint, and a timestamp as its microseconds since the epoch, which no session's time zone changes.
  - The DataFrame backend and the SQL renderer convert as they read, and agree with the reference evaluator.

## How it was checked

- **The stand-in's plan:** item rows carry exactly their version's fields; groups their entity and size; rows from before V012 are filled in once, with no state change, and a rerun writes nothing.
- **The read path:** dates, ints and timestamps read the same way by the DataFrame backend on Delta, by the rendered SQL on plain Spark, and by the reference evaluator. Every queryable column is its table's, read as one of the read path's types.
- **The app:** the results of a real plan of the bank template, read a page at a time, filtered, sorted, with totals; groups, members and moves; no reader of another entity, or without `matching.read`, sees any of it. The authorization matrix covers the four new routes.
- **On the stack:** after a run, every item read back, and the matches as the plan grouped the items, a group's members and an item's moves.
- **In the browser, with axe:** after a run, its matches, a group with its members, and an item with its moves.

## Changes from the plan

ADR-0033 lists them. Groups, group members and moves have an entity too, not only items, and the read path learned to read stored dates, ints and timestamps.

## Packages

None new.
