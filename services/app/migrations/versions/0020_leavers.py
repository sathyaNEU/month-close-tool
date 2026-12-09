"""Leavers (Stage 13c): when each person last signed in, and who the workspace says is gone.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-09

- ``people.last_seen_on``: the day of the person's latest request, written at most once a day per person and
  instance.
- ``people.gone_since`` and ``gone_reason``: the workspace says the person is inactive, or doesn't know them, as the
  daily scan last read it with the app's own identity. A request from the person clears them: the proxy let them in.
- ``workspace_directory``: whether the app could read the workspace's users at its last try, when, how many it
  read, and how many it refused to mark gone at once. One row.
- People seen before this migration are taken as seen on its day: dormancy counts from the upgrade, not from when
  their name last changed.

Stage 13a's groups, corrected here (0019 is applied on the dev workspace, so it stays as it was):

- ``group_memberships.stands_until``: how long a read may stand when the person's groups can't be read again, set
  when it is stored from the app's ``CLOSE_GROUPS_STALE_S`` (a day at most). ``effective_roles`` counts a membership
  until then, so the database and the app agree on a person's groups whatever the setting.
"""

from __future__ import annotations

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

# Who holds which role where, through their own grants or a group's (0019), with the window a membership counts in.
_VIEW = """
    CREATE OR REPLACE VIEW effective_roles AS
    SELECT user_id, role, scope, NULL::text AS via_group FROM role_assignments WHERE revoked_at IS NULL
    UNION ALL
    SELECT m.user_id, g.role, g.scope, g.group_name FROM group_role_assignments g
    JOIN group_memberships m ON m.groups @> ARRAY[g.group_name]
    WHERE g.revoked_at IS NULL AND {window}"""

UPGRADE = [
    "ALTER TABLE people ADD COLUMN last_seen_on date",
    "ALTER TABLE people ADD COLUMN gone_since timestamptz",
    "ALTER TABLE people ADD COLUMN gone_reason text CHECK (gone_reason IN ('inactive', 'unknown'))",
    "ALTER TABLE people ADD CONSTRAINT people_gone_together CHECK ((gone_since IS NULL) = (gone_reason IS NULL))",
    "CREATE INDEX people_gone ON people (gone_since) WHERE gone_since IS NOT NULL",
    """
    CREATE TABLE workspace_directory (
      id         smallint PRIMARY KEY CHECK (id = 1),
      readable   boolean NOT NULL,
      users      integer CHECK (users >= 0),
      refused    integer CHECK (refused >= 0),
      detail     text CHECK (length(detail) <= 500),
      checked_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )""",
    "REVOKE DELETE, TRUNCATE ON workspace_directory FROM close_app",
    "UPDATE people SET last_seen_on = CAST(now() AS date) WHERE last_seen_on IS NULL",
    "ALTER TABLE group_memberships ADD COLUMN stands_until timestamptz",
    "UPDATE group_memberships SET stands_until = read_at + interval '24 hours'",
    "ALTER TABLE group_memberships ALTER COLUMN stands_until SET NOT NULL",
    "ALTER TABLE group_memberships ADD CONSTRAINT group_memberships_stand CHECK "
    "(stands_until > read_at AND stands_until <= read_at + interval '24 hours')",
    _VIEW.format(window="m.stands_until > clock_timestamp()"),
]

DOWNGRADE = [
    _VIEW.format(window="m.read_at > clock_timestamp() - interval '24 hours'"),  # 0019's
    "ALTER TABLE group_memberships DROP CONSTRAINT IF EXISTS group_memberships_stand",
    "ALTER TABLE group_memberships DROP COLUMN IF EXISTS stands_until",
    "DROP TABLE IF EXISTS workspace_directory",
    "DROP INDEX IF EXISTS people_gone",
    "ALTER TABLE people DROP CONSTRAINT IF EXISTS people_gone_together",
    "ALTER TABLE people DROP COLUMN IF EXISTS gone_reason",
    "ALTER TABLE people DROP COLUMN IF EXISTS gone_since",
    "ALTER TABLE people DROP COLUMN IF EXISTS last_seen_on",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
