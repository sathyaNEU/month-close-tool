"""The next approvers told (Stage 16d-2, ADR-0043).

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-10

A journal or a batch that reaches a level of approval, when it is submitted or when the level before approves it,
tells each person who may approve that level at once: a notification of a new kind, ``approval_needed``.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

NOTICES = ("reminder", "escalation", "recurring_skipped", "task_due", "task_escalation", "approval_needed")
OLD_NOTICES = NOTICES[:-1]


def _notices(kinds: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{k}'" for k in kinds)
    return f"ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ({listed}))"


UPGRADE = [
    "ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check",
    _notices(NOTICES),
]
DOWNGRADE: list[str | sa.TextClause] = [
    sa.text("DELETE FROM notifications WHERE NOT (kind = ANY (:kinds))").bindparams(kinds=list(OLD_NOTICES)),
    "ALTER TABLE notifications DROP CONSTRAINT notifications_kind_check",
    _notices(OLD_NOTICES),
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
