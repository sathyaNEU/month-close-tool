"""Running journal rules (Stage 16b-2, ADR-0041).

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-10

- **A journal made by a rule.** ``journals.source`` takes ``rule``, and such a journal names the rule and the version
  that made it; every other journal leaves both empty. ``original_period`` marks a prior-period adjustment: a journal
  booked in a later period because the one it belongs to no longer took entries.
- **A rule's runs.** ``journal_rule_runs`` records each run: the rule and its version, the entity and period, what
  started it (a person, or a matching run that settled), the versions of the tables it read, how many sources it read,
  made journals of and skipped, and why each skip (the first 200). A run is queued, then run by the scheduler, which
  has the read path; at most one run of a rule, entity and period waits at a time.
- **A group's difference booked.** ``journal_match_groups`` links a journal to the matched group whose difference it
  books, with the difference as read. Insert-only for the app, as ``journal_match_items`` is: a group counts as booked
  while its journal isn't cancelled.
"""

from __future__ import annotations

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

SLUG = "'^[a-z][a-z0-9_]{2,63}$'"
ENTITY = "'^[A-Z0-9]{2,16}$'"
PERIOD = "'^[0-9]{4}-(0[1-9]|1[0-2])$'"
SOURCES = ("manual", "import", "recurring", "reversal", "matching", "rule")


def _sources(sources: tuple[str, ...]) -> str:
    listed = ", ".join(f"'{s}'" for s in sources)
    return f"ALTER TABLE journals ADD CONSTRAINT journals_source_check CHECK (source IN ({listed}))"


UPGRADE = [
    "ALTER TABLE journals DROP CONSTRAINT journals_source_check",
    _sources(SOURCES),
    f"""
    ALTER TABLE journals
      ADD COLUMN rule_id text CHECK (rule_id ~ {SLUG}),
      ADD COLUMN rule_version integer CHECK (rule_version >= 1),
      ADD COLUMN original_period text CHECK (original_period ~ {PERIOD}),
      ADD CONSTRAINT journals_rule CHECK (
        (source = 'rule') = (rule_id IS NOT NULL) AND (rule_id IS NULL) = (rule_version IS NULL)
      ),
      ADD CONSTRAINT journals_original_period CHECK (original_period IS NULL OR original_period < period)""",
    "CREATE INDEX journals_by_rule ON journals (rule_id, entity_id) WHERE rule_id IS NOT NULL",
    f"""
    CREATE TABLE journal_rule_runs (
      run_id           uuid PRIMARY KEY,
      entity_id        text NOT NULL CHECK (entity_id ~ {ENTITY}),
      rule_id          text NOT NULL CHECK (rule_id ~ {SLUG}),
      rule_version     integer NOT NULL CHECK (rule_version >= 1),
      period           text NOT NULL CHECK (period ~ {PERIOD}),
      trigger          text NOT NULL CHECK (trigger IN ('person', 'matching_run')),
      matching_run_id  uuid,
      requested_by     text NOT NULL,
      requested_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
      status           text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
      started_at       timestamptz,
      read_versions    jsonb NOT NULL DEFAULT '{{}}' CHECK (jsonb_typeof(read_versions) = 'object'),
      sources_read     integer CHECK (sources_read >= 0),
      journals_made    integer CHECK (journals_made >= 0),
      skipped          integer CHECK (skipped >= 0),
      skips            jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(skips) = 'array'),
      more_to_read     boolean NOT NULL DEFAULT false,
      reason           text CHECK (length(reason) <= 2000),
      finished_at      timestamptz,
      CHECK ((trigger = 'matching_run') = (matching_run_id IS NOT NULL)),
      CHECK ((status IN ('queued', 'running')) = (finished_at IS NULL)),
      CHECK ((status = 'queued') = (started_at IS NULL))
    )""",
    "CREATE INDEX journal_rule_runs_by_rule ON journal_rule_runs (entity_id, rule_id, requested_at DESC, run_id)",
    "CREATE INDEX journal_rule_runs_waiting ON journal_rule_runs (requested_at) WHERE status IN ('queued', 'running')",
    "CREATE UNIQUE INDEX journal_rule_runs_one_queued ON journal_rule_runs (entity_id, rule_id, period) "
    "WHERE status = 'queued'",
    "REVOKE DELETE, TRUNCATE ON journal_rule_runs FROM close_app",  # a run is kept, as matching runs are
    f"""
    CREATE TABLE journal_match_groups (
      journal_id        uuid NOT NULL REFERENCES journals (journal_id),
      match_set_id      text NOT NULL CHECK (match_set_id ~ {SLUG}),
      group_id          text NOT NULL CHECK (length(group_id) BETWEEN 1 AND 200),
      entity_id         text NOT NULL CHECK (entity_id ~ {ENTITY}),
      currency          text NOT NULL CHECK (currency ~ '^[A-Z]{{3}}$'),
      difference_minor  bigint NOT NULL CHECK (difference_minor <> 0),
      created_by        text NOT NULL,
      created_at        timestamptz NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY (journal_id, match_set_id, group_id)
    )""",
    "CREATE INDEX journal_match_groups_by_group ON journal_match_groups (match_set_id, group_id)",
    "REVOKE UPDATE, DELETE, TRUNCATE ON journal_match_groups FROM close_app",
]
DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM journals WHERE source = 'rule' OR original_period IS NOT NULL)
         OR EXISTS (SELECT 1 FROM journal_rule_runs) THEN
        RAISE EXCEPTION 'journal rules have run: the downgrade would lose their journals'' origins and their runs';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS journal_match_groups",
    "DROP TABLE IF EXISTS journal_rule_runs",
    "DROP INDEX IF EXISTS journals_by_rule",
    """
    ALTER TABLE journals
      DROP CONSTRAINT IF EXISTS journals_original_period,
      DROP CONSTRAINT IF EXISTS journals_rule,
      DROP COLUMN IF EXISTS original_period,
      DROP COLUMN IF EXISTS rule_version,
      DROP COLUMN IF EXISTS rule_id""",
    "ALTER TABLE journals DROP CONSTRAINT journals_source_check",
    _sources(SOURCES[:-1]),
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
