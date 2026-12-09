"""Supporting balances in the control plane (Stage 8c-2, ADR-0023).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-09

- **Runs.** ``supporting_runs`` holds each run of the supporting-balances job for an entity, through a period, with
  its outcome and the digest of the inputs it read.
- **Balances.** ``supporting_balances`` holds a succeeded run's balances by period and source, insert-only.
- **Reconciliations** record the run a computed supporting balance came from.
"""

from __future__ import annotations

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

ENTITY = "'^[A-Z0-9]{2,16}$'"
PERIOD = "'^[0-9]{4}-(0[1-9]|1[0-2])$'"
HASH = "'^[0-9a-f]{64}$'"
MAX_MINOR = 10**18 - 1

UPGRADE = [
    f"""
    CREATE TABLE supporting_runs (
      run_id        uuid PRIMARY KEY,
      entity_id     text NOT NULL CHECK (entity_id ~ {ENTITY}),
      through       text NOT NULL CHECK (through ~ {PERIOD}),
      requested_by  text NOT NULL,
      requested_at  timestamptz NOT NULL DEFAULT clock_timestamp(),
      status        text NOT NULL CHECK (status IN ('running', 'succeeded', 'refused', 'failed')),
      inputs_digest text CHECK (inputs_digest ~ {HASH}),
      balances      integer CHECK (balances >= 0),
      reason        text CHECK (length(reason) <= 2000),
      result        jsonb,
      settled_at    timestamptz,
      row_version   integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      CHECK (status = 'running' OR settled_at IS NOT NULL),
      CHECK (status <> 'succeeded' OR (inputs_digest IS NOT NULL AND balances IS NOT NULL))
    )""",
    "CREATE INDEX supporting_runs_by_entity ON supporting_runs (entity_id, requested_at DESC)",
    "REVOKE DELETE, TRUNCATE ON supporting_runs FROM close_app",
    f"""
    CREATE TABLE supporting_balances (
      run_id        uuid NOT NULL REFERENCES supporting_runs (run_id),
      entity_id     text NOT NULL CHECK (entity_id ~ {ENTITY}),
      period        text NOT NULL CHECK (period ~ {PERIOD}),
      source        text NOT NULL CHECK (source IN ('stored_value', 'seller_payables', 'psp_balance')),
      currency      text NOT NULL CHECK (currency ~ '^[A-Z]{{3}}$'),
      balance_minor bigint NOT NULL CHECK (abs(balance_minor) <= {MAX_MINOR}),
      components    jsonb NOT NULL,
      PRIMARY KEY (run_id, period, source)
    )""",
    "CREATE INDEX supporting_balances_by_period ON supporting_balances (entity_id, period, source)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON supporting_balances FROM close_app",
    "ALTER TABLE reconciliations ADD COLUMN supporting_run_id uuid REFERENCES supporting_runs (run_id)",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM supporting_runs) THEN
        RAISE EXCEPTION 'supporting-balance runs exist: the downgrade would lose them';
      END IF;
    END $$""",
    "ALTER TABLE reconciliations DROP COLUMN IF EXISTS supporting_run_id",
    "DROP TABLE IF EXISTS supporting_balances",
    "DROP TABLE IF EXISTS supporting_runs",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
