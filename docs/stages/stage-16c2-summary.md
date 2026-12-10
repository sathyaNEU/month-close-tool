# Stage 16c-2 summary: journal file extracts

## What this part delivers

The second of 16c's three parts ([stage-16-plan.md](stage-16-plan.md), "16c decisions" as detailed on 2026-12-10; [ADR-0042](../adr/0042-erp-adapter.md), "File extracts (16c-2)"). 16c-3 adds the screens, imports that submit, and the stack and browser tests.

- **File extracts for an ERP without a connector.** A controller makes an extract of an entity's period. It takes the journals the GL posted and the ERP hasn't answered for, in number order, and leaves out any that an earlier extract holds.
  - Each journal goes into one extract. A later extract of the same period takes what was posted since.
  - One extract holds at most 2,000 journals and 50,000 ledger lines, and the next takes the rest.
  - A reversal the ERP must never take (that of a journal it rejected) is left out, as the connector leaves it out.
- **Three files and a manifest, in layout 1:**
  - `journals.csv`: a row for each journal;
  - `journal_lines.csv`: a row for each ledger line, as the GL took it. A foreign-currency journal's lines carry their functional amounts, and its FX rounding line is included;
  - `journals.jsonl`: one journal per line, with its lines.

  The manifest holds the counts, the totals per currency and per functional currency, and each file's rows, bytes and SHA-256. CSV text that starts like a formula gets a leading apostrophe; the JSON lines keep it exactly as typed.
- **An extract is a record,** not a stored file. The record holds:
  - which journals it holds, at which revision and content hash;
  - who made it and when;
  - its manifest.

  Each download makes the files again from the record and checks them against the manifest: the same bytes every time. If a journal or the record has changed, the download is refused. The app can't change or delete a record.
- **A journal reaches the ERP once.** An entity whose journals go through the ERP's connector can't have extracts. The connector never sends a journal that an extract holds, so turning on a connector later sends nothing twice.
- **Routes:**
  - make an extract (controllers);
  - list extracts, newest first, a page at a time;
  - see what the next extract would take;
  - read one extract, with its journals;
  - download it as a ZIP.

  Reading and downloading are for controllers and auditors, as the journal population is. Making an extract and each download are audited, and the period's evidence pack holds the extracts.
- Migration 0031, threats T82 to T84, gate 16c2.

## How it was checked

- **The extracts** (`test_journal_extracts.py`, 7 tests):
  - a USD journal and a EUR journal with a cent of rounding: six ledger lines, the totals per currency and functional currency, and every file's SHA-256, rows and bytes as the manifest says;
  - a formula guarded in the CSV and exact in the JSON lines;
  - the same ZIP on a second download;
  - the audit trail of making and downloading;
  - the limits: two journals, then the rest, then a 409 with nothing left, and a line limit that splits two journals;
  - a journal confirmed, rejected, or marked never to be sent is left out;
  - a journal's text changed under an extract, a record's content hash, and a manifest each refuse the download; putting the text back lets it through again;
  - an entity with a connector is refused, and the connector sends the journal posted later, never the extracted one;
  - the files are made again in two other session time zones;
  - the list's pages, a cursor that is its caller's own, one extract's journals, `journal.export` needed to read one, and the evidence pack's two new files.
- **Everywhere else:**
  - every POST replays, an extract included;
  - the access matrix covers the five routes, with an extract in its shared setup;
  - every route declares its access;
  - the waiting journals, the list, and the connector's sending query each read an index (the last one is newly checked);
  - migration 0031 goes down and up, and the app can't change or delete an extract's record.

## Changes from the plan

ADR-0042 lists two:
- an extract takes only what waits, so a period's posted journals are the sum of its extracts;
- reading extracts needs `journal.export`, so auditors can read and download them too.

## Needs your decision

Nothing new. Still open from earlier parts:
- the AI assistance provider;
- close-dev's sample;
- personal data in uploaded files and registered tables;
- the email service for 16d.
