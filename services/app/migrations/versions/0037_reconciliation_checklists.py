"""A reconciliation's checklist and the statements its sign-offs affirm (Stage 17c-2, ADR-0046).

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-10

- ``checklist``: its profile's questions, copied when it is generated (those generated before have none).
- ``checklist_answers``: its preparer's answers by question id, each with who answered and when. The preparation's
  history keeps them as they were when it was prepared.
- ``statements``: what each sign-off affirms, copied from the profile set when it is generated (none before).
- ``reconciliation_events`` takes ``answer``.
"""

from __future__ import annotations

from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None

ACTIONS = (
    "generate", "refresh", "support", "add_item", "remove_item", "link_item", "prepare", "review", "approve",
    "auto_certify", "send_back", "reopen", "reassign", "add_line", "remove_line", "settle_line", "set_plan",
    "plan_done",
    "answer",  # Stage 17c-2
)  # fmt: skip
OLD_ACTIONS = ACTIONS[:-1]


def _actions(actions: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{a}'" for a in actions)
    return (
        "ALTER TABLE reconciliation_events ADD CONSTRAINT reconciliation_events_action_check "
        f"CHECK (action IN ({listed}))"
    )


UPGRADE = [
    "ALTER TABLE reconciliations ADD COLUMN checklist jsonb NOT NULL DEFAULT '[]' "
    "CHECK (jsonb_typeof(checklist) = 'array' AND jsonb_array_length(checklist) <= 20)",
    "ALTER TABLE reconciliations ADD COLUMN checklist_answers jsonb NOT NULL DEFAULT '{}' "
    "CHECK (jsonb_typeof(checklist_answers) = 'object')",
    "ALTER TABLE reconciliations ADD COLUMN statements jsonb NOT NULL DEFAULT '{}' "
    "CHECK (jsonb_typeof(statements) = 'object')",
    "ALTER TABLE reconciliation_events DROP CONSTRAINT reconciliation_events_action_check",
    _actions(ACTIONS),
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM reconciliations WHERE checklist <> '[]' OR statements <> '{}') THEN
        RAISE EXCEPTION 'reconciliations have checklists or statements: the downgrade would lose them';
      END IF;
    END $$""",
    "ALTER TABLE reconciliation_events DROP CONSTRAINT reconciliation_events_action_check",
    _actions(OLD_ACTIONS),
    "ALTER TABLE reconciliations DROP COLUMN statements",
    "ALTER TABLE reconciliations DROP COLUMN checklist_answers",
    "ALTER TABLE reconciliations DROP COLUMN checklist",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
