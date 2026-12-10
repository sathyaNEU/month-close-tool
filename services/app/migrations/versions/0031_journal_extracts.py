"""Journal file extracts (Stage 16c-2, ADR-0042).

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-10

- **An extract is a record,** not a stored file: the entity and period, the posted journals it holds (each with the
  revision and content hash it held them at), who made it and when, and its manifest: the count, the totals per
  currency and each file's SHA-256, in a numbered layout. Its files are made again from the record on download and
  checked against the manifest. The app keeps no copies and holds no object-store keys.
- **A journal goes into one extract** (``journal_extract_journals_one``): an ERP that takes files is sent each journal
  once. An entity whose journals go through the ERP's connector has no extracts.
- **Insert-only for the app,** as the ERP's answers are.
- ``journals_to_extract`` finds a period's posted journals the ERP hasn't answered for, in number order.
"""

from __future__ import annotations

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

UPGRADE = [
    """
    CREATE TABLE journal_extracts (
      extract_id      uuid PRIMARY KEY,
      entity_id       text NOT NULL,
      period          text NOT NULL,
      layout_version  integer NOT NULL CHECK (layout_version >= 1),
      journal_count   integer NOT NULL CHECK (journal_count >= 1),
      line_count      integer NOT NULL CHECK (line_count >= 2),
      manifest        jsonb NOT NULL CHECK (jsonb_typeof(manifest) = 'object'),
      manifest_sha256 text NOT NULL CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
      created_by      text NOT NULL,
      created_at      timestamptz NOT NULL DEFAULT clock_timestamp(),
      FOREIGN KEY (entity_id, period) REFERENCES accounting_periods (entity_id, period)
    )""",
    "CREATE INDEX journal_extracts_by_entity ON journal_extracts (entity_id, created_at DESC, extract_id)",
    """
    CREATE TABLE journal_extract_journals (
      extract_id   uuid NOT NULL REFERENCES journal_extracts (extract_id),
      journal_id   uuid NOT NULL REFERENCES journals (journal_id),
      revision     integer NOT NULL CHECK (revision >= 1),
      content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
      PRIMARY KEY (extract_id, journal_id)
    )""",
    "CREATE UNIQUE INDEX journal_extract_journals_one ON journal_extract_journals (journal_id)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON journal_extracts, journal_extract_journals FROM close_app",
    "CREATE INDEX journals_to_extract ON journals (entity_id, period, number) WHERE status = 'posted' AND NOT erp_skip",
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM journal_extracts) THEN
        RAISE EXCEPTION 'extracts have been made: the downgrade would lose which journals they hold';
      END IF;
    END $$""",
    "DROP INDEX IF EXISTS journals_to_extract",
    "DROP TABLE IF EXISTS journal_extract_journals",
    "DROP TABLE IF EXISTS journal_extracts",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
