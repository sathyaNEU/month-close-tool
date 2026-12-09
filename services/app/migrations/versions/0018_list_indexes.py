"""Indexes for the lists paged in Stage 12a: each page is read in its order, not sorted from the whole table.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-09

- Posting and journaling runs by entity, newest first (supporting runs and erasures had theirs).
- An access review's items in the page order: scope, user and role. A review lists every assignment in its scopes,
  tens of thousands in an install of 10,000 people.

Built ``CONCURRENTLY``, dropped first so a rerun rebuilds one a failed build left invalid (as 0015).
"""

from __future__ import annotations

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

INDEXES = (
    ("posting_runs_by_entity", "posting_runs (entity_id, requested_at DESC, run_id)"),
    ("journaling_runs_by_entity", "journaling_runs (entity_id, requested_at DESC, run_id)"),
    ("access_review_items_in_order", "access_review_items (review_id, scope, user_id, role)"),
)


def upgrade() -> None:
    with op.get_context().autocommit_block():  # CONCURRENTLY can't run in a transaction
        for name, on in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
            op.execute(f"CREATE INDEX CONCURRENTLY {name} ON {on}")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name, _ in reversed(INDEXES):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
