"""Roles granted to groups (Stage 13a, ADR-0028).

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-09

- ``group_role_assignments``: a role granted to a group, in a scope, as the workspace names the group. One active
  grant per group, role and scope; revoked, never deleted, by the application role.
- ``group_memberships``: each person's groups as Databricks last told the app, read with the person's own token, and
  when. Every instance shares it.
- ``effective_roles``: who holds which role where, through their own grants or a group's. A membership counts for a
  day after it was read (a person who hasn't signed in for a day isn't found through their groups), so the scheduler
  and the checks on other people agree with what those people hold when they act.
- ``access_review_group_items``: a review's items for group grants, decided and closed as a person's are; a review
  counts them in ``group_items``.

The role catalog in the CHECK constraint must equal ``close_app.authz.Role`` (a test compares them).
"""

from __future__ import annotations

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

ROLES = (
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
    "pii_viewer",
    "privacy_officer",
)
_ROLE_LIST = ", ".join(f"'{r}'" for r in ROLES)
SCOPE = "'^[A-Z0-9]{2,16}$'"

UPGRADE = [
    f"""
    CREATE TABLE group_role_assignments (
      assignment_id uuid PRIMARY KEY,
      group_name    text NOT NULL CHECK (length(group_name) BETWEEN 1 AND 255),
      role          text NOT NULL CHECK (role IN ({_ROLE_LIST})),
      scope         text NOT NULL CHECK (scope = 'GLOBAL' OR scope ~ {SCOPE}),
      granted_by    text NOT NULL,
      granted_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
      revoked_by    text,
      revoked_at    timestamptz,
      CHECK ((revoked_by IS NULL) = (revoked_at IS NULL))
    )""",
    "CREATE UNIQUE INDEX group_role_assignments_active ON group_role_assignments (group_name, role, scope) "
    "WHERE revoked_at IS NULL",
    "CREATE INDEX group_role_assignments_holders ON group_role_assignments (scope, role, group_name) "
    "WHERE revoked_at IS NULL",
    "REVOKE DELETE, TRUNCATE ON group_role_assignments FROM close_app",
    """
    CREATE TABLE group_memberships (
      user_id text PRIMARY KEY CHECK (length(user_id) BETWEEN 1 AND 255),
      groups  text[] NOT NULL CHECK (cardinality(groups) <= 10000),
      read_at timestamptz NOT NULL DEFAULT clock_timestamp()
    )""",
    "CREATE INDEX group_memberships_groups ON group_memberships USING gin (groups)",
    """
    CREATE VIEW effective_roles AS
    SELECT user_id, role, scope, NULL::text AS via_group FROM role_assignments WHERE revoked_at IS NULL
    UNION ALL
    SELECT m.user_id, g.role, g.scope, g.group_name FROM group_role_assignments g
    JOIN group_memberships m ON m.groups @> ARRAY[g.group_name]
    WHERE g.revoked_at IS NULL AND m.read_at > clock_timestamp() - interval '24 hours'""",
    "REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON effective_roles FROM close_app",
    f"""
    CREATE TABLE access_review_group_items (
      review_id     uuid NOT NULL REFERENCES access_reviews (review_id),
      assignment_id uuid NOT NULL REFERENCES group_role_assignments (assignment_id),
      group_name    text NOT NULL,
      role          text NOT NULL,
      scope         text NOT NULL CHECK (scope = 'GLOBAL' OR scope ~ {SCOPE}),
      granted_by    text NOT NULL,
      granted_at    timestamptz NOT NULL,
      decision      text CHECK (decision IN ('keep', 'revoke')),
      reason        text CHECK (length(reason) BETWEEN 1 AND 2000),
      decided_by    text,
      decided_at    timestamptz,
      row_version   integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      PRIMARY KEY (review_id, assignment_id),
      CHECK ((decision IS NULL) = (decided_at IS NULL)),
      CHECK ((decided_by IS NULL) = (decided_at IS NULL)),
      CHECK (decision IS DISTINCT FROM 'revoke' OR reason IS NOT NULL)
    )""",
    "CREATE INDEX access_review_group_items_in_order ON access_review_group_items (review_id, scope, group_name, role)",
    "REVOKE DELETE, TRUNCATE ON access_review_group_items FROM close_app",
    "ALTER TABLE access_reviews ADD COLUMN group_items integer NOT NULL DEFAULT 0 CHECK (group_items >= 0)",
]

DOWNGRADE = [
    "ALTER TABLE access_reviews DROP COLUMN group_items",
    "DROP TABLE IF EXISTS access_review_group_items",
    "DROP VIEW IF EXISTS effective_roles",
    "DROP TABLE IF EXISTS group_memberships",
    "DROP TABLE IF EXISTS group_role_assignments",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
