# Stage 16b-1 summary: journal rules as configuration

## What this part delivers

The first of 16b's three parts ([stage-16-plan.md](stage-16-plan.md), "16b decisions" as detailed on 2026-12-10; [ADR-0041](../adr/0041-journal-rules.md)): a journal rule as configuration, under maker-checker. 16b-2 runs rules and makes their journals; 16b-3 builds them on screen.

- **A journal rule** belongs to its entity, as a recurring journal does. It names:
  - **what it reads:**
    - a match set's matched groups whose difference isn't zero;
    - a match set's items on one side still open some days after their date (up to an amount per currency, if it says);
    - or a reconciliation profile's adjustment items with no journal, or only a cancelled one;
  - **the journal it makes of each:** its template, its owner (who prepares it), a description, header values, and two lines. The source's amount goes to one account, a debit when it is positive, and the balancing line to another.
  - **its period:** the source's date, the reconciliation's period, or the first open period;
  - **its posting:** reviewed, or posted directly.
- **The approval matrix** gains a third kind of journal that may skip approval: a rule's, when the rule posts directly, within the same caps per currency as recurring journals and reversals. The matrix builder has the switch.
- **Saving and activating** check the rule:
  - its journal against its template, the chart and the dimensions;
  - its source covering its entity;
  - and, to activate, an owner who prepares journals there and, to post directly, a matrix that allows it.
- **What an active rule uses stays.** Its template, match set and reconciliation profiles can't be retired. A new version of the match set that stops matching in its entity, or of the profile set that drops its profile, can't be activated.
- **Two samples:**
  - cash reconciliation adjustments, booked to suspense for review;
  - payment provider fee differences on the orders-to-Stripe match set, posted directly up to the cap.

## How it was checked

- **The contract:**
  - the three sources and the defaults;
  - nine ways a rule contradicts itself, each refused;
  - a reclass between dimensions of one account allowed;
  - a source made into a two-line journal sided by the sign of its amount, and none for no amount;
  - rule journals skipping approval only where the matrix lets them and within the cap.
- **The app:**
  - Saving refuses an unknown template, an account the chart doesn't have (reported at the rule's line), an unknown match set or one that doesn't match in the entity, and an unknown profile or one that doesn't reconcile there.
  - Activating refuses an owner who doesn't prepare journals in the entity (a preparer in another entity doesn't count) and a direct posting the matrix doesn't allow.
  - Retiring the template, the match set or the profiles an active rule uses is refused, naming the rule. So is activating versions that drop what it reads. Once the rules are retired, all of it can go.
  - Every sample (now 50) goes from draft to active; every POST replays, the rule's maker-checker included; the authorization matrix covers the rules' routes in their entity; migration 0028 goes down and up again.
- **Building a sample found a flaw:** the fee-differences sample's PSP clearing line needed the chart's required `psp` dimension. Saving refused it, as it should, and the sample now names Stripe.
- **The UI:** the matrix builder reads the sample matrix back as it is, rule journals' bypass included; the configurations page lists journal rules, edited as JSON until 16b-3.
- **The threat model** has T73 (a rule set up to make journals its people couldn't, or to skip approval) and T74 (what an active rule reads taken from under it).

## Changes from the plan

ADR-0041 lists four for 16b as a whole:
- a rejected journal releases nothing (rejection returns it to draft);
- rules after a matching run go through a due list (16b-2);
- journals gain `original_period` (16b-2);
- an open-items rule may cap its amounts.

## Needs your decision

Nothing new.

## Packages

None new.
