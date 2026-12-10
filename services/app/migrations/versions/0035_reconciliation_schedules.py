"""Reconciliation templates and their schedules (Stage 17b, ADR-0045).

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-10

- ``template`` on a reconciliation: ``standard`` (as before), ``bank``, ``prepaid`` or ``accrual``, copied from its
  profile when it is generated. A prepaid or accrual reconciliation's supporting balance is its schedule's, and only
  theirs (``supporting_source = 'schedule'``); a bank reconciliation's is the statement's, entered.
- ``reconciliation_schedule_lines``: a prepaid or accrual reconciliation's schedule.
  - A prepaid line: an amount, the first month it amortizes (``starts``) and its term in months.
  - An accrual line: an amount, the month it was accrued (``starts``), the month it is expected to settle, and the
    month it settled (none while it is open), never after the reconciliation's period.
  - Insert-only for the app's role, except marking a line removed or an accrual settled: an amount, a month or a term
    never changes. A line carried from the previous certified reconciliation names the line it was carried from.
- ``reconciliation_events`` takes ``add_line``, ``remove_line`` and ``settle_line``.
"""

from __future__ import annotations

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

PERIOD = "'^[0-9]{4}-(0[1-9]|1[0-2])$'"
MAX_MINOR = 10**18 - 1
MAX_TERM_MONTHS = 360
ACTIONS = (
    "generate", "refresh", "support", "add_item", "remove_item", "link_item", "prepare", "review", "approve",
    "auto_certify", "send_back", "reopen", "reassign",
    "add_line", "remove_line", "settle_line",  # Stage 17b
)  # fmt: skip
OLD_ACTIONS = ACTIONS[:-3]


def _actions(actions: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{a}'" for a in actions)
    return (
        "ALTER TABLE reconciliation_events ADD CONSTRAINT reconciliation_events_action_check "
        f"CHECK (action IN ({listed}))"
    )


UPGRADE = [
    "ALTER TABLE reconciliations ADD COLUMN template text NOT NULL DEFAULT 'standard' "
    "CHECK (template IN ('standard', 'bank', 'prepaid', 'accrual'))",
    "ALTER TABLE reconciliations ADD CONSTRAINT reconciliations_schedule_with_template "
    "CHECK ((template IN ('prepaid', 'accrual')) = (supporting_source = 'schedule'))",
    "ALTER TABLE reconciliations ADD CONSTRAINT reconciliations_bank_entered "
    "CHECK (template <> 'bank' OR supporting_source = 'entered')",
    f"""
    CREATE TABLE reconciliation_schedule_lines (
      line_id      uuid PRIMARY KEY,
      entity_id    text NOT NULL,
      period       text NOT NULL,
      profile_id   text NOT NULL,
      kind         text NOT NULL CHECK (kind IN ('prepaid', 'accrual')),
      description  text NOT NULL CHECK (length(description) BETWEEN 1 AND 2000),
      reference    text NOT NULL DEFAULT '' CHECK (length(reference) <= 200),
      amount_minor bigint NOT NULL CHECK (amount_minor BETWEEN 1 AND {MAX_MINOR}),
      starts       text NOT NULL CHECK (starts ~ {PERIOD}),
      months       integer CHECK (months BETWEEN 1 AND {MAX_TERM_MONTHS}),
      expected_by  text CHECK (expected_by ~ {PERIOD}),
      settled_in   text CHECK (settled_in ~ {PERIOD}),
      settled_by   text,
      settled_at   timestamptz,
      carried_from uuid REFERENCES reconciliation_schedule_lines (line_id),
      created_by   text NOT NULL,
      created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
      removed_by   text,
      removed_at   timestamptz,
      FOREIGN KEY (entity_id, period, profile_id) REFERENCES reconciliations (entity_id, period, profile_id),
      CHECK ((kind = 'prepaid') = (months IS NOT NULL)),
      CHECK ((kind = 'accrual') = (expected_by IS NOT NULL)),
      CHECK (kind = 'accrual' OR settled_in IS NULL),
      CHECK (kind = 'prepaid' OR starts <= period),
      CHECK (expected_by IS NULL OR expected_by >= starts),
      CHECK (settled_in IS NULL OR (settled_in >= starts AND settled_in <= period)),
      CHECK ((settled_in IS NULL) = (settled_by IS NULL) AND (settled_by IS NULL) = (settled_at IS NULL)),
      CHECK ((removed_by IS NULL) = (removed_at IS NULL))
    )""",
    "CREATE INDEX reconciliation_schedule_lines_by_reconciliation "
    "ON reconciliation_schedule_lines (entity_id, period, profile_id, created_at, line_id)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON reconciliation_schedule_lines FROM close_app",
    "GRANT UPDATE (removed_by, removed_at, settled_in, settled_by, settled_at) ON reconciliation_schedule_lines "
    "TO close_app",
    "ALTER TABLE reconciliation_events DROP CONSTRAINT reconciliation_events_action_check",
    _actions(ACTIONS),
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM reconciliation_schedule_lines) THEN
        RAISE EXCEPTION 'reconciliations have schedule lines: the downgrade would lose them';
      END IF;
      IF EXISTS (SELECT 1 FROM reconciliations WHERE template <> 'standard') THEN
        RAISE EXCEPTION 'reconciliations have templates: the downgrade would lose them';
      END IF;
    END $$""",
    "ALTER TABLE reconciliation_events DROP CONSTRAINT reconciliation_events_action_check",
    _actions(OLD_ACTIONS),
    "DROP TABLE IF EXISTS reconciliation_schedule_lines",
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_bank_entered",
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_schedule_with_template",
    "ALTER TABLE reconciliations DROP COLUMN template",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
