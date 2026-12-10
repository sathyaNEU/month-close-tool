# ADR-0042: the ERP adapter

Status: proposed with Stage 16c-1, 16c-2 and 16c-3. Date: 2026-12-10. Implements 16c of [stage-16-plan.md](../stages/stage-16-plan.md) ("16c decisions", as detailed on 2026-12-10).

## Context

Since Stage 7b, `posted` means the Databricks GL took a journal. An outside feed then writes the ERP's document numbers back through `POST /posting/status`, and the journal becomes `erp_confirmed`.

Nothing asked the ERP before posting, so a journal the ERP would refuse went into the GL first and the refusal arrived later, if at all. And nothing could post to an ERP that has no feed of its own.

BlackLine posts through ERP connectors and takes the ERP's answer back: a status code, a message and a link to the document. Workday's connector is Stage 22. This record sets the shape all of them share.

## Decision

- **An adapter behind three calls** (`close_app.erp`):
  - `check(journals)`: each journal is acceptable, or refused with the ERP's code and message;
  - `post(journals)`: each is accepted with a document id and a link, or rejected with a code and message;
  - `reverse(journal, revision, document)`: a document is reversed, answered the same way.

  Each call takes many journals and is idempotent by journal and revision: the same journal sent again gets the same answer. Calls go out with a timeout (`CLOSE_ERP_TIMEOUT_S`, 10 s by default), never inside a database transaction. An ERP that can't be reached answers every journal `failed`, and nothing changes but the record of the attempt.
