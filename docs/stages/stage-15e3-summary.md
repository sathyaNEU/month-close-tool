# Stage 15e-3 summary: reconciliations and journals from matching

## What this part delivers

Matching's open items reach the close without anyone retyping them ([stage-15-plan.md](stage-15-plan.md), "15e decisions", decision 3; [ADR-0039](../adr/0039-reconciliations-and-journals-from-matching.md)). This is the third and last part of 15e.

- **A reconciliation supported by a match set.** A reconciliation profile may take its supporting balance from one side of a match set: the items open at the period's end. For example, Stripe payouts sent but not yet credited by the bank.
  - An item counts when it is dated on or before the period's end and was still unmatched then. It counts whether it is still unmatched now, or was matched by a match that cleared after the period's end. So October's balance stays October's when a payout is matched with a November bank credit.
  - Each run writes the day each match cleared, the latest date among its members, on its items (`match.items.cleared_on`).
  - A refresh reads the GL balance and the match set's items, both through the read path, the items at one version. It records the total in the reconciliation's currency (negated where the account carries the opposite sign), the counts, the items in other currencies apart, and the match set's run they come from. The balance can't be typed in, and one that moved sends a signed-off reconciliation back to open.
  - The reconciliation's page shows the items it counted, still unmatched or cleared after the period's end, each linked to its item.
  - A profile set naming a match set that isn't active, or doesn't match in the profile's entities, can't be activated.
- **Picked items handed on.** In the workspace, items picked in one currency (up to 100) become:
  - **one reconciling item** on an open reconciliation of the working period, timing or adjustment, of their total, its reference naming them, by the reconciliation's preparer;
  - **or a draft journal** from a journal template: a line for each item and one balancing line, with the dimensions each account needs. The draft then goes through approval like any other.
  - Each item is linked to what it went to, and each hand-off is audited. An item held by a reconciling item still listed, or a journal not cancelled, can't be handed on again. Two hand-offs at once take turns, and a reconciliation that counts the match set's items already isn't offered. An item's page lists what it was handed on to.
- **The evidence pack** carries each reconciliation's match set read, and the links of the period's reconciling items and journals.

## How it was checked

- **The reference engine:** a matched item carries the day its match cleared and no other item does; rows written before the column existed get theirs from the next run, once.
- **Spark, on a local lake:** the match_ref job writes `cleared_on` with the rest of each item, and the items table has the column after DDL V015.
- **The contract:** a profile names a match set and a side only when its supporting balance is a match set's; the side is `a`, `b` or `c`.
- **The read path:** a first page, or a group, may be read at a version named, so several reads see one moment; a cursor carries its own.
- **The app:**
  - The supporting balance is the side's items open at the period's end: open, suggested, in transit and held items dated by then, and items matched since by a match that cleared after it. Others in another currency are counted apart, and a negated profile records the opposite sign.
  - The list is read at the version the refresh read, whatever runs wrote since. A typed balance is refused for such a reconciliation, and a reconciliation of another kind lists nothing.
  - A profile set naming a match set that isn't saved, or doesn't match in the profile's entity, is refused.
  - Hand-offs: the reconciling item's total, reference and day; the journal's lines; the links; refusals of an item handed on already until it is let go, of a reconciliation counting the match set, of picks at another version, voided, in two currencies, not found, or more than 100; of people who may not do it. Two hand-offs of one item at once link it once (a threaded test that fails without the turn).
  - Every new POST replays, the authorization matrix covers the four new routes, every list is paged or bounded, and migration 0027 goes down and up again with the app's privileges intact.
- **On the stack:** a copy of the bank template whose side b reads a registered table holding one credit, two months late.
  - The late rule suggests it. October's reconciliation of the payouts counts all three, open.
  - alice confirms the suggestion, and the run it starts matches the payout with a November date. A second refresh counts the same total: two still open, one cleared after October's end.
  - One payout goes to October's cash reconciliation as a timing item. It is refused for the reconciliation that counts it, and refused the second time. Another goes to a draft journal, which is then cancelled. Each item's links show what holds it.
- **In the browser, with axe:**
  - a reconciliation's match set items, open and cleared after the period's end, read after a refresh;
  - two payouts picked in the workspace becoming a timing item on November's cash reconciliation (the reconciliation counting them isn't offered);
  - a third becoming a draft journal from the standard template.
- **On the design mock,** before the stack run: the dialogs' answer stayed open after the picks were cleared (it closed with them, a fix), and an item's dimmed links are underlined, as axe asked.
- **The threat model** has T66 to T68:
  - items counted twice, or their links changed;
  - items handed on, or read, by people who may not;
  - a supporting balance that isn't the period end's.

## Changes from the plan

ADR-0039 lists them:

- The run writes the day each match cleared, and the refresh reads two grouped queries at one version. The read path's queries have no joins.
- The page lists the items still unmatched and those cleared after the period's end apart.
- A match set's items can't be handed to the reconciliation its balance counts them in.
- A profile set's match sets are checked, as its accounts are.
- The journal's date is the person's, the period's end by default.
- The evidence pack carries the links.

Two more:

- A match-set reconciliation's refresh button says it reads the match set's items too.
- The UI keeps the reconciliation dialog's answer, with its link, until it is closed.

## Needs your decision

Nothing new. T61 and T64 (personal data in uploaded files and registered tables) still wait.

## Packages

None new.
