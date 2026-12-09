# Stage 11d summary: personal data, tokenized where it lands

## What this part delivers

The last part of Stage 11 ([stage-11-plan.md](stage-11-plan.md), "11d decisions" and "Gate 11d"). The decisions are in [ADR-0027](../adr/0027-tokenized-personal-data.md).

- **Tokens where the data lands.**
  - Every personal value in the landing data is replaced before its row is written: buyer and seller ids, tracking numbers, the payout references that carry a seller's id, a buyer's stored-value account, and a bank line's customer reference and remittance text.
  - The token is an HMAC of the value under the install's key, the same for the same value in every column. Matching, journaling and their results are unchanged.
  - Bank text keeps the payment and payout providers' names in clear, so template 3 still scopes bank lines by provider. Everything else in the text, a payer's name for instance, is a token.
- **The vault** (`pii.vault`) holds each token's value, by the entity whose rows carried it, or GLOBAL for bank lines and carrier invoices.
  - Only the jobs write it.
  - It keeps no deletion vectors, no statistics on values and a week of history, so an erasure really erases.
- **The key is the jobs' alone.** Locally it is in the jobs' own env file. On Databricks it is in a secret scope of its own (`close-<name>-pii`), which the jobs' service principal reads and the app can't. The installer makes it before any data lands, and `verify` checks it.
- **Reveal on request, and erasure.**
  - Two roles: `pii_viewer` reveals in the scope it holds; `privacy_officer` also erases people.
  - A reveal or a search is audited before its answer leaves, with its case and its tokens: never a value, and never the text searched for. The case is a reference, not free text, because the audit log can't be erased.
  - An erasure runs the new `pii_erase` job: the person's vault rows go in every scope, and their tokens stay in the books.
- **A page for it** under Administration, "Personal data": reveal tokens pasted in any text, find tokens by part of a value, and, for a privacy officer, the erasures and a way to request one.
- **The threat model:** T40 (personal data read in clear) is fixed, and T44 to T47 hold: a reveal outside its scope, the key leaking, an erased value surviving, and personal data in the audit log.

## Results

The gate's report, [stage-11d-report.md](stage-11d-report.md), is the record once it has run. Before it:

| Check | Result |
|---|---|
| Unit tests | tokens, the registry, re-keyed identities and the shared vectors (11); the generator: no clear value leaves it, every token in the vault before any row holds it, another key giving the same books (4, with its 14 earlier tests passing on tokenized data); the key's scope and the installer's check (3); only the jobs get the key locally (1) |
| Reference tests | every template family scores as before; the journal engine equals its oracle; two pinned digests changed, both because a payout's identity now carries a token: template 6's match set and the journal lines' |
| Spark tests | the lake holds personal values only in the vault (1); an erasure deletes a person's values in every scope, the files that held them go at the vacuum, and a fenced or malformed one deletes nothing (4); the journaling and supporting stand-ins on tokenized data (all passing) |
| Platform tests | the vault lookup on Spark Connect and on a SQL warehouse: the current version, values as parameters (7) |
| App tests | reveal, search and erasure (7); the authorization matrix with the two roles; every POST replayed but the two reads; the migrations |
| UI | type check, lint, and unit tests for picking tokens out of pasted text and checking a case reference (2) |
| Lint and types | ruff and mypy strict clean |

The browser tests and the workspace's check of a landed token run in the gate: they need the stack, and an install with 11d's code.

## Needs your decision

1. **Which columns are personal in your own data.** The registry lists the sample layout's. When the real inputs arrive (rule 14), the landing contract's personal columns are yours to name.
2. **Who holds the two roles,** and whether erasure should need a second person.