- **The install chooses its adapter** (`CLOSE_ERP_ADAPTER`):
  - `none`, the default: nothing is checked, and an outside feed writes back, as before;
  - `standin`, the local stack's (below), which settings refuse outside local.

  `CLOSE_ERP_ENTITIES` names the entities whose journals go through the adapter (none listed: every entity's). The others keep the outside feed. On the stack, EU01 goes through the stand-in and US01 keeps the feed, so the existing write-back tests are unchanged.
- **Checking before posting.** Before a posting run's transaction, the journals it would take now are sent to the ERP's check: the same pick, whole batches, the requester's own left out.
  - The run then freezes only those the ERP accepted at the revision it checked.
  - A journal it refused stays `approved`, with the ERP's reason and when on it (`erp_check_reason`, `erp_checked_at`). The run lists it as skipped with why, and the next run checks it again.
  - A journal approved since, changed since, or that the ERP couldn't be asked about, waits for the next run.
  - A batch posts whole or waits whole.
- **Sending.** With an adapter, a scheduler task (`erp-send`) sends the journals the GL took and the ERP hasn't, 100 a tick.
  - They are claimed with `FOR UPDATE SKIP LOCKED` and `erp_sent_at`, so instances share them.
  - An accepted journal becomes `erp_confirmed`, with the document and its link.
  - A rejected one becomes `erp_rejected`, a new status, with the ERP's message.
  - When the ERP can't be asked, the journals stay `posted` and are claimed again after five minutes.
- **Reversals.** A reversal of a confirmed journal is sent as a reversal of its document. A reversal of a rejected journal is never sent (`erp_skip`): the ERP never took the original.
- **Correcting a rejection.** The rejected journal is reversed in the GL, and copied into a new draft (`POST /journals/{id}:copy`) that goes through review like any other. The ledger keeps what it posted.
- **The write-back takes a rejection** beside a confirmation, as BlackLine's does: `status` (`confirmed` or `rejected`), the ERP's `message`, and a link (`url`). The link is shown as one, so only http and https are taken. The same answer again is a no-op, and a different one is refused.
- **Every answer is kept** in `erp_postings`, insert-only: the call, the adapter, the outcome, and the ERP's code, message, document and link. Journal readers read a journal's answers (`GET /journals/{id}/erp-answers`), and the period's evidence pack carries them.
- **The stand-in ERP** (`close_app.erp.standin`, the `erp-standin` service on the stack) keeps what it is sent, in memory, and answers as an ERP would. Its rules come from its environment:
  - accounts its chart lacks, refused by a check and rejected by a post (the stack: 5021);
  - periods closed in it;
  - an approval limit per entity, above which a post is rejected after its check passed (the stack: EU01 above 30,000.00).

  It reuses the app's image and refuses to run outside local.
- Migration 0030: the new status, the ERP columns on journals and `erp_postings`.

### File extracts (16c-2)

For an ERP without a connector, the journals the GL took go out as files.

- **What an extract takes:** an entity's journals of one period that the GL took and the ERP hasn't answered for (`posted`), that the ERP would take (not a reversal marked `erp_skip`), and that no earlier extract holds. They go in number order, at most 2,000 journals and 50,000 ledger lines, while every total stays a number JSON holds exactly. The next extract takes the rest; with nothing left, making one is a 409.
- **An extract is a record,** not a stored file (`journal_extracts` and `journal_extract_journals`, insert-only). It holds:
  - the entity and period, who made it and when;
  - each journal it holds, with the revision and content hash it holds it at;
  - its manifest and the manifest's SHA-256.

  On download its files are made again from the record, in one snapshot, and checked against the manifest. A journal at another revision or content hash, or a file whose rows, bytes or SHA-256 differ, refuses the download (409). The app keeps no copy and holds no object-store keys.
- **Layout 1:**
  - `journals.csv`: one row a journal;
  - `journal_lines.csv`: one row a ledger line, as the GL took it. A foreign-currency journal's lines carry their functional amounts, and its FX rounding line is there too, as `posting_queue` gave them to the posting job;
  - `journals.jsonl`: one journal a line with its lines, in canonical JSON.

  Amounts are integer minor units, and a rate is a decimal string. Times are UTC, so the files are the same whatever the database session's time zone. CSV text that starts like a formula gets a leading apostrophe, as in the evidence pack (CWE-1236). The JSON lines hold the text exactly.
- **The manifest** (`manifest.json`, canonical JSON) holds:
  - the layout version, the extract, the entity and period, who made it and when;
  - the journal and line counts;
  - the totals per currency and per functional currency;
  - each file's rows, bytes and SHA-256.
- **A journal reaches the ERP once.** An entity whose journals go through the ERP's connector has no extracts (409). The connector's sending task never claims a journal that an extract holds, so an install that later turns on a connector doesn't send them again.
- **Routes:**
  - `POST /journal-extracts` (`journal.post`, idempotent): make an extract;
  - a list, newest first, a page at a time;
  - what the next extract would take (`/journal-extracts/waiting`);
  - one extract, with the journals it holds;
  - its download as a ZIP.

  Reading and downloading need `journal.export`, as the journal population does (controllers and auditors). A machine client takes posted journals from the ERP feed (`GET /gl/postings`). Making an extract is audited (`journal.extract`), and so is each download (`journal.extract_download`, with the ZIP's SHA-256). The period's evidence pack carries the extracts and the journals each holds.
- Migration 0031: the two tables, a journal in one extract (`journal_extract_journals_one`), and the index for a period's journals waiting for the ERP (`journals_to_extract`).

### On screen, and imports that submit (16c-3)

- **A journal's page shows the ERP's answer.** Its panel, "The ERP", shows one of these:
  - why the ERP's check refused an approved journal, and when;
  - that a posted journal waits for the ERP's answer, or is never sent (the reversal of a rejected one);
  - the document of a confirmed one, linked in a new tab;
  - when a journal was rejected.

  It also shows the file extract that holds the journal, if any, and every answer the ERP gave. A rejected journal shows the ERP's message above it all.
- **Correct it**, on a rejected journal, for those who may prepare journals in its entity. It reverses the journal in the GL (unless it already is) and copies it into a new draft, each step with its own idempotency key, so trying again repeats neither. Both are drafts, and both go through review like any journal. Any journal can be copied (**Copy**).
- **A posting run lists the journals it left out,** each with why: the requester's own, a full run, a batch that waits whole, or what the ERP's check refused (`PostingSkip`, typed in the API).
- **The ERP file extracts page** (Reporting) is for the working entity and period. It shows what waits for the next extract and lets those who may post make one. It lists the extracts, newest first, each with its totals and a download link. An entity with a connector says so instead.
- **An import may submit what it creates** (`POST /journal-imports?submit=true`, a choice on the import screen). Each journal is submitted as if by hand, in the import's transaction: routing, attachments, separation of duties and rates are all checked. Foreign-currency journals' rates are looked up before the transaction.

  The import is still all or nothing. A journal that can't be submitted refuses the import: nothing is created, and the import is recorded as rejected, naming each journal that can't be submitted (up to 100) and why, at the row it starts on.
- A journal's JSON says which extract holds it (`extract_id`).

## Consequences

- With an adapter, a journal the ERP would refuse no longer enters the GL. One it rejects after its check is in the GL until it is reversed, and says so.
- A posting run waits for the ERP's check of up to 500 journals, at most the timeout per 200.
- The ERP's answers are evidence: an auditor sees each check, post and reversal, and what the ERP said.
- The stand-in keeps documents only while it runs. The stack is made fresh for each gate, and the app keeps every answer anyway.
- An extract's files are made on each download, so a download costs a read of its journals and lines (50,000 at most), and the record stays small. An ERP that imports a file twice gets the same bytes twice. The ERP's own import has to recognise a journal it already took, by its id and revision.
- A journal an extract holds stays `posted` until the ERP's answer comes back through the write-back.

## Changes from the plan

1. **The adapter covers named entities,** not only the whole install. On the stack the stand-in serves EU01 and the outside feed serves US01, so one install shows both ways.
2. **The stand-in keeps its documents in memory,** not in a store of its own: the app's image runs without a writable home, and the app keeps every answer.
3. **An extract takes only what waits** (16c-2): each journal goes into one extract, and a later extract of the same period takes what was posted since. The plan's "each entity's posted journals of a period" is the sum of its extracts.
4. **Reading extracts needs `journal.export`,** not `journal.post`, so auditors can read and download them too.
5. **Copy is offered on every journal** (16c-3), not only on a rejected one: the copy route was there, and preparers use it to start a journal like another.
