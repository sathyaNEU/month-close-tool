"""Tables already in Databricks, registered as data sources' inputs (Stage 15e-2, ADR-0038).

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-10

- **The registry.** ``matching_tables`` holds each table an administrator registered from the workspace: its
  three-part name, its columns as the workspace gave them (name, type, nullable), who registered it and when, and who
  read its columns again last. A data source reading the table is checked against these columns, and a run's
  snapshot carries them.
- **Removed only by an administrator,** when no data source version names the table any more; each step is audited,
  and the app's role can't truncate the table.
"""

from __future__ import annotations

from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None

NAME = r"'^[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}$'"

UPGRADE = [
    f"""
    CREATE TABLE matching_tables (
      table_name    text PRIMARY KEY CHECK (table_name ~ {NAME}),
      columns       jsonb NOT NULL CHECK (jsonb_typeof(columns) = 'array'
                                          AND jsonb_array_length(columns) BETWEEN 1 AND 500),
      registered_by text NOT NULL,
      registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      refreshed_by  text,
      refreshed_at  timestamptz,
      row_version   integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      CHECK ((refreshed_by IS NULL) = (refreshed_at IS NULL))
    )""",
    "REVOKE TRUNCATE ON matching_tables FROM close_app",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM matching_tables) THEN
        RAISE EXCEPTION 'registered tables exist: the downgrade would lose them';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS matching_tables",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
