"""Reconciliations supported by a match set (Stage 15e-3, ADR-0039).

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-10

- **The support, frozen.** ``reconciliations.matching_support`` copies the profile's ``matching`` block when the
  reconciliation is generated (the match set, the side, whether the amounts are negated), as every other field of the
  profile is copied, so a later version of the profiles never changes a close in progress.
- **The last read.** ``reconciliations.matching_read`` records what the latest refresh read of the match set: the
  version of ``match.items`` it pinned, the items open at the period's end and their total, those in other currencies,
  and when. The reconciliation's list of those items is read again at that version.
- **Picked items handed on.** ``reconciliation_item_matches`` links a reconciling item to the matching items it was
  made from, and ``journal_match_items`` a journal drafted from picked items to them, each with the item's version and
  amount as the person saw them. Insert-only for the app; an item counts as handed on while its reconciling item is
  listed, or its journal isn't cancelled. A journal drafted so has the source ``matching``.
"""

from __future__ import annotations

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    ALTER TABLE reconciliations
      ADD COLUMN matching_support jsonb CHECK (matching_support IS NULL OR jsonb_typeof(matching_support) = 'object'),
      ADD COLUMN matching_read jsonb CHECK (matching_read IS NULL OR jsonb_typeof(matching_read) = 'object'),
      ADD CONSTRAINT reconciliations_matching_support CHECK (
        (supporting_source = 'match_set') = (matching_support IS NOT NULL)
      )""",
    """
    CREATE TABLE reconciliation_item_matches (
      recon_item_id  uuid NOT NULL REFERENCES reconciliation_items (item_id),
      match_set_id   text NOT NULL CHECK (match_set_id ~ '^[a-z][a-z0-9_]{2,63}$'),
      match_item_id  text NOT NULL CHECK (length(match_item_id) BETWEEN 1 AND 200),
      item_version   integer NOT NULL CHECK (item_version >= 1),
      entity_id      text NOT NULL,
      currency       text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
      amount_minor   bigint NOT NULL,
      created_by     text NOT NULL,
      created_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY (recon_item_id, match_set_id, match_item_id)
    )""",
    "CREATE INDEX reconciliation_item_matches_by_item ON reconciliation_item_matches (match_set_id, match_item_id)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON reconciliation_item_matches FROM close_app",
    """
    CREATE TABLE journal_match_items (
      journal_id     uuid NOT NULL REFERENCES journals (journal_id),
      match_set_id   text NOT NULL CHECK (match_set_id ~ '^[a-z][a-z0-9_]{2,63}$'),
      match_item_id  text NOT NULL CHECK (length(match_item_id) BETWEEN 1 AND 200),
      item_version   integer NOT NULL CHECK (item_version >= 1),
      entity_id      text NOT NULL,
      currency       text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
      amount_minor   bigint NOT NULL,
      created_by     text NOT NULL,
      created_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY (journal_id, match_set_id, match_item_id)
    )""",
    "CREATE INDEX journal_match_items_by_item ON journal_match_items (match_set_id, match_item_id)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON journal_match_items FROM close_app",
    "ALTER TABLE journals DROP CONSTRAINT journals_source_check",
    "ALTER TABLE journals ADD CONSTRAINT journals_source_check "
    "CHECK (source IN ('manual', 'import', 'recurring', 'reversal', 'matching'))",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM reconciliations WHERE matching_support IS NOT NULL) THEN
        RAISE EXCEPTION 'reconciliations supported by a match set exist: the downgrade would lose their support';
      END IF;
      IF EXISTS (SELECT 1 FROM reconciliation_item_matches) OR EXISTS (SELECT 1 FROM journal_match_items)
         OR EXISTS (SELECT 1 FROM journals WHERE source = 'matching') THEN
        RAISE EXCEPTION 'items were handed on from matching: the downgrade would lose their links';
      END IF;
    END $$""",
    "ALTER TABLE journals DROP CONSTRAINT journals_source_check",
    "ALTER TABLE journals ADD CONSTRAINT journals_source_check "
    "CHECK (source IN ('manual', 'import', 'recurring', 'reversal'))",
    "DROP TABLE IF EXISTS journal_match_items",
    "DROP TABLE IF EXISTS reconciliation_item_matches",
    """
    ALTER TABLE reconciliations
      DROP CONSTRAINT IF EXISTS reconciliations_matching_support,
      DROP COLUMN IF EXISTS matching_read,
      DROP COLUMN IF EXISTS matching_support""",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
