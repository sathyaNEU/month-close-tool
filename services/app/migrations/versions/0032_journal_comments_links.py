"""Comments and links on a journal (Stage 16d-1, ADR-0043).

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-10

- **Comments** (``journal_comments``): from anyone who may read the journal, at any status, 1 to 4,000 characters.
  Never changed or removed: insert-only for the app's role.
- **Links** (``journal_links``): an ``https://`` address and a label, added and removed by the preparer while the
  journal is a draft, as attachments are. A removed link is kept, marked removed: the app's role may change only who
  removed it and when, never the address or the label. At most 20 live links on a journal (the app checks, with the
  journal locked).
"""

from __future__ import annotations

from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE journal_comments (
      comment_id uuid PRIMARY KEY,
      journal_id uuid NOT NULL REFERENCES journals (journal_id),
      author     text NOT NULL CHECK (length(author) BETWEEN 1 AND 320),
      body       text NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
      created_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )""",
    "CREATE INDEX journal_comments_by_journal ON journal_comments (journal_id, created_at, comment_id)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON journal_comments FROM close_app",
    r"""
    CREATE TABLE journal_links (
      link_id    uuid PRIMARY KEY,
      journal_id uuid NOT NULL REFERENCES journals (journal_id),
      url        text NOT NULL CHECK (length(url) BETWEEN 9 AND 2000 AND url ~ '^https://[^\s]+$'),
      label      text NOT NULL CHECK (length(label) BETWEEN 1 AND 200),
      added_by   text NOT NULL,
      added_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
      removed_by text,
      removed_at timestamptz,
      CHECK ((removed_by IS NULL) = (removed_at IS NULL))
    )""",
    "CREATE INDEX journal_links_by_journal ON journal_links (journal_id, added_at, link_id)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON journal_links FROM close_app",
    "GRANT UPDATE (removed_by, removed_at) ON journal_links TO close_app",
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM journal_comments) OR EXISTS (SELECT 1 FROM journal_links) THEN
        RAISE EXCEPTION 'journals have comments or links: the downgrade would lose them';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS journal_links",
    "DROP TABLE IF EXISTS journal_comments",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
