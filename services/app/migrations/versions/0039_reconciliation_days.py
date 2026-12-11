"""Daily reconciliations (Stage 17d-3, ADR-0047).

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-10

- A reconciliation's ``frequency`` may be ``daily``: a bank reconciliation, or one a match set supports, with a day for
  each business day of the entity's calendar in its period. Its ``calendar_code`` and ``calendar_version`` are the
  calendar's its days were made from (only a daily one has them).
- ``reconciliation_days``: one row per business day.
  - Its GL balance at the day's end and when it was read, its supporting balance (a bank day's statement balance,
    entered; a match set's items open at the day's end, read) and that read's counts.
  - Its status: open; certified by the matched rule, with the rule's evidence; or explained by the preparer, with
    the explanation.
  - The app's role inserts the days with their reconciliation and updates only their balances and status: a day, and
    the reconciliation it belongs to, never change, and a day is never deleted.
- ``reconciliation_events`` takes ``explain_day``.
"""

from __future__ import annotations

from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None

MAX_MINOR = 10**18 - 1
ACTIONS = (
    "generate", "refresh", "support", "add_item", "remove_item", "link_item", "prepare", "review", "approve",
    "auto_certify", "send_back", "reopen", "reassign", "add_line", "remove_line", "settle_line", "set_plan",
    "plan_done", "answer",
    "explain_day",  # Stage 17d-3
)  # fmt: skip
OLD_ACTIONS = ACTIONS[:-1]


def _actions(actions: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{a}'" for a in actions)
    return (
        "ALTER TABLE reconciliation_events ADD CONSTRAINT reconciliation_events_action_check "
        f"CHECK (action IN ({listed}))"
    )


def _frequencies(*frequencies: str) -> str:
    listed = ", ".join(f"'{f}'" for f in frequencies)
    return f"ALTER TABLE reconciliations ADD CONSTRAINT reconciliations_frequency_check CHECK (frequency IN ({listed}))"


UPGRADE = [
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_frequency_check",
    _frequencies("monthly", "quarterly", "daily"),
    "ALTER TABLE reconciliations ADD COLUMN calendar_code text CHECK (length(calendar_code) BETWEEN 1 AND 64)",
    "ALTER TABLE reconciliations ADD COLUMN calendar_version bigint",
    "ALTER TABLE reconciliations ADD CONSTRAINT reconciliations_daily_calendar "
    "CHECK ((frequency = 'daily') = (calendar_code IS NOT NULL) AND (calendar_code IS NOT NULL OR calendar_version "
    "IS NULL))",
    "ALTER TABLE reconciliations ADD CONSTRAINT reconciliations_daily_source "
    "CHECK (frequency <> 'daily' OR template = 'bank' OR supporting_source = 'match_set')",
    f"""
    CREATE TABLE reconciliation_days (
      entity_id        text NOT NULL,
      period           text NOT NULL,
      profile_id       text NOT NULL,
      day              date NOT NULL,
      gl_minor         bigint CHECK (gl_minor BETWEEN -{MAX_MINOR} AND {MAX_MINOR}),
      gl_read_at       timestamptz,
      supporting_minor bigint CHECK (supporting_minor BETWEEN -{MAX_MINOR} AND {MAX_MINOR}),
      supporting_note  text CHECK (length(supporting_note) <= 2000),
      matching_read    jsonb CHECK (jsonb_typeof(matching_read) = 'object'),
      status           text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'certified', 'explained')),
      explanation      text CHECK (length(explanation) BETWEEN 1 AND 2000),
      explained_by     text,
      explained_at     timestamptz,
      certified_at     timestamptz,
      evidence         jsonb CHECK (jsonb_typeof(evidence) = 'object'),
      row_version      integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      PRIMARY KEY (entity_id, period, profile_id, day),
      FOREIGN KEY (entity_id, period, profile_id) REFERENCES reconciliations (entity_id, period, profile_id),
      CHECK (substr(period, 1, 4)::integer = extract(year FROM day)
             AND substr(period, 6, 2)::integer = extract(month FROM day)),
      CHECK ((gl_minor IS NULL) = (gl_read_at IS NULL)),
      CHECK ((status = 'explained') = (explained_by IS NOT NULL)
             AND (explained_by IS NULL) = (explained_at IS NULL)
             AND (explained_by IS NULL) = (explanation IS NULL)),
      CHECK ((status = 'certified') = (certified_at IS NOT NULL)),
      CHECK (status = 'open' OR (gl_minor IS NOT NULL AND supporting_minor IS NOT NULL))
    )""",
    "REVOKE UPDATE, DELETE, TRUNCATE ON reconciliation_days FROM close_app",
    "GRANT UPDATE (gl_minor, gl_read_at, supporting_minor, supporting_note, matching_read, status, explanation, "
    "explained_by, explained_at, certified_at, evidence, row_version) ON reconciliation_days TO close_app",
    "ALTER TABLE reconciliation_events DROP CONSTRAINT reconciliation_events_action_check",
    _actions(ACTIONS),
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM reconciliations WHERE frequency = 'daily') THEN
        RAISE EXCEPTION 'reconciliations are daily: the downgrade would lose their days';
      END IF;
    END $$""",
    "ALTER TABLE reconciliation_events DROP CONSTRAINT reconciliation_events_action_check",
    _actions(OLD_ACTIONS),
    "DROP TABLE IF EXISTS reconciliation_days",
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_daily_source",
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_daily_calendar",
    "ALTER TABLE reconciliations DROP COLUMN calendar_version",
    "ALTER TABLE reconciliations DROP COLUMN calendar_code",
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_frequency_check",
    _frequencies("monthly", "quarterly"),
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
