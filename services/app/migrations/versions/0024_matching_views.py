"""Saved views of the matching workspace (Stage 15d, ADR-0036).

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-10

``matching_views`` holds the views people save in a match set's workspace in an entity: a name, each side's filters,
sort and columns (``spec``), whose it is, and whether it is shared with everyone who reads the match set's results
there. Only its owner changes or removes it; at most 50 of one person's per match set and entity, which the app keeps.
An index serves the library's count of the commands waiting for a second person.
"""

from __future__ import annotations

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

SLUG = "'^[a-z][a-z0-9_]{2,63}$'"
ENTITY = "'^[A-Z0-9]{2,16}$'"

UPGRADE = [
    f"""
    CREATE TABLE matching_views (
      view_id      uuid PRIMARY KEY,
      match_set_id text NOT NULL CHECK (match_set_id ~ {SLUG}),
      entity_id    text NOT NULL CHECK (entity_id ~ {ENTITY}),
      owner        text NOT NULL,
      name         text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
      shared       boolean NOT NULL DEFAULT false,
      spec         jsonb NOT NULL CHECK (jsonb_typeof(spec) = 'object' AND octet_length(spec::text) <= 16384),
      created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
      updated_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
      row_version  integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      UNIQUE (match_set_id, entity_id, owner, name)
    )""",
    "CREATE INDEX matching_views_shared ON matching_views (match_set_id, entity_id, name) WHERE shared",
    "REVOKE TRUNCATE ON matching_views FROM close_app",
    # The library counts the commands waiting for a second person in each match set and entity (Stage 15d): a few
    # among every command ever made, so an index of their own.
    "CREATE INDEX matching_commands_awaiting ON matching_commands (entity_id, match_set_id) "
    "WHERE status = 'awaiting_approval'",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM matching_views) THEN
        RAISE EXCEPTION 'saved matching views exist: the downgrade would lose them';
      END IF;
    END $$""",
    "DROP INDEX IF EXISTS matching_commands_awaiting",
    "DROP TABLE IF EXISTS matching_views",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
