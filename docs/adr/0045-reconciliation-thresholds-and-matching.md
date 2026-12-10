# ADR-0045: a reconciliation's percentage tolerance, and certification by its matching

Status: proposed with Stage 17a. Date: 2026-12-10. Implements 17a of [stage-17-plan.md](../stages/stage-17-plan.md) ("17a decisions", as detailed on 2026-12-10).

## Context

A reconciliation's tolerance for an unexplained difference was an amount per currency (ADR-0023). BlackLine also takes a percentage of the balance, so a large account isn't held to a small account's amount. And a reconciliation supported by a match set (Stage 15e-3) still waited for a person, even when the matching had read the period's data and every item still open was in transit. BlackLine certifies those from the matching itself.

## Decision

### The percentage tolerance and the matched rule (17a)

- **The allowance.** A profile may give `tolerance_bps`, 0 to 10,000 basis points of the GL balance, beside its amount per currency. The difference allowed is the larger of the two: the amount, and the percentage of the GL balance's absolute value rounded down to a minor unit (`allowance`).
  - Before a GL balance is read, the allowance is the amount. A tie is the amount's.
  - A reconciliation copies the percentage when it is generated, as it copies the rest of its profile (migration 0034; those generated before keep 0, so their allowance is their amount, as it was).
  - The allowance follows the GL balance as each refresh reads it.
  - Preparing, the auto-certification rules and the close gate's `within_tolerance` use it where they used the amount.
  - A refusal to prepare names the allowance and, when the percentage gives it, the percentage.
- **The matched rule** (`auto_certify: matched`) is for a low or medium risk profile supported by a match set, and only such a profile. After a refresh, it certifies an open reconciliation when all of these hold:
  - the match set's latest run in the entity settled after the period's end, so the run read the period's data;
  - the unexplained difference is within the allowance;
  - no item still unmatched from the period's end, in any currency, is older than the profile's `stale_after_days` (1 to 3,650, default 30) at the period's end. Items matched by a match that cleared after the period's end are in transit and explained. BlackLine calls this "in-transit items agree".
- **The oldest item still open** is read with the rest of the match set's side, at the same version of `match.items`. It is one more read-path query, sorted by transaction date and the table's key, and only for reconciliations supported by a match set. It is recorded in the reconciliation's matching read as `oldest_open_on`.
- **The evidence** records the run, when it settled, the items open, the oldest item's age, the limit and the allowance. A refresh the rule doesn't certify records why in the reconciliation's history. As for the other rules, a person who sends it back or reopens it turns the rule off for that reconciliation.
- **On screen:** the tolerance reads "USD 1.00, or 1% of the GL balance if more: USD 100.00 now". The difference is judged against the allowance. A matching certification says what the matching showed.

## Consequences

- A large account can be held to a percentage, without a small amount that would never be met or a large one that would let a small account's errors through.
- A reconciliation the matching explains is certified the moment a refresh after the period's end reads it, and the close waits only for the ones that need a person.
- The matched rule trusts the match set's own rules: a match set whose rules match too loosely would certify too readily. Matching's own maker-checker on the match set (Stage 15) is the control on that.
- Every refresh of a reconciliation supported by a match set makes one more small read-path query.
