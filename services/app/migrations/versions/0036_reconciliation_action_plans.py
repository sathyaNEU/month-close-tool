"""Action plans on required adjustments (Stage 17c-1, ADR-0046).

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-10

- ``reconciliation_action_plans``: a required adjustment's plan: who owns it, when it is due, and what will be done.
  An item has at most one open plan. A plan is closed once: done (with a note), withdrawn (replaced by another), or
  carried (its item carried to the next period's reconciliation, with a new plan naming it). Insert-only for the app's
  role, except closing a plan: its status and who closed it, when and why (a column-level grant).
- ``reconciliation_events`` takes ``set_plan`` and ``plan_done``.
- ``notifications`` takes ``action_plan``: the owner hears when a plan is set.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None

ACTIONS = (
    "generate", "refresh", "support", "add_item", "remove_item", "link_item", "prepare", "review", "approve",
    "auto_certify", "send_back", "reopen", "reassign", "add_line", "remove_line", "settle_line",
    "set_plan", "plan_done",  # Stage 17c-1
)  # fmt: skip
OLD_ACTIONS = ACTIONS[:-2]
NOTICES = (
    "reminder", "escalation", "recurring_skipped", "task_due", "task_escalation", "approval_needed", "action_plan",
)  # fmt: skip
OLD_NOTICES = NOTICES[:-1]


def _actions(actions: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{a}'" for a in actions)
    return (
        "ALTER TABLE reconciliation_events ADD CONSTRAINT reconciliation_events_action_check "
        f"CHECK (action IN ({listed}))"
    )


def _notices(kinds: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{k}'" for k in kinds)
    return f"ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ({listed}))"


UPGRADE = [
    """
    CREATE TABLE reconciliation_action_plans (
      plan_id      uuid PRIMARY KEY,
      item_id      uuid NOT NULL REFERENCES reconciliation_items (item_id),
      entity_id    text NOT NULL,
      period       text NOT NULL,
      profile_id   text NOT NULL,
      owner        text NOT NULL CHECK (length(owner) BETWEEN 1 AND 320),
      due_on       date NOT NULL,
      action       text NOT NULL CHECK (length(action) BETWEEN 1 AND 2000),
      status       text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'withdrawn', 'carried')),
      carried_from uuid REFERENCES reconciliation_action_plans (plan_id),
      created_by   text NOT NULL,
      created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
      closed_by    text,
      closed_at    timestamptz,
      closed_note  text CHECK (length(closed_note) BETWEEN 1 AND 2000),
      FOREIGN KEY (entity_id, period, profile_id) REFERENCES reconciliations (entity_id, period, profile_id),
      CHECK ((status = 'open') = (closed_at IS NULL)),
      CHECK ((closed_by IS NULL) = (closed_at IS NULL)),
      CHECK (status = 'open' OR closed_note IS NOT NULL)
    )""",
    "CREATE UNIQUE INDEX reconciliation_action_plans_one_open ON reconciliation_action_plans (item_id) "
    "WHERE status = 'open'",
    "CREATE INDEX reconciliation_action_plans_by_entity ON reconciliation_action_plans "
    "(entity_id, status, due_on, plan_id)",
    "CREATE INDEX reconciliation_action_plans_by_reconciliation ON reconciliation_action_plans "
    "(entity_id, period, profile_id, created_at, plan_id)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON reconciliation_action_plans FROM close_app",
    "GRANT UPDATE (status, closed_by, closed_at, closed_note) ON reconciliation_action_plans TO close_app",
    "ALTER TABLE reconciliation_events DROP CONSTRAINT reconciliation_events_action_check",
    _actions(ACTIONS),
    "ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check",
    _notices(NOTICES),
]
DOWNGRADE: list[str | sa.TextClause] = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM reconciliation_action_plans) THEN
        RAISE EXCEPTION 'reconciliations have action plans: the downgrade would lose them';
      END IF;
    END $$""",
    sa.text("DELETE FROM notifications WHERE NOT (kind = ANY (:kinds))").bindparams(kinds=list(OLD_NOTICES)),
    "ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check",
    _notices(OLD_NOTICES),
    "ALTER TABLE reconciliation_events DROP CONSTRAINT reconciliation_events_action_check",
    _actions(OLD_ACTIONS),
    "DROP TABLE IF EXISTS reconciliation_action_plans",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
