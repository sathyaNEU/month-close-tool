"""Access reviews (Stage 11a, ADR-0024).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-09

- **Reviews.** ``access_reviews`` holds each review: the scopes it covers (entities, or ``GLOBAL``), when it is due,
  who opened and closed it, and how many of its items were revoked. One review is open at a time.
- **Items.** ``access_review_items`` holds a row per role assignment active in scope when the review opened, and the
  decision on it: keep, or revoke with a reason. The table refuses a decision by the item's own user, as the app does.
  Closing a review revokes the assignments marked for revocation, in the same transaction.
"""

from __future__ import annotations

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

SCOPE = "'^(GLOBAL|[A-Z0-9]{2,16})$'"

UPGRADE = [
    """
    CREATE TABLE access_reviews (
      review_id   uuid PRIMARY KEY,
      scopes      text[] NOT NULL CHECK (cardinality(scopes) BETWEEN 1 AND 500),
      due_on      date NOT NULL,
      status      text NOT NULL CHECK (status IN ('open', 'closed')),
      opened_by   text NOT NULL,
      opened_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
      closed_by   text,
      closed_at   timestamptz,
      items       integer NOT NULL CHECK (items >= 0),
      revoked     integer CHECK (revoked >= 0),
      row_version integer NOT NULL DEFAULT 1 CHECK (row_version >= 1),
      CHECK ((status = 'closed') = (closed_at IS NOT NULL)),
      CHECK ((closed_by IS NULL) = (closed_at IS NULL))
    )""",
    "CREATE UNIQUE INDEX access_reviews_one_open ON access_reviews ((true)) WHERE status = 'open'",
    "REVOKE DELETE, TRUNCATE ON access_reviews FROM close_app",
    f"""
    CREATE TABLE access_review_items (
      review_id     uuid NOT NULL REFERENCES access_reviews (review_id),
      assignment_id uuid NOT NULL REFERENCES role_assignments (assignment_id),
      user_id       text NOT NULL,
      role          text NOT NULL,
      scope         text NOT NULL CHECK (scope ~ {SCOPE}),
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
      CHECK (decision IS DISTINCT FROM 'revoke' OR reason IS NOT NULL),
      CHECK (decided_by IS DISTINCT FROM user_id)
    )""",
    "CREATE INDEX access_review_items_by_scope ON access_review_items (review_id, scope, decision)",
    "REVOKE DELETE, TRUNCATE ON access_review_items FROM close_app",
]

DOWNGRADE = [
    """
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM access_reviews) THEN
        RAISE EXCEPTION 'access reviews exist: the downgrade would lose them';
      END IF;
    END $$""",
    "DROP TABLE IF EXISTS access_review_items",
    "DROP TABLE IF EXISTS access_reviews",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
