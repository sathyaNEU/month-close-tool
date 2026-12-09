# ADR-0027: personal data, tokenized where it lands

Status: proposed with Stage 11d. Date: 2026-12-09. Implements the roadmap's Stage 11 item on tokenized PII ([stage-11-plan.md](../stages/stage-11-plan.md), "11d decisions").

## Context

The landing tables hold people: buyers and sellers by their ids, parcels by tracking numbers that lead to an address, payouts by references that carry a seller's id, and bank lines whose text can name whoever paid. Threat T40 accepted reading them in clear until this stage. The close never needs a clear value to match, journal or balance: it needs equal values to compare equal. A person's identity is needed rarely, by a few people, for a reason: a payout investigation, a data-subject request, an audit sample.

## Decision

- **Tokens where the data lands.** Each personal value is replaced before its row is written: `pii_` and 32 hex characters, the first 128 bits of HMAC-SHA256 under the install's key, over a version tag and the value (`close_contracts.personal`).
  - One key and one domain for every column. A payout's `client_payment_id` still equals its payables' `transfer_group`, a label's tracking number its invoice lines', so matching, the answer key and the books are unchanged.
  - A null or an empty value stays as it is: neither ever matches.
  - Hex can't spell a name, so a rule that looks for a word in text never finds one inside a token.
  - Where a personal column is part of an identity key (a seller's id, a payout's `payment_id`), the row's source key carries the token.
- **What is personal** is one registry, `PERSONAL`: the buyer and seller ids, the three tracking numbers, the payout references that hold a seller's id (`transfer_group`, `client_payment_id`, `payment_id`), the buyer's stored-value account, and a bank line's customer reference and text.
  - **Bank text** becomes the names of the known company counterparties it mentions (the payment and payout providers), kept in clear, then one token for the whole text. Template 3 still scopes bank lines by provider, and a buyer's name in a remittance is a token.
  - **Not tokenized:** the bank's and the providers' own references (`bank_reference`, `end_to_end_id`, Stripe trace ids, Adyen references) identify a transfer between companies, and template 3 compares them with the providers' reports. The platform's own accounts are parsed for the entity. Payout items carry no destination: the seller's payout account is the provider's.
- **The generator is where sample data lands.** Rows leave its builder tokenized, whether to a sink or in memory. The answer key and the break log name rows by their tokenized source keys, and group keys name no person.
  - A datagen run replaces the sample vault as it replaces the landing tables. Each token's row is written once per scope, in appends of 100,000 rows and the rest at the end, so when the run reports, every landed token is in the vault. Appending, not merging, keeps the small profile within its 3 minutes; the medium profile peaks about 110 MB higher in Python (635 MB against 528 MB), within the jobs container's headroom.
  - In production the landing tables are an install's own; its ingestion applies the same function, and the shared test vectors (`test_vectors/pii.json`) are the contract.
- **The vault** (`pii.vault`) keeps one row per token and scope: the entity whose landing rows carried the token, or `GLOBAL` for rows of no entity (bank lines, carrier invoices). Only the jobs write it.
  - **An erasure really erases:** no deletion vectors, so a delete rewrites the files that held the values; statistics on the token, scope and column only, so the log never names a value; 7 days of history, after which a vacuum removes the replaced files.
  - It is not an engine table: not in the writer check's list, not in the 400 days of history, and never cloned by the restore drill.
- **The key never leaves the jobs.** Locally it is in the jobs' own env file (`jobs-pii.env`). On Databricks it is in a secret scope of its own, `close-<name>-pii`, which the jobs' service principal reads and the app can't; the installer makes it before any data lands, and `verify` checks both. It is never a job parameter, a log line or a result. It never changes: a new key would give every value a new token.
- **Reveal, on request only.**
  - `pii_viewer` holds `pii.read`; `privacy_officer` holds `pii.read` and `pii.erase`.
  - A reveal names its scope and finds only tokens seen there. `pii.read` at `GLOBAL` reveals the rows of no entity, and gives no entity's.
  - Every reveal and search is committed to the audit log before its answer leaves, with its case and the tokens asked for and found: never a value, and never a search's text. The app reads the vault at its current version (never time travel), with tokens and values as parameters, never in statement text.
  - The case is a reference (a ticket, a request number), not free text, because the audit log can't be changed or erased.
- **Erasure** deletes a person's vault rows in every scope through the `pii_erase` job, one erasure at a time (`pii:vault`), started by a privacy officer at `GLOBAL` and recorded in `pii_erasures`. The tokens stay in the books, which keep balancing, with no way back to whose they were.

## Consequences

- The books, the matching results and their scores are the same as before. Two digests pinned on the sample data changed, because a payout's identity now carries a token: template 6's match set and the journal lines' (`tiny-11.json`, `journal-tiny-11.json`).
- A rule that needs a normalized or fuzzy comparison must read a column that is not personal. On a tokenized column, keys compare exact values.
- A datagen run lands its people again, so their vault rows come back: sample data is generated, not ingested. An install's own ingestion lands what its sources hold, so an erasure needs the sources to forget the person too.
- An erased value leaves storage at the first vacuum after 7 days. Each erase run vacuums. Until a later erasure or the engine's maintenance vacuums, an older erasure's files stay. The runbook says so.
- Old clear landing versions of an install that landed data before this stage stay in Delta history until vacuumed. A fresh landing (sample data: a new datagen run) followed by a vacuum ends them.
- Revealing reads through the SQL warehouse: rare, interactive, and a full scan of the vault. At a scale where that is slow, the vault clusters by token.

## Not chosen

- **Unity Catalog column masks** hide values from people, but the engine and the books would still hold them, and erasing a person would mean rewriting the ledger.
- **Encrypting each value under its own key** ("crypto-shredding") makes erasure a key deletion, but equal values would no longer compare equal, so matching would need the clear values back.
- **A per-column key or salt** would stop the cross-column joins that matching depends on.
