"""Comments and links on a journal (Stage 16d-1, ADR-0043).

- **Comments.** Anyone who may read a journal may comment on it, at any status: plain text of 1 to 4,000 characters,
  kept as written. A comment is never changed or removed (the app's role can't). A journal's comments are read oldest
  first, the first ``MAX_SHOWN``, and each is audited.
- **Links.** The preparer adds and removes ``https://`` links while the journal is a draft, as attachments are, with a
  label each: at most ``MAX_LINKS`` live at once, counted with the journal locked. A removed link is kept, marked
  removed. Adding and removing are audited.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import Connection, RowMapping, text

from close_app.errors import Problem
from close_app.identity import Principal
from close_app.journals import store, workflow

MAX_SHOWN: Final = 500  # comments a journal's page reads
MAX_LINKS: Final = 20  # live links on a journal
_COMMENT: Final = text(
    "INSERT INTO journal_comments (comment_id, journal_id, author, body) VALUES (:id, :j, :by, :body) RETURNING *"
)
_COMMENTS: Final = text("SELECT * FROM journal_comments WHERE journal_id = :j ORDER BY created_at, comment_id LIMIT :n")
_COUNT: Final = text("SELECT count(*) FROM journal_comments WHERE journal_id = :j")
_LINK: Final = text(
    "INSERT INTO journal_links (link_id, journal_id, url, label, added_by) VALUES (:id, :j, :url, :label, :by) "
    "RETURNING *"
)
MAX_LINKS_SHOWN: Final = 200  # links a journal's page reads, removed ones too
_LINKS: Final = text("SELECT * FROM journal_links WHERE journal_id = :j ORDER BY added_at, link_id LIMIT :n")
_LIVE: Final = text("SELECT count(*) FROM journal_links WHERE journal_id = :j AND removed_at IS NULL")
_ONE_LINK: Final = text("SELECT * FROM journal_links WHERE link_id = :id AND journal_id = :j")
_REMOVE: Final = text(
    "UPDATE journal_links SET removed_by = :by, removed_at = clock_timestamp() WHERE link_id = :id RETURNING *"
)


def _plain(row: RowMapping) -> dict[str, Any]:
    out = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in row.items()}
    for key in ("comment_id", "link_id", "journal_id"):
        if key in out and out[key] is not None:
            out[key] = str(out[key])
    return out


def comments(conn: Connection, journal: RowMapping) -> dict[str, Any]:
    """The journal's comments, oldest first: the first ``MAX_SHOWN``, and how many there are."""
    rows = conn.execute(_COMMENTS, {"j": journal["journal_id"], "n": MAX_SHOWN}).mappings().all()
    total = len(rows) if len(rows) < MAX_SHOWN else int(conn.execute(_COUNT, {"j": journal["journal_id"]}).scalar_one())
    return {"items": [_plain(r) for r in rows], "total": total}


def comment(tx: Connection, journal: RowMapping, body: str, *, p: Principal, request_id: str | None) -> dict[str, Any]:
    """A comment on the journal by the caller, who may read it; audited with its length, not its text (the record
    keeps that)."""
    row = tx.execute(_COMMENT, {"id": uuid.uuid4(), "j": journal["journal_id"], "by": p.user_id, "body": body})
    written = row.mappings().one()
    store.audit_event(tx, p.user_id, "comment", journal, request_id, comment_id=str(written["comment_id"]),
                      length=len(body))  # fmt: skip
    return _plain(written)


def links(conn: Connection, journal: RowMapping) -> list[dict[str, Any]]:
    return [_plain(r) for r in conn.execute(_LINKS, {"j": journal["journal_id"], "n": MAX_LINKS_SHOWN}).mappings()]


def add_link(
    tx: Connection, journal: RowMapping, url: str, label: str, *, p: Principal, request_id: str | None
) -> dict[str, Any]:
    """A link on a draft, by its preparer; ``journal`` is locked, so two can't both take the last place."""
    workflow.need_status(journal, "draft", verb="add a link to")
    workflow.preparer_only(p, journal, "add links to it")
    live = int(tx.execute(_LIVE, {"j": journal["journal_id"]}).scalar_one())
    if live >= MAX_LINKS:
        raise Problem(409, "The journal has as many links as it may", f"at most {MAX_LINKS}: remove one first",
                      kind="conflict")  # fmt: skip
    row = tx.execute(_LINK, {"id": uuid.uuid4(), "j": journal["journal_id"], "url": url, "label": label,
                             "by": p.user_id}).mappings().one()  # fmt: skip
    store.audit_event(tx, p.user_id, "link", journal, request_id, link_id=str(row["link_id"]), url=url)
    return _plain(row)


def remove_link(
    tx: Connection, journal: RowMapping, link_id: UUID, *, p: Principal, request_id: str | None
) -> dict[str, Any]:
    workflow.need_status(journal, "draft", verb="remove a link from")
    workflow.preparer_only(p, journal, "remove links from it")
    row = tx.execute(_ONE_LINK, {"id": link_id, "j": journal["journal_id"]}).mappings().first()
    if row is None:
        raise Problem(404, "Not found", f"link {link_id}", kind="not-found")
    if row["removed_at"] is not None:
        raise Problem(409, "The link is already removed", kind="conflict")
    removed = tx.execute(_REMOVE, {"id": link_id, "by": p.user_id}).mappings().one()
    store.audit_event(tx, p.user_id, "unlink", journal, request_id, link_id=str(link_id))
    return _plain(removed)
