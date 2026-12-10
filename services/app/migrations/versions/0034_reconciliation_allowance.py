"""A reconciliation's percentage tolerance and the matched rule (Stage 17a, ADR-0045).

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-10

- ``tolerance_bps``: the profile's percentage of the GL balance, in basis points, copied when the reconciliation is
  generated. Those generated before keep 0, so their allowance is their amount, as it was.
- ``stale_after_days``: how old an item still open may be when the matching certifies, copied with the matched rule.
- ``auto_rule`` takes ``matched``.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None

RULES = ("zero_balance", "no_activity", "within_tolerance_of_last", "matched")
OLD_RULES = RULES[:-1]


def _rules(rules: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{r}'" for r in rules)
    return f"ALTER TABLE reconciliations ADD CONSTRAINT reconciliations_auto_rule_check CHECK (auto_rule IN ({listed}))"


UPGRADE = [
    "ALTER TABLE reconciliations ADD COLUMN tolerance_bps integer NOT NULL DEFAULT 0 "
    "CHECK (tolerance_bps BETWEEN 0 AND 10000)",
    "ALTER TABLE reconciliations ADD COLUMN stale_after_days integer CHECK (stale_after_days BETWEEN 1 AND 3650)",
    "ALTER TABLE reconciliations ADD CONSTRAINT reconciliations_stale_with_matched "
    "CHECK (stale_after_days IS NULL OR auto_rule = 'matched')",
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_auto_rule_check",
    _rules(RULES),
]
DOWNGRADE: list[str | sa.TextClause] = [
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_stale_with_matched",
    "UPDATE reconciliations SET auto_rule = NULL WHERE auto_rule = 'matched'",  # a person certifies them
    "ALTER TABLE reconciliations DROP CONSTRAINT reconciliations_auto_rule_check",
    _rules(OLD_RULES),
    "ALTER TABLE reconciliations DROP COLUMN stale_after_days",
    "ALTER TABLE reconciliations DROP COLUMN tolerance_bps",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
