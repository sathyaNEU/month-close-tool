"""Matching comments and exceptions (Stage 15b-3, ADR-0035).

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-10

- **Comments.** ``matching_comments`` holds what people write about a match set's item or group in an entity: who,
  when, and the text. A comment is never edited or deleted (the app's role may only add them).
- **Exceptions.** ``matching_exceptions`` holds each item a match set left open past its threshold (days after the
  item's transaction date), as the runs found it: one per item, with what a person needs to see, the run that found
  it and the latest that still did, its owner, its status (``open``, ``investigating``, ``resolved``) and its
  resolution. A run that matches or voids the item resolves it; a person may resolve it, or open it again.
"""

from __future__ import annotations

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

SLUG = "'^[a-z][a-z0-9_]{2,63}$'"
ENTITY = "'^[A-Z0-9]{2,16}$'"
RESULT_ID = "'^[A-Za-z0-9_.:-]{1,128}$'"

UPGRADE = [
    f"""
    CREATE TABLE matching_comments (
      comment_id   uuid PRIMARY KEY,
      match_set_id text NOT NULL CHECK (match_set_id ~ {SLUG}),
      entity_id    text NOT NULL CHECK (entity_id ~ {ENTITY}),
      item_id      text CHECK (item_id ~ {RESULT_ID}),
      group_id     text CHECK (group_id ~ {RESULT_ID}),
      body         text NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
      author       text NOT NULL,
      created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
      CHECK ((item_id IS NULL) <> (group_id IS NULL))
    )""",
    "CREATE INDEX matching_comments_on_items ON matching_comments (match_set_id, entity_id, item_id, created_at) "
    "WHERE item_id IS NOT NULL",
    "CREATE INDEX matching_comments_on_groups ON matching_comments (match_set_id, entity_id, group_id, created_at) "
    "WHERE group_id IS NOT NULL",
    "CREATE INDEX matching_comments_by_entity ON matching_comments (entity_id, created_at)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON matching_comments FROM close_app",
    f"""
    CREATE TABLE matching_exceptions (
      exception_id     uuid PRIMARY KEY,
      match_set_id     text NOT NULL CHECK (match_set_id ~ {SLUG}),
      entity_id        text NOT NULL CHECK (entity_id ~ {ENTITY}),
      item_id          text NOT NULL CHECK (item_id ~ {RESULT_ID}),
      item_version     integer NOT NULL CHECK (item_version >= 1),
      role             text NOT NULL,
      currency         text NOT NULL CHECK (currency ~ '^[A-Z]{{3}}$'),
      amount_minor     bigint NOT NULL,
      transaction_date date NOT NULL,
      reference        text CHECK (length(reference) <= 200),
      found_run_id     uuid NOT NULL REFERENCES matching_runs (run_id),
      found_at         timestamptz NOT NULL DEFAULT clock_timestamp(),
      last_run_id      uuid NOT NULL REFERENCES matching_runs (run_id),
      status           text NOT NULL CHECK (status IN ('open', 'investigating', 'resolved')),
      owner            text,
      assigned_by      text,
      assigned_at      timestamptz,
      resolution       text CHECK (length(resolution) BETWEEN 1 AND 2000),
      resolved_by      text,
      resolved_at      timestamptz,
      row_version      integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      UNIQUE (match_set_id, entity_id, item_id),
      CHECK ((status = 'resolved') = (resolved_at IS NOT NULL)),
      CHECK (status <> 'resolved' OR (resolution IS NOT NULL AND resolved_by IS NOT NULL)),
      CHECK ((owner IS NULL) = (assigned_at IS NULL))
    )""",
    "CREATE INDEX matching_exceptions_waiting ON matching_exceptions (entity_id, match_set_id, transaction_date, "
    "exception_id) WHERE status <> 'resolved'",
    "CREATE INDEX matching_exceptions_by_owner ON matching_exceptions (owner, transaction_date, exception_id) "
    "WHERE status <> 'resolved'",
    "CREATE INDEX matching_exceptions_by_entity ON matching_exceptions (entity_id, transaction_date, exception_id)",
    "REVOKE DELETE, TRUNCATE ON matching_exceptions FROM close_app",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM matching_comments) OR EXISTS (SELECT 1 FROM matching_exceptions) THEN
        RAISE EXCEPTION 'matching comments or exceptions exist: the downgrade would lose them';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS matching_exceptions",
    "DROP TABLE IF EXISTS matching_comments",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
