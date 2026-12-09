"""Account reconciliations in the control plane (Stage 8c, ADR-0023).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-09

- **Kind.** ``reconciliation_profiles`` joins the configuration kinds.
- **Reconciliations.** ``reconciliations`` holds, per entity, period and profile, a frozen copy of the profile, the
  balances last read (the GL's with the Postgres time of its read), and the certification's state and people.
- **Items.** ``reconciliation_items`` holds the reconciling items, each with the day it arose; a removed item keeps
  its row, marked removed. ``reconciliation_events`` is the insert-only history.
- **The close.** ``reconciliations_certified`` joins the close tasks' automatic checks.
"""

from __future__ import annotations

from alembic import op

revision = "0011"
down_revision = "0010"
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
)
OLD_KINDS = KINDS[:-1]
CHECKS = ("journals_settled", "suspense_clear", "gl_balanced", "erp_ties", "flux_reviewed", "reconciliations_certified")
OLD_CHECKS = CHECKS[:-1]
ENTITY = "'^[A-Z0-9]{2,16}$'"
PERIOD = "'^[0-9]{4}-(0[1-9]|1[0-2])$'"
NAME = "'^[a-z][a-z0-9_]{0,40}$'"
MAX_MINOR = 10**18 - 1


def _listed(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _kinds(kinds: tuple[str, ...]) -> str:
    return f"ALTER TABLE config_versions ADD CONSTRAINT config_versions_kind_check CHECK (kind IN ({_listed(kinds)}))"


def _checks(checks: tuple[str, ...]) -> str:
    return (
        f"ALTER TABLE close_tasks ADD CONSTRAINT close_tasks_check_name_check CHECK (check_name IN ({_listed(checks)}))"
    )


UPGRADE = [
    "ALTER TABLE config_versions DROP CONSTRAINT config_versions_kind_check",
    _kinds(KINDS),
    "ALTER TABLE close_tasks DROP CONSTRAINT close_tasks_check_name_check",
    _checks(CHECKS),
    f"""
    CREATE TABLE reconciliations (
      entity_id         text NOT NULL CHECK (entity_id ~ {ENTITY}),
      period            text NOT NULL CHECK (period ~ {PERIOD}),
      profile_id        text NOT NULL CHECK (profile_id ~ {NAME}),
      profiles_id       text NOT NULL,
      profiles_version  integer NOT NULL CHECK (profiles_version >= 1),
      name              text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
      account           text NOT NULL,
      risk              text NOT NULL CHECK (risk IN ('low', 'medium', 'high')),
      frequency         text NOT NULL CHECK (frequency IN ('monthly', 'quarterly')),
      preparer          text NOT NULL,
      reviewer          text NOT NULL,
      approver          text,
      supporting_source text NOT NULL,
      currency          text NOT NULL CHECK (currency ~ '^[A-Z]{{3}}$'),
      tolerance_minor   bigint NOT NULL CHECK (tolerance_minor BETWEEN 0 AND {MAX_MINOR}),
      auto_rule         text CHECK (auto_rule IN ('zero_balance', 'no_activity', 'within_tolerance_of_last')),
      instructions      text NOT NULL DEFAULT '' CHECK (length(instructions) <= 4000),
      status            text NOT NULL CHECK (status IN ('open', 'prepared', 'reviewed', 'certified')),
      gl_minor          bigint CHECK (abs(gl_minor) <= {MAX_MINOR}),
      activity_minor    bigint CHECK (abs(activity_minor) <= {MAX_MINOR}),
      gl_lines          integer CHECK (gl_lines >= 0),
      gl_read_at        timestamptz,
      supporting_minor  bigint CHECK (abs(supporting_minor) <= {MAX_MINOR}),
      supporting_note   text CHECK (length(supporting_note) <= 4000),
      prepared_by       text,
      prepared_at       timestamptz,
      reviewed_by       text,
      reviewed_at       timestamptz,
      approved_by       text,
      approved_at       timestamptz,
      certified_at      timestamptz,
      auto_evidence     jsonb,
      generated_by      text NOT NULL,
      generated_at      timestamptz NOT NULL DEFAULT clock_timestamp(),
      row_version       integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      PRIMARY KEY (entity_id, period, profile_id),
      FOREIGN KEY (entity_id, period) REFERENCES accounting_periods (entity_id, period),
      CHECK (reviewer <> preparer),
      CHECK (approver IS NULL OR approver NOT IN (preparer, reviewer)),
      CHECK ((risk = 'high') = (approver IS NOT NULL)),
      CHECK (status = 'open' OR (gl_read_at IS NOT NULL AND supporting_minor IS NOT NULL)),
      CHECK (status <> 'certified' OR certified_at IS NOT NULL),
      CHECK (reviewed_by IS NULL OR reviewed_by IS DISTINCT FROM prepared_by),
      CHECK (approved_by IS NULL OR approved_by NOT IN (prepared_by, reviewed_by))
    )""",
    "REVOKE DELETE, TRUNCATE ON reconciliations FROM close_app",
    f"""
    CREATE TABLE reconciliation_items (
      item_id           uuid PRIMARY KEY,
      entity_id         text NOT NULL,
      period            text NOT NULL,
      profile_id        text NOT NULL,
      kind              text NOT NULL CHECK (kind IN ('timing', 'adjustment', 'list_component')),
      description       text NOT NULL CHECK (length(description) BETWEEN 1 AND 2000),
      reference         text NOT NULL DEFAULT '' CHECK (length(reference) <= 200),
      amount_minor      bigint NOT NULL CHECK (amount_minor <> 0 AND abs(amount_minor) <= {MAX_MINOR}),
      arose_on          date NOT NULL,
      expected_clear_on date,
      journal_id        uuid REFERENCES journals (journal_id),
      carried_from      uuid REFERENCES reconciliation_items (item_id),
      created_by        text NOT NULL,
      created_at        timestamptz NOT NULL DEFAULT clock_timestamp(),
      removed_by        text,
      removed_at        timestamptz,
      FOREIGN KEY (entity_id, period, profile_id) REFERENCES reconciliations (entity_id, period, profile_id),
      CHECK ((removed_by IS NULL) = (removed_at IS NULL))
    )""",
    "CREATE INDEX reconciliation_items_by_reconciliation ON reconciliation_items (entity_id, period, profile_id)",
    "REVOKE DELETE, TRUNCATE ON reconciliation_items FROM close_app",
    """
    CREATE TABLE reconciliation_events (
      event_id   uuid PRIMARY KEY,
      entity_id  text NOT NULL,
      period     text NOT NULL,
      profile_id text NOT NULL,
      action     text NOT NULL CHECK (action IN ('generate', 'refresh', 'support', 'add_item', 'remove_item',
                                                'link_item', 'prepare', 'review', 'approve', 'auto_certify',
                                                'send_back', 'reopen', 'reassign')),
      actor      text NOT NULL,
      at         timestamptz NOT NULL DEFAULT clock_timestamp(),
      note       text,
      detail     jsonb,
      FOREIGN KEY (entity_id, period, profile_id) REFERENCES reconciliations (entity_id, period, profile_id)
    )""",
    "CREATE INDEX reconciliation_events_by_reconciliation ON reconciliation_events (entity_id, period, profile_id, at)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON reconciliation_events FROM close_app",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM reconciliations) THEN
        RAISE EXCEPTION 'reconciliations exist: the downgrade would lose them';
      END IF;
      IF EXISTS (SELECT 1 FROM config_versions WHERE kind = 'reconciliation_profiles') THEN
        RAISE EXCEPTION 'reconciliation profiles exist: the downgrade would lose them';
      END IF;
      IF EXISTS (SELECT 1 FROM close_tasks WHERE check_name = 'reconciliations_certified') THEN
        RAISE EXCEPTION 'a close task checks reconciliations: the downgrade would break it';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS reconciliation_events",
    "DROP TABLE IF EXISTS reconciliation_items",
    "DROP TABLE IF EXISTS reconciliations",
    "ALTER TABLE close_tasks DROP CONSTRAINT close_tasks_check_name_check",
    _checks(OLD_CHECKS),
    "ALTER TABLE config_versions DROP CONSTRAINT config_versions_kind_check",
    _kinds(OLD_KINDS),
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
