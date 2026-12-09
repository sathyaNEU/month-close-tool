"""Leavers (Stage 13c): when each person last signed in, and who the workspace says is gone.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-09

- ``people.last_seen_on``: the day of the person's latest request, written at most once a day per person and
  instance. Null for people not seen since this migration: their ``updated_at`` stands in for it.
- ``people.gone_since`` and ``gone_reason``: the workspace says the person is inactive, or doesn't know them, as the
  daily scan last read it with the app's own identity. A request from the person clears them: the proxy let them in.
- ``workspace_directory``: whether the app could read the workspace's users at its last try, when, and how many it
  read. One row.
"""

from __future__ import annotations

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE people ADD COLUMN last_seen_on date",
    "ALTER TABLE people ADD COLUMN gone_since timestamptz",
    "ALTER TABLE people ADD COLUMN gone_reason text CHECK (gone_reason IN ('inactive', 'unknown'))",
    "ALTER TABLE people ADD CONSTRAINT people_gone_together CHECK ((gone_since IS NULL) = (gone_reason IS NULL))",
    "CREATE INDEX people_gone ON people (gone_since) WHERE gone_since IS NOT NULL",
    """
    CREATE TABLE workspace_directory (
      id         smallint PRIMARY KEY CHECK (id = 1),
      readable   boolean NOT NULL,
      users      integer CHECK (users >= 0),
      detail     text CHECK (length(detail) <= 500),
      checked_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )""",
    "REVOKE DELETE, TRUNCATE ON workspace_directory FROM close_app",
]

DOWNGRADE = [
    "DROP TABLE IF EXISTS workspace_directory",
    "DROP INDEX IF EXISTS people_gone",
    "ALTER TABLE people DROP CONSTRAINT IF EXISTS people_gone_together",
    "ALTER TABLE people DROP COLUMN IF EXISTS gone_reason",
    "ALTER TABLE people DROP COLUMN IF EXISTS gone_since",
    "ALTER TABLE people DROP COLUMN IF EXISTS last_seen_on",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
