"""Journals by the import that created them (Stage 9b).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-09

The journal list takes an import as a filter, so an import's page can show the journals it created. Only imported
journals carry an import id, so the index is partial and stays small. Batches have had theirs since 0004.
"""

from __future__ import annotations

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

UPGRADE = ["CREATE INDEX journals_by_import ON journals (import_id) WHERE import_id IS NOT NULL"]

DOWNGRADE = ["DROP INDEX IF EXISTS journals_by_import"]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
