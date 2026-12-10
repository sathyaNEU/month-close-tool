# Stage 16d-1 summary: comments and links on a journal

## What this part delivers

The first of 16d's two parts ([stage-16-plan.md](stage-16-plan.md), "16d decisions" as detailed on 2026-12-10; [ADR-0043](../adr/0043-journal-collaboration.md)). 16d-2 tells the next approvers when a journal reaches them.

- **Comments on a journal,** from anyone who may read it (preparers, approvers, controllers, auditors), at any status:
  - plain text of 1 to 4,000 characters, kept as written, line breaks included;
  - never changed or removed: the app's database role can't;
  - shown on the journal's page with who wrote each and when, oldest first (the first 500, and how many there are);
  - audited, and in the period's evidence pack.
- **Links on a journal:** an `https://` address and a label, up to 20 at a time.
  - The preparer adds and removes them while the journal is a draft, as attachments are.
  - A removed link is kept, marked removed, and its address can't be changed afterwards.
  - The page opens a link in a new tab, so the site can't reach back into the app or learn the journal's address.
  - Adding and removing are audited, and the evidence pack has the links.
- **Five routes:** read and write comments, read and add links, and remove one. Every write is idempotent and audited.
- Migration 0032, ADR-0043, threats T86 and T87, gate 16d1.

## How it was checked

- **The app** (`test_journal_comments.py`, 4 tests):
  - an approver, the preparer and an auditor comment on a journal, before and after it is submitted, and another preparer reads the comments in order;
  - an empty, blank or too-long comment is refused;
  - someone outside the entity is told the journal isn't there;
  - the audit and the evidence pack hold the comments;
  - the list's limit reports how many there are;
  - the preparer adds an https link, then removes it, and removing it again is refused;
  - http, `javascript:`, an address with a space and ftp are each refused, and so is another preparer;
  - links can't be added or removed once the journal is submitted;
  - the twenty-first live link is refused until one is removed.
- **Everywhere else:**
  - every POST replays;
  - the access matrix covers the five routes;
  - the route inventory records both lists as bounded;
  - migration 0032 goes down and up;
  - the app's role can't change or delete a comment, or change a link's address.
- **The UI:**
  - the type check and ESLint pass;
  - 125 unit tests pass, including the link address checks;
  - the build passes, and the shell is 244,585 of its 256,000 gzip bytes.

  The browser test, run with axe, adds a link and a comment as alice, then a comment as dave. It runs on the next fresh-stack gate run.

## Needs your decision

Nothing new. Still open:
- the AI assistance provider;
- close-dev's sample;
- personal data in uploaded files and registered tables;
- the email service, which 16d-2 prepares for.
