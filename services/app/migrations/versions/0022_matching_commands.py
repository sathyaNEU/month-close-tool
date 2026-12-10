"""Matching commands (Stage 15b-2, ADR-0034): people's commands on a match set's results, applied by its next run.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-10

- **Commands.** ``matching_commands`` holds each command a person made on a match set's results in one entity: what it
  asks (``kind``, the group, and the items as the person saw them, each with its version), why (a reason code and a
  comment), what a match by hand would leave (its currency and difference), whether a second person approves it
  first, and its outcome. A command waits for approval when it needs one, then for a run; the run that takes it
  applies or refuses it, and the app records which when it settles the run. A run that fails or is refused gives its
  commands back to the queue.
- **One open command per item:** the app refuses a command naming an item that an open command names, under an
  advisory lock per match set and entity, so two can't both pass.
- **Separation of duties** holds in the table too: the person who decides a command is never the one who asked.
"""

from __future__ import annotations

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

SLUG = "'^[a-z][a-z0-9_]{2,63}$'"
RESULT_ID = "'^[A-Za-z0-9_.:-]{1,128}$'"
OPEN = "('awaiting_approval', 'queued', 'in_run')"

UPGRADE = [
    f"""
    CREATE TABLE matching_commands (
      command_id       uuid PRIMARY KEY,
      match_set_id     text NOT NULL CHECK (match_set_id ~ {SLUG}),
      entity_id        text NOT NULL CHECK (entity_id ~ '^[A-Z0-9]{{2,16}}$'),
      kind             text NOT NULL
                       CHECK (kind IN ('confirm', 'reject', 'manual_match', 'unmatch', 'hold', 'release')),
      group_id         text CHECK (group_id ~ {RESULT_ID}),
      items            jsonb NOT NULL CHECK (jsonb_typeof(items) = 'array'),
      item_ids         text[] NOT NULL CHECK (cardinality(item_ids) BETWEEN 1 AND 200),
      reason_code      text CHECK (reason_code ~ {SLUG}),
      comment          text NOT NULL DEFAULT '' CHECK (length(comment) <= 2000),
      currency         text CHECK (currency ~ '^[A-Z]{{3}}$'),
      difference_minor bigint,
      needs_approval   boolean NOT NULL,
      status           text NOT NULL CHECK (status IN ('awaiting_approval', 'queued', 'in_run', 'applied', 'refused',
                                                       'declined', 'cancelled')),
      requested_by     text NOT NULL,
      requested_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
      decided_by       text,
      decided_at       timestamptz,
      decision_comment text CHECK (length(decision_comment) <= 2000),
      run_id           uuid REFERENCES matching_runs (run_id),
      outcome_reason   text CHECK (length(outcome_reason) <= 2000),
      outcome_group_id text CHECK (outcome_group_id ~ {RESULT_ID}),
      settled_at       timestamptz,
      row_version      integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      CHECK ((kind IN ('confirm', 'reject', 'unmatch')) = (group_id IS NOT NULL)),
      CHECK (kind <> 'manual_match' OR cardinality(item_ids) >= 2),
      CHECK (jsonb_array_length(items) = cardinality(item_ids)),
      CHECK (decided_by IS NULL OR decided_by <> requested_by),
      CHECK ((decided_by IS NULL) = (decided_at IS NULL)),
      CHECK (status <> 'awaiting_approval' OR (needs_approval AND decided_by IS NULL)),
      CHECK (NOT needs_approval OR status IN ('awaiting_approval', 'cancelled') OR decided_by IS NOT NULL),
      CHECK (status NOT IN ('in_run', 'applied', 'refused') OR run_id IS NOT NULL),
      CHECK ((status IN ('applied', 'refused')) = (settled_at IS NOT NULL)),
      CHECK (status <> 'refused' OR outcome_reason IS NOT NULL)
    )""",
    "CREATE INDEX matching_commands_open ON matching_commands (match_set_id, entity_id, requested_at, command_id) "
    f"WHERE status IN {OPEN}",
    "CREATE INDEX matching_commands_by_entity ON matching_commands (entity_id, requested_at DESC, command_id)",
    "CREATE INDEX matching_commands_by_run ON matching_commands (run_id) WHERE run_id IS NOT NULL",
    "REVOKE DELETE, TRUNCATE ON matching_commands FROM close_app",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM matching_commands) THEN
        RAISE EXCEPTION 'matching commands exist: the downgrade would lose them';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS matching_commands",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
