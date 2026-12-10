# ADR-0044: the journaling definitions on screen

Status: proposed with Stage 16e-1, 16e-2 and 16e-3. Date: 2026-12-10. Implements 16e of [stage-16-plan.md](../stages/stage-16-plan.md) ("16e decisions", as detailed on 2026-12-10).

## Context

Event types, account mappings and automated journal definitions decide most of what the subledger books, and they were edited as JSON on Administration's configuration pages. The rule language, the landing tables an event type may read, the fields a definition's expressions may use, and the forms of ids and codes were in the contracts and the documentation, not in front of the person writing them. Matching's builders (Stage 15c) showed the way: a catalog from the contracts, forms beside the JSON, and the server's problems put where they are.

## Decision

### The catalog and what the builders read (16e-1)

- **The journaling catalog,** `GET /journaling/catalog`, comes from the contracts and is computed once, as matching's is. Anyone who may read configuration somewhere (`config.read`) may read it. It holds:
  - the landing tables an event type may read. Each comes with its columns' types in the rule language, and the identity key a lookup into it names (a table without one can't be looked up);
  - the event's standard fields, their types and which every source maps;
  - the types of the declared fields: amounts are whole minor units, attributes are text;
  - what a definition's expressions read besides an event's fields: the event's code and the policy switches;
  - the rule language's functions, the same as matching's;
  - the sides, the limits read from the contracts' own bounds, and the forms of ids, codes, names and accounts;
  - the period statuses that take automated entries (open) and those that don't (soft-closed, closed, locked).
- **What the builders pick from,** `GET /journaling/setup` (`config.read` somewhere), is the latest live version of each event type, account mapping and definition, and the chart and dimension set, as the server's save checks see them. Live means draft, submitted, approved or active.
  - It gives each event type's fields and each source's table and accounting date, each mapping's keys and number of rows, and each definition's event types, lines, mappings and literal accounts, each with its version and status.
  - It reads up to 1,000 of each kind, by id, and says how many there are. All three kinds are read from one snapshot.
- **Matching's uploads aren't events.** An event type can't read `landing.matching_uploads`, as a source or through a lookup: it holds files people upload for matching (Stage 15e-1), not the business's events. The check is the contracts', so the engine and the app refuse it alike (`not_events`), and the catalog doesn't offer the table.
- **The client's models** read each kind from any version with the contract's defaults and keep it in the contract's shape, so a version read and saved unchanged is the same JSON. Every published sample is held to that, and every expression in them prints and reads back the same.
  - What the contract would refuse, or the catalog and the live configuration rule out, is told as it is typed, at the path the server would name. The server still checks every expression's types when it saves.
  - A definition's period, accounts and lines can be put in words. A mapping's rows are read from and written to CSV.
  - Problems the server finds are put in words as before, now with a source's lookups, an event type's identities, a definition's lines and keys, and a mapping's rows. The event type a definition's expression was checked for is kept at the end, "(for PSP_FEE)".
- **A mapping's rows as CSV.** The header names each key in the mapping's order, then `account`, so columns can't be swapped unseen.
  - A cell a spreadsheet would run as a formula is written with a leading apostrophe, as the server's files are. So is one that starts with an apostrophe, and reading drops one, so what was written reads back exactly.
  - Reading takes a byte-order mark, either line ending, quoted fields with commas, quotes and line breaks, blank lines, and spaces around a value. It refuses a file whose header doesn't match, a row with the wrong number of values, or more than 5,000 rows, and says on which line.

### The event type and account mapping builders (16e-2)

- **Where:** a configuration's new, next-version and edit pages open the builder for event types and account mappings, in the builders' frame: the forms beside the JSON, the server's problems put where they are, and saving held while an expression doesn't read.
- **An event type:**
  - its id, its code and what it is;
  - its amounts and attributes, as lists of names. A name taken out leaves every source's mapping, so nothing maps a field the event no longer has;
  - its sources, 1 to 10; a new event type starts with one. Each has an id, a landing table from the catalog with its columns listed, and the rows it keeps;
  - each source's lookups, 0 to 4. A lookup has an alias and a table that has an identity key. It has one expression for each column of that key, which starts as the source's column of the same name;
  - each source's mapping: one expression for each of the event's fields, the three every source maps required. The expressions offer the source's columns and its lookups' (`<alias>_<column>`);
  - its identities, each a name and a condition over the event's fields.
- **An account mapping:**
  - its id, what it maps, and its default account, picked from the chart's active, postable accounts;
  - its keys, 1 to 6. Adding or removing one keeps every row in step;
  - its rows in a grid of inputs, 50 a page, with a filter that finds a value or an account. Rows are added and removed;
  - a CSV file's rows added to the rows or replacing them, and the rows downloaded as CSV (16e-1's format);
  - an account that isn't in the chart or doesn't take postings, a combination of values twice, or a row with the wrong number of values, told beside it as it is typed.
- **Problems told as typed** are the UI's reading of the contract and the live configuration. The server's check when the draft is saved is the one that counts: a mapping whose rows came from a file is checked against the chart like any other (T89).

### The definition builder, the period in words, and the definitions (16e-3)

- **A definition built on screen,** from a configuration's new, next-version and edit pages:
  - its id, its name, the event types it covers (picked from the live ones), and a condition on the event;
  - its lines, 2 to 40; a new definition starts with a debit and a credit. Each has an id and a side;
  - each line's account comes from the chart (its active, postable accounts) or from a mapping. A mapping asks for one expression for each of its keys, labelled with what the key means;
  - each line's amount, the condition it is written on, its dimensions (those the account's type requires are marked), and its description;
  - the expressions offer the fields every chosen event type has, the event's code and the policy switches;
  - an amount or a key still to be written, an account not in the chart or not postable, a mapping that isn't live, a key count that doesn't match, or an event type that isn't live is told beside it as it is typed.
- **Its period in words,** in the builder and on its configuration page, from the live event types: each source of each event type it covers books in the month of that source's accounting date. When that month takes no more automated entries (soft-closed, closed or locked), the journal books in the first open period after it, as a prior-period adjustment that keeps its own period. The rule is the engine's, and the statuses are the catalog's.
- **Its lines in words,** in the same panel: "Debit 6030 Payment processing fees (operating expense) with amount_fee, when ...", or "the account a mapping maps its keys to".
- **The Definitions page,** under Journals, for anyone who reads configuration:
  - the definitions, event types and account mappings, each with its latest live version and status, linked to its page;
  - what each uses (a definition's event types and mappings) and what uses it (how many definitions name an event type or a mapping);
  - buttons to start a new one of each, for authors.
- **On the stack,** a definition in the JSON its builder writes is taken to active and journals UK01. Its lines are read from the subledger, and it is retired again. UK01 is the one entity no other test journals: the stand-in pins an entity to the configuration it was first journaled with.

## Consequences

- The builders offer only what the contracts allow, and change with them, not with the UI.
- The setup is a second read of configuration beside the configuration API, shaped for the builders. It is bounded: an install with more than 1,000 event types, mappings or definitions sees the first 1,000 of each by id in the pickers, and the totals say there are more.
- An event type that reads matching's uploads is refused on save. No sample or test install had one.
- A mapping of thousands of rows is edited a page at a time and found by filter, or edited in a spreadsheet and imported. The builder holds the whole mapping in the page, as the JSON did.
- A definition's page now reads the live configuration to put the definition in words. Where an event type it covers isn't live, the words say so instead of guessing its sources.
