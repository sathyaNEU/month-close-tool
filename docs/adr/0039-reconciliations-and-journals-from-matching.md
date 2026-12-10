# ADR-0039: reconciliations and journals from matching

Status: proposed with Stage 15e-3. Date: 2026-12-10. Implements 15e-3 of [stage-15-plan.md](../stages/stage-15-plan.md) ("15e decisions", decision 3, as detailed on 2026-12-10), with the changes the build made, listed at the end.

## Context

Matching finds what doesn't match. Two things follow from that at a month's end, and BlackLine's matching does both:

- **A reconciliation's supporting balance.** A clearing or in-transit account is reconciled against the items still open at the period's end. For example, payouts sent but not yet credited by the bank. Until 15e-3 a preparer typed that balance in, or the supporting-balances job computed it for three fixed sources ([ADR-0023](0023-account-reconciliations.md)).
- **Items handed on.** An item that won't match becomes a reconciling item on a reconciliation, or a journal that books it. Until 15e-3 a preparer retyped it into either.

The same constraints hold as for every other read and write:

- Matching results are read through the read path ([ADR-0033](0033-matching-results.md)); the app never reads the lake directly.
- Reconciliations, reconciling items and journals keep their own workflows: their preparers, maker-checker, and audit ([ADR-0023](0023-account-reconciliations.md), [ADR-0016](0016-journal-workflow.md)).
- A refresh reads outside any transaction, then records what it read in one.

## Decision

### A reconciliation supported by a match set (15e-3a)

- **The profile names it.** A reconciliation profile's `supporting` may be `match_set`, with `matching`: the match set, the side whose items support the account (`a`, `b` or `c`), and whether their amounts are negated to the account's sign. `matching` is named then, and only then. The profile, not the data source, names it: the profile already says where each reconciliation's supporting balance comes from, under maker-checker, and one data source can feed several match sets.
  - A profile set's version is refused (`unknown_match_set`, `match_set_entity`) unless each match set it names is saved, or active at activation, and matches in every entity the profile applies to.
- **Open at the period's end.** An item counts when it is on the side, in the entity, dated on or before the period's end, and either:
  - still unmatched (open, suggested, in transit or held), or
  - matched by a match that cleared after the period's end.

  The supporting balance is the period end's, not today's: a payout matched in November with a bank credit dated in November was still in transit at October's end.
- **When a match cleared** is the latest transaction date among its members. The `match_ref` job writes it on each matched item (`match.items.cleared_on`, DDL V015). Rows written before V015 get theirs from the next run, once.
- **A refresh** reads the GL, then the match set through the read path: two grouped queries of `match.items`, the second at the version the first pinned, so both see one moment. It records:
  - the total in the reconciliation's currency as the supporting balance, negated if the profile says so;
  - the counts and totals of the two kinds of item, the items in other currencies counted apart (and named in the note), the version read, and the match set's latest run (`reconciliations.matching_read`, migration 0027).

  A balance that moved sends a signed-off reconciliation back to open, as a computed balance does. It can't be typed in. A match set with no run in the entity leaves the balance unread, and the refresh says so.
- **The reconciliation's page** lists the items it counted, a page at a time, read at the recorded version: still unmatched, or cleared after the period's end, each with its date, reference, amount, status at the read and age, linked to the item. Anyone who reads journals in the entity reads it (`GET .../reconciliations/{entity}/{period}/{profile}/matching-items`).
- **The evidence pack** carries the recorded read with the reconciliation (`reconciliations.csv`).

### Picked items handed on (15e-3b)

From the workspace, with 1 to 100 items picked in one match set, entity and currency, each named with the version the person saw:

- **To a reconciliation** (`POST /api/v1/matching/sets/{id}/to-reconciliation`):
  - one reconciling item, timing or adjustment, of the picks' total, on an open reconciliation of the period in the entity and in its currency;
  - its reference names the items, and the day it arose is the earliest of theirs;
  - its preparer adds it, as they add any item (`close.prepare`, and `matching.read` in the entity);
  - each pick is linked to it (`reconciliation_item_matches`).
- **To a journal** (`POST .../to-journal`):
  - a draft from a journal template the entity uses: one line per pick to the account named, on the side its amount's sign says, and one balancing line to another account, in the picks' currency, with the dimensions each account needs;
  - a journal preparer who reads matching in the entity does it;
  - the draft is an ordinary journal, its source `matching`, validated, routed and approved as any other;
  - each pick is linked to it (`journal_match_items`).
- **Checked first:**
  - the picks are read through the read path; one not found, one whose version moved on, a voided one, or picks in more than one currency are refused;
  - an item linked to a reconciling item still listed, or to a journal not cancelled, is refused with the links that hold it, so nothing is counted twice; removing the item, or cancelling the journal, lets it go;
  - a reconciliation whose supporting balance is the same match set's items is refused: it counts them already.
- **Each is one audit event** naming the items (`matching.to_reconciliation`, `matching.to_journal`), under an idempotency key. The links are insert-only, and the evidence pack carries those of the period's reconciling items and journals (`reconciliation_item_matches.csv`, `journal_match_items.csv`).
- **An item's page shows its links:** each reconciling item or journal, and whether it still holds the item (`GET .../items/{item}/links`, for those who read matching).

### On screen

- A reconciliation supported by a match set names it, its side and its sign, and shows the items it counted, open or cleared after the period's end, below the reconciling items. Its refresh button says it reads the match set's items too.
- The workspace's picks bar gains "Add to a reconciliation" and "Draft a journal", for those who may do each:
  - the reconciliation dialog offers the period's open reconciliations in the items' currency, short of any that counts the match set's items;
  - the journal dialog offers the entity's templates, their accounts, and the dimensions each account needs.
- An item's page lists what it was handed on to. A journal drafted from matching says so.

## Consequences

- A reconciliation of a clearing account now ties to matching without anyone retyping a number, and its balance is the period end's even when the matching is done later.
- Handing items on doesn't change their matching status. A payout handed to a reconciliation as a timing item stays open in its match set until its bank line matches it; the link says what holds it.
- A journal drafted from matching moves the GL, not the match set. Where the journal books an item away (written off, parked in suspense), people close the item in matching as well (a hold, or a match by hand). Closing the item when its journal posts is left for later.
- A profile set names match sets by id. A match set retired while a profile names it blocks the next version of the profile set at activation, as an account retired from the chart does, until the profile is changed.
- The read of a reconciliation's items is the read path's, at a pinned version: within the reach of the table's Delta history, as every paged read is.

## Changes from the plan

1. **"When it cleared" is written by the run, not worked out by the refresh.** The plan had the refresh find matches whose members are all dated on or before the period's end. The read path's queries are one table's filters and groups, with no joins, so the run writes each matched item's `cleared_on`, and the refresh is two grouped queries at one version.
2. **Two sections, not one list.** The reconciliation's page lists the items still unmatched and those cleared after the period's end apart, as a preparer asks of each why it is open.
3. **No reconciling item of a match set's items on its own reconciliation.** The plan didn't say; the build refuses it, on the server and in the dialog, since the supporting balance counts those items already.
4. **The profile set's references are checked.** A match set named must be saved, or active at activation, and match in the profile's entities, as the profile's account must be in the chart.
5. **The journal's date is the person's.** The plan dated the draft the period's end. The dialog offers the period's end, and the person may change it within the open periods, as for any draft.
6. **The evidence pack carries the links,** for the period's reconciling items and journals.
