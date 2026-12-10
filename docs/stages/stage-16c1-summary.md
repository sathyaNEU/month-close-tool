# Stage 16c-1 summary: the ERP adapter

## What this part delivers

The first of 16c's three parts ([stage-16-plan.md](stage-16-plan.md), "16c decisions" as detailed on 2026-12-10; [ADR-0042](../adr/0042-erp-adapter.md)). 16c-2 adds file extracts; 16c-3 the screens, imports that submit, and the stack and browser tests.

- **An adapter behind three calls:**
  - check journals before posting;
  - post them once the GL has taken them;
  - reverse a document.

  The install chooses it, and the entities it covers. Without one, an outside feed writes the ERP's documents back, as before. On the stack, EU01's journals go through a stand-in ERP, and US01's keep the feed.
- **Checking before posting:**
  - A posting run asks the ERP about the journals it would take.
  - One the ERP refuses stays approved, with the ERP's reason and when on it. The run lists it as skipped, with why, and the rest post.
  - A batch waits whole.
  - When the ERP can't be asked, nothing posts, and the run says why.
- **Sending:** the journals the GL took are sent to the ERP.
  - An accepted one becomes confirmed, with the ERP's document and a link to it.
  - A rejected one becomes "Rejected by the ERP", a new status, with the ERP's message.
  - While the ERP is down, they wait and are sent again five minutes later.
- **Correcting a rejection:** the rejected journal is reversed in the GL, and that reversal is never sent to the ERP, which never took the original. Copying the journal gives a new draft to correct and submit (`POST /journals/{id}:copy`). A confirmed journal's reversal is sent as a reversal of its document.
- **The write-back** takes a rejection beside a confirmation, with the ERP's message and a link (http or https only).
- **Every answer is kept:** each check, post and reversal, with what the ERP said. A journal's answers are read through the API, and the period's evidence pack carries them.
- **The stand-in ERP** on the stack keeps what it is sent and answers as an ERP would. Its chart lacks account 5021, and it rejects an EU01 journal above 30,000.00 after the check has passed it.
- Migration 0030, threats T79 to T81, gate 16c1.

## How it was checked

- **The app, with a fake ERP:**
  - a journal on an unknown account stays approved with the ERP's reason while the other posts;
  - a batch with one refused journal waits whole;
  - an ERP that is down lets nothing post, with why;
  - two posted journals survive an outage, then one is confirmed with its document and link and the other rejected above the limit;
  - the rejected one's reversal is never sent, and its copy is a draft with the same lines;
  - the confirmed one's reversal reverses its document;
  - each period's evidence pack holds its answers;
  - the write-back records a rejection beside a confirmation, takes the same answers again, and refuses a confirmation of a rejected journal, a rejection with no message, and a link that isn't http or https;
  - without an adapter, nothing is checked.
- **The stand-in and the adapter's client:**
  - the rules read from the environment;
  - refusals for an unknown account and a closed period;
  - one answer per journal and revision;
  - the limit;
  - a document reversed once;
  - it refuses to run outside local;
  - the client's answers from a real HTTP round trip, and an ERP's link kept only when it is http or https;
  - every journal failed when nothing answers.
- **Everywhere else:**
  - every POST replays, the copy included;
  - the access matrix and the route inventory cover the two new routes;
  - migration 0030 goes down and up;
  - the app can't change or delete an answer.
- **A flaw found and fixed while writing the threat model:** the adapter kept any link the ERP gave. It now keeps only http and https links, as the write-back does.

## Changes from the plan

ADR-0042 lists two:
- the adapter covers named entities, so the stack shows both ways at once;
- the stand-in keeps its documents in memory.

## Needs your decision

Nothing new. The adapter for Workday is Stage 22.

## Packages

None new.
