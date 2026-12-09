"""Personal data: who may reveal it, and the record of each erasure (Stage 11d, ADR-0027).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-09

- **Roles.** ``pii_viewer`` reveals personal values in the scope it holds (``pii.read``), and ``privacy_officer`` also
  erases people from the vault (``pii.erase``).
- **Erasures.** ``pii_erasures`` records each erasure: who asked for it and for which case, the tokens (never a
  value), the run of the ``pii_erase`` job that deleted their vault rows, and how it ended. A row is never deleted.
"""

from __future__ import annotations

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

OLD_ROLES = (
    "platform_admin",
    "config_author",
    "config_approver",
    "match_preparer",
    "match_approver",
    "journal_preparer",
    "journal_approver_l1",
    "journal_approver_l2",
    "journal_approver_l3",
    "controller",
    "auditor",
    "integration_client",
)
ROLES = (*OLD_ROLES, "pii_viewer", "privacy_officer")
TOKENS = "'^pii_[0-9a-f]{32}(,pii_[0-9a-f]{32})*$'"
CASE = "'^[A-Za-z0-9][A-Za-z0-9 ._/#:()-]{2,79}$'"  # close_app.pii.CASE: a case or ticket, never a person's details


def _roles(roles: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{r}'" for r in roles)
    return f"ALTER TABLE role_assignments ADD CONSTRAINT role_assignments_role_check CHECK (role IN ({listed}))"


UPGRADE = [
    "ALTER TABLE role_assignments DROP CONSTRAINT role_assignments_role_check",
    _roles(ROLES),
    f"""
    CREATE TABLE pii_erasures (
      run_id       uuid PRIMARY KEY,
      requested_by text NOT NULL,
      requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
      case_ref     text NOT NULL CHECK (case_ref ~ {CASE}),
      tokens       text[] NOT NULL CHECK (cardinality(tokens) BETWEEN 1 AND 100)
                   CHECK (array_to_string(tokens, ',') ~ {TOKENS}),
      status       text NOT NULL CHECK (status IN ('running', 'erased', 'failed')),
      deleted_rows integer CHECK (deleted_rows >= 0),
      failure      text CHECK (length(failure) <= 2000),
      settled_at   timestamptz,
      result       jsonb,
      row_version  integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      CHECK ((status = 'running') = (settled_at IS NULL)),
      CHECK ((status = 'erased') = (deleted_rows IS NOT NULL)),
      CHECK ((status = 'failed') = (failure IS NOT NULL))
    )""",
    "CREATE INDEX pii_erasures_by_time ON pii_erasures (requested_at DESC)",
    "REVOKE DELETE, TRUNCATE ON pii_erasures FROM close_app",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM role_assignments WHERE role IN ('pii_viewer', 'privacy_officer')) THEN
        RAISE EXCEPTION 'personal-data roles were granted: the downgrade would lose them';
      END IF;
      IF EXISTS (SELECT 1 FROM pii_erasures) THEN
        RAISE EXCEPTION 'erasures were recorded: the downgrade would lose their record';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS pii_erasures",
    "ALTER TABLE role_assignments DROP CONSTRAINT role_assignments_role_check",
    _roles(OLD_ROLES),
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
