"""A reconciliation's account group (Stage 17d-1, ADR-0047).

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-10

``group_accounts``: the accounts a profile reconciles with its own as one, copied when the reconciliation is generated
(those generated before have none). Its GL balance is the sum of the account's and the group's.
"""

from __future__ import annotations

from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None

UPGRADE = [
    "ALTER TABLE reconciliations ADD COLUMN group_accounts text[] NOT NULL DEFAULT '{}' "
    "CHECK (cardinality(group_accounts) <= 49 AND NOT account = ANY (group_accounts))",
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM reconciliations WHERE cardinality(group_accounts) > 0) THEN
        RAISE EXCEPTION 'reconciliations reconcile account groups: the downgrade would lose them';
      END IF;
    END $$""",
    "ALTER TABLE reconciliations DROP COLUMN group_accounts",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
