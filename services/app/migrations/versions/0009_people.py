"""The people the app has seen (Stage 9a): names for the user ids the UI shows.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-09

The Apps proxy sends every caller's stable id with an email and a display name. The app keeps the latest of each per
id, so the UI can say who prepared or approved a journal by name instead of by id. Nothing here grants anything:
roles stay in ``role_assignments``. Rows are kept when someone leaves, because the history still names them.
"""

from __future__ import annotations

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE people (
      user_id      text PRIMARY KEY CHECK (length(user_id) BETWEEN 1 AND 255),
      email        text NOT NULL CHECK (length(email) BETWEEN 1 AND 255),
      display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 255),
      updated_at   timestamptz NOT NULL DEFAULT clock_timestamp()
    )""",
    "REVOKE DELETE, TRUNCATE ON people FROM close_app",
]

DOWNGRADE = ["DROP TABLE IF EXISTS people"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
