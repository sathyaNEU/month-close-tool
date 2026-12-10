"""Files uploaded to data sources (Stage 15e-1, ADR-0037).

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-10

- **Uploads.** ``matching_uploads`` holds each file people upload to an upload data source in an entity: its name,
  size and digest, the data source's version it was read with, how many rows were accepted and rejected, who
  uploaded it and when, and its ingest: ``received`` (waiting for another upload of the source and entity to land),
  ``ingesting`` (the upload_ref job's run, which lands its rows), then ``ingested``, ``refused`` or ``failed``.
- **Its rows.** ``matching_upload_rows`` holds the accepted rows, each with its line in the file and its values by
  column name; ``matching_upload_rejects`` each rejected row's line and why. Neither changes once written.
- **The jobs' view.** ``job_upload_rows`` shows the jobs' read-only role (``close_ledger_reader``) an upload's rows
  only while its ingest runs, as ``job_config_snapshots`` shows a run's snapshot.
"""

from __future__ import annotations

from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

SLUG = "'^[a-z][a-z0-9_]{2,63}$'"
ENTITY = "'^[A-Z0-9]{2,16}$'"

UPGRADE = [
    f"""
    CREATE TABLE matching_uploads (
      upload_id      uuid PRIMARY KEY,
      source_id      text NOT NULL CHECK (source_id ~ {SLUG}),
      source_version integer NOT NULL CHECK (source_version >= 1),
      entity_id      text NOT NULL CHECK (entity_id ~ {ENTITY}),
      file_name      text NOT NULL CHECK (length(file_name) BETWEEN 1 AND 255),
      file_sha256    text NOT NULL CHECK (file_sha256 ~ '^[0-9a-f]{{64}}$'),
      file_bytes     integer NOT NULL CHECK (file_bytes >= 0),
      rows_accepted  integer NOT NULL CHECK (rows_accepted >= 1),
      rows_rejected  integer NOT NULL CHECK (rows_rejected >= 0),
      status         text NOT NULL CHECK (status IN ('received', 'ingesting', 'ingested', 'refused', 'failed')),
      run_id         uuid,
      reason         text CHECK (length(reason) <= 2000),
      uploaded_by    text NOT NULL,
      uploaded_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
      settled_at     timestamptz,
      row_version    integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      CHECK ((status = 'received') = (run_id IS NULL)),
      CHECK ((status IN ('received', 'ingesting')) = (settled_at IS NULL))
    )""",
    "CREATE INDEX matching_uploads_by_source ON matching_uploads (source_id, entity_id, uploaded_at DESC, upload_id)",
    "CREATE INDEX matching_uploads_by_entity ON matching_uploads (entity_id, uploaded_at DESC, upload_id)",
    "CREATE INDEX matching_uploads_waiting ON matching_uploads (uploaded_at) WHERE status IN ('received', 'ingesting')",
    "CREATE UNIQUE INDEX matching_uploads_one_ingesting ON matching_uploads (source_id, entity_id) "
    "WHERE status = 'ingesting'",
    "REVOKE DELETE, TRUNCATE ON matching_uploads FROM close_app",
    """
    CREATE TABLE matching_upload_rows (
      upload_id  uuid NOT NULL REFERENCES matching_uploads (upload_id),
      row_number integer NOT NULL CHECK (row_number >= 2),
      row_values jsonb NOT NULL CHECK (jsonb_typeof(row_values) = 'object'),
      PRIMARY KEY (upload_id, row_number)
    )""",
    "REVOKE UPDATE, DELETE, TRUNCATE ON matching_upload_rows FROM close_app",
    """
    CREATE TABLE matching_upload_rejects (
      upload_id  uuid NOT NULL REFERENCES matching_uploads (upload_id),
      row_number integer NOT NULL CHECK (row_number >= 2),
      reason     text NOT NULL CHECK (length(reason) BETWEEN 1 AND 500),
      PRIMARY KEY (upload_id, row_number)
    )""",
    "REVOKE UPDATE, DELETE, TRUNCATE ON matching_upload_rejects FROM close_app",
    """
    CREATE VIEW job_upload_rows WITH (security_barrier) AS
    SELECT u.source_id, u.entity_id, u.upload_id, u.uploaded_at, r.row_number, r.row_values
      FROM matching_uploads u JOIN matching_upload_rows r ON r.upload_id = u.upload_id
     WHERE u.status = 'ingesting'""",
    """
    DO $$
    BEGIN
      IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'close_ledger_reader') THEN
        EXECUTE 'GRANT SELECT ON job_upload_rows TO close_ledger_reader';
      END IF;
    END
    $$""",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM matching_uploads) THEN
        RAISE EXCEPTION 'uploads exist: the downgrade would lose them';
      END IF;
    END $$""",
    "DROP VIEW IF EXISTS job_upload_rows",
    "DROP TABLE IF EXISTS matching_upload_rejects",
    "DROP TABLE IF EXISTS matching_upload_rows",
    "DROP TABLE IF EXISTS matching_uploads",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
