# Stage 16c-3 summary: the ERP on screen, and imports that submit

## What this part delivers

The last of 16c's three parts ([stage-16-plan.md](stage-16-plan.md), "16c decisions" as detailed on 2026-12-10). [ADR-0042](../adr/0042-erp-adapter.md) records it in "On screen, and imports that submit (16c-3)". With it, 16c is complete.

- **A journal's page shows the ERP's answer,** in a panel called "The ERP":
  - why the ERP's check refused an approved journal, and when (it stays approved, and the next run asks again);
  - that a posted journal waits for the ERP, or is never sent (a reversal of a rejected one);
  - a confirmed journal's document, linked in a new tab;
  - the file extract that holds the journal;
  - every answer the ERP gave, in a list that folds open.
- **A rejected journal shows the ERP's message and Correct it.** Correcting makes a reversal, which takes the journal out of the ledger and is never sent to the ERP, and a copy to fix and submit. Both are drafts, so both are reviewed. Trying again after a failure repeats neither step. Any journal can now be copied (Copy).
- **A posting run lists the journals it left out, each with why:** the requester's own, a full run, a batch waiting whole, or what the ERP's check refused. Each links to its journal.
- **The ERP file extracts page** (Reporting) covers the working entity and period:
  - what waits for the next extract, and Make an extract for those who may post;
  - the extracts, newest first, with their totals and a download link each.

  An entity whose journals go through a connector says so instead.
- **An import may submit what it creates.** The import screen has a "Submit them for approval too" choice. Each journal is submitted as if by hand, in the same transaction, with its rate looked up first. It is still all or nothing: one journal that can't be submitted refuses the import, which creates nothing and names each such journal and why, at its row.
- The API types a posting run's left-out journals (`PostingSkip`), and a journal says which extract holds it.
- Threat T85, gate 16c3, and the browser and stack tests.

## How it was checked

- **The app:**
  - an import that submits routes each journal as if submitted by hand, the foreign-currency one with its rate frozen;
  - the same file without the choice makes drafts;
  - a journal that needs an attachment refuses the whole import, naming it at its row, and nothing is created;
  - a journal whose rate isn't published refuses it in the same way;
  - a journal says which extract holds it.
- **On the stack** (`test_22_erp.py`, EU01 through the stand-in ERP):
  - the posting run leaves out the journal on an account the ERP lacks, with the ERP's reason, and posts the others;
  - the ERP confirms the small journal with its document and link, and rejects the large one above its limit;
  - correcting it: the reversal posts and is never sent, and the copy, lowered under the limit, is confirmed.
- **In the browser, with axe** (`erp.spec.ts`):
  - a rejected journal corrected from its page, the copy then open as a draft;
  - an extract of US01's posted journals made and downloaded, and the journal saying it is in an extract.

  Both run on the next gate run, on a fresh stack.
- **The UI:** the type check, ESLint, the 123 unit tests and the build pass. The shell is 244,204 of its 256,000 gzip bytes.

## Changes from the plan

ADR-0042 adds one: Copy is offered on every journal, not only on a rejected one.

## Needs your decision

Nothing new. Still open:
- the AI assistance provider;
- close-dev's sample;
- personal data in uploaded files and registered tables;
- the email service for 16d.
