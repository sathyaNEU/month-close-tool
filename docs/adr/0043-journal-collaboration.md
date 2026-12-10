# ADR-0043: comments, links and the next approvers on a journal

Status: proposed with Stage 16d-1. Date: 2026-12-10. Implements 16d-1 of [stage-16-plan.md](../stages/stage-16-plan.md) ("16d decisions", as detailed on 2026-12-10); 16d-2 adds to it.

## Context

A journal's review happened outside the app. Questions and answers went by email or chat, the documents behind an entry sat in shared drives, and an approver learned of a journal waiting for them only from the reminders, a day later. BlackLine keeps comments and links on the journal itself, and tells approvers at once.

## Decision

### Comments and links (16d-1)

- **Comments.** Anyone who may read a journal (`journal.read`) may comment on it, at any status: plain text of 1 to 4,000 characters, kept as written.
  - A comment is never changed or removed. `journal_comments` is insert-only for the app's role.
  - A journal's comments are read oldest first: the first 500, with how many there are.
  - Each comment is audited (`journal.comment`, with its length; the record keeps the text).
  - Writing needs only `journal.read`, as reading does: the people a review involves, approvers and auditors among them, are those who may read the journal.
- **Links.** A link is an `https://` address of up to 2,000 characters and a label of 1 to 200.
  - The preparer adds and removes links while the journal is a draft, as attachments are, at most 20 live at once.
  - A removed link is kept, marked removed. The app's role may change only who removed a link and when, never its address or label.
  - The page opens a link in a new tab, with `rel="noopener noreferrer"`, so the site it opens can neither reach back into the app's page nor learn the journal's address.
  - Adding and removing are audited (`journal.link`, `journal.unlink`).
- **Routes:**
  - `GET` and `POST /journals/{id}/comments`;
  - `GET` and `POST /journals/{id}/links`, and `POST /journals/{id}/links/{link_id}:remove`.

  Every POST is idempotent. A journal outside the caller's entities isn't there (404). Another preparer adding a link is a separation-of-duties refusal (409), as for attachments.
- The period's evidence pack carries both (`journal_comments.csv`, `journal_links.csv`), and the journal's page shows them in two panels.
- Migration 0032.

## Consequences

- A journal's review is in one place, and in its evidence: what was asked, what was answered, and what documents it points to.
- A comment can't be taken back. The help text under the comment box says so.
- Links are addresses, not copies: what a link points to can change, or go, after the journal is approved. Documents that must be kept with a journal are attached.
