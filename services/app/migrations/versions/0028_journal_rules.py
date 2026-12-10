"""Journal rules as configuration (Stage 16b-1, ADR-0041).

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-10

- **A new kind.** ``config_versions.kind`` takes ``journal_rule``: a rule that makes journals from a match set's
  differences or open items, or from a reconciliation profile's adjustments. It is entity-scoped, as recurring
  journals are, and kept under maker-checker as every configuration is.
"""

from __future__ import annotations

from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None

KINDS = (
    "data_source",
    "match_set",
    "accounting_policy",
    "event_type",
    "auto_journal_definition",
    "account_mapping",
    "chart_of_accounts",
    "dimension_set",
    "entity_set",
    "journal_template",
    "approval_matrix",
    "recurring_journal",
    "close_checklist",
    "flux_rules",
    "reconciliation_profiles",
    "journal_rule",
)
OLD_KINDS = KINDS[:-1]


def _kinds(kinds: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{k}'" for k in kinds)
    return f"ALTER TABLE config_versions ADD CONSTRAINT config_versions_kind_check CHECK (kind IN ({listed}))"


UPGRADE = [
    "ALTER TABLE config_versions DROP CONSTRAINT config_versions_kind_check",
    _kinds(KINDS),
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM config_versions WHERE kind = 'journal_rule') THEN
        RAISE EXCEPTION 'journal rules exist: the downgrade would lose them';
      END IF;
    END $$""",
    "ALTER TABLE config_versions DROP CONSTRAINT config_versions_kind_check",
    _kinds(OLD_KINDS),
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
