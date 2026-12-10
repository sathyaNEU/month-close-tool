"""Matching runs (Stage 15a, ADR-0031): the matching stand-in's runs and their outcomes.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-10

- **Runs.** ``matching_runs`` holds each run of the matching stand-in for one match set and one entity: the match
  set's version and the snapshot it ran, and once settled its outcome and totals. One run at a time per match set
  and entity (a partial unique index), as the lease ``match:<match set>:<entity>`` also holds.
- **Snapshots.** ``config_snapshots`` takes the matching runs' snapshots too (``purpose = 'matching'``): the match
  set's and its data sources' active versions, and the entity. ``job_config_snapshots`` shows the jobs' read-only role
  the snapshots of matching runs in progress, as it does journaling runs'.
"""

from __future__ import annotations

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

HASH = "'^[0-9a-f]{64}$'"
# The snapshots of runs in progress, the only ones the jobs' read-only role may read: journaling runs' (0007), and
# from here matching runs'.
_JOURNALING = """
    CREATE OR REPLACE VIEW job_config_snapshots WITH (security_barrier) AS
    SELECT s.snapshot_hash, s.content
      FROM config_snapshots s
     WHERE EXISTS (SELECT 1 FROM journaling_runs r WHERE r.snapshot_hash = s.snapshot_hash AND r.status = 'running')"""
_BOTH = """
    CREATE OR REPLACE VIEW job_config_snapshots WITH (security_barrier) AS
    SELECT s.snapshot_hash, s.content
      FROM config_snapshots s
     WHERE EXISTS (SELECT 1 FROM journaling_runs r WHERE r.snapshot_hash = s.snapshot_hash AND r.status = 'running')
        OR EXISTS (SELECT 1 FROM matching_runs m WHERE m.snapshot_hash = s.snapshot_hash AND m.status = 'running')"""

UPGRADE = [
    "ALTER TABLE config_snapshots DROP CONSTRAINT config_snapshots_purpose_check",
    "ALTER TABLE config_snapshots ADD CONSTRAINT config_snapshots_purpose_check "
    "CHECK (purpose IN ('journaling', 'matching'))",
    f"""
    CREATE TABLE matching_runs (
      run_id             uuid PRIMARY KEY,
      match_set_id       text NOT NULL CHECK (match_set_id ~ '^[a-z][a-z0-9_]{{2,63}}$'),
      match_set_version  integer NOT NULL CHECK (match_set_version >= 1),
      entity_id          text NOT NULL CHECK (entity_id ~ '^[A-Z0-9]{{2,16}}$'),
      requested_by       text NOT NULL,
      requested_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
      snapshot_hash      text NOT NULL REFERENCES config_snapshots (snapshot_hash),
      configuration_hash text NOT NULL CHECK (configuration_hash ~ {HASH}),
      status             text NOT NULL CHECK (status IN ('running', 'succeeded', 'refused', 'failed')),
      items              integer CHECK (items >= 0),
      matched            integer CHECK (matched >= 0),
      suggested          integer CHECK (suggested >= 0),
      in_transit         integer CHECK (in_transit >= 0),
      open               integer CHECK (open >= 0),
      digest             text CHECK (digest ~ {HASH}),
      totals             jsonb,
      reason             text CHECK (length(reason) <= 2000),
      result             jsonb,
      settled_at         timestamptz,
      row_version        integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      CHECK (status = 'running' OR settled_at IS NOT NULL),
      CHECK (status <> 'succeeded' OR (digest IS NOT NULL AND totals IS NOT NULL AND items IS NOT NULL))
    )""",
    "CREATE UNIQUE INDEX matching_runs_one_running ON matching_runs (match_set_id, entity_id) WHERE status = 'running'",
    "CREATE INDEX matching_runs_by_entity ON matching_runs (entity_id, requested_at DESC, run_id)",
    "CREATE INDEX matching_runs_by_set ON matching_runs (match_set_id, entity_id, requested_at DESC)",
    "CREATE INDEX matching_runs_running ON matching_runs (requested_at) WHERE status = 'running'",
    "REVOKE DELETE, TRUNCATE ON matching_runs FROM close_app",
    _BOTH,
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM matching_runs) THEN
        RAISE EXCEPTION 'matching runs exist: the downgrade would lose them';
      END IF;
    END $$""",
    _JOURNALING,
    "DROP TABLE IF EXISTS matching_runs",
    "ALTER TABLE config_snapshots DROP CONSTRAINT config_snapshots_purpose_check",
    "ALTER TABLE config_snapshots ADD CONSTRAINT config_snapshots_purpose_check CHECK (purpose IN ('journaling'))",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
