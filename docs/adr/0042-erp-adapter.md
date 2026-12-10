# ADR-0042: the ERP adapter

Status: proposed with Stage 16c-1. Date: 2026-12-10. Implements 16c-1 of [stage-16-plan.md](../stages/stage-16-plan.md) ("16c decisions", as detailed on 2026-12-10); 16c-2 and 16c-3 add to it.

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

## Consequences

- With an adapter, a journal the ERP would refuse no longer enters the GL. One it rejects after its check is in the GL until it is reversed, and says so.
- A posting run waits for the ERP's check of up to 500 journals, at most the timeout per 200.
- The ERP's answers are evidence: an auditor sees each check, post and reversal, and what the ERP said.
- The stand-in keeps documents only while it runs. The stack is made fresh for each gate, and the app keeps every answer anyway.

## Changes from the plan

1. **The adapter covers named entities,** not only the whole install. On the stack the stand-in serves EU01 and the outside feed serves US01, so one install shows both ways.
2. **The stand-in keeps its documents in memory,** not in a store of its own: the app's image runs without a writable home, and the app keeps every answer.
