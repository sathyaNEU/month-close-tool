"""Indexes for one install's 10,000 users (Stage 12a): every hot query an index can serve.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-09

Each index serves a query that would otherwise read a growing table whole:

- **Lists:** the journal list's order, batches by entity, a user's inbox in its order, delegations by either person,
  attachments by journal, and audit events by actor or action.
- **The scheduler, every tick:** journals and batches waiting for approval, who holds a role in an entity, open close
  tasks that are due, unfinished runs and attempts, the outbox's per-aggregate order, and expired idempotency keys.
- **The evidence pack:** audit events by time (a BRIN index: the table is append-only, in time order).

They are built ``CONCURRENTLY``, so an upgrade never blocks writes on a large table. A build that failed leaves an
invalid index, so each is dropped first: a rerun builds it again.
"""

from __future__ import annotations

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

INDEXES = (
    ("journals_by_entity_number", "journals (entity_id, number DESC)"),
    ("journals_by_entity_period", "journals (entity_id, period)"),
    ("journals_waiting", "journals (entity_id) WHERE status = 'pending_approval' AND batch_id IS NULL"),
    ("journal_batches_by_entity", "journal_batches (entity_id, created_at DESC, batch_id DESC)"),
    ("journal_batches_waiting", "journal_batches (entity_id) WHERE status = 'pending_approval'"),
    ("journal_approvals_by_batch", "journal_approvals (batch_id, submission) WHERE batch_id IS NOT NULL"),
    ("attachments_by_journal", "attachments (journal_id)"),
    ("delegations_by_delegator", "delegations (delegator)"),
    ("delegations_by_delegate", "delegations (delegate)"),
    ("notifications_inbox", "notifications (user_id, (read_at IS NOT NULL), created_at DESC, notification_id)"),
    ("audit_events_by_actor", "audit_events (actor, seq)"),
    ("audit_events_by_action", "audit_events (action, seq)"),
    ("audit_events_by_time", "audit_events USING brin (recorded_at)"),
    ("role_assignments_holders", "role_assignments (scope, role, user_id) WHERE revoked_at IS NULL"),  # covering
    ("close_tasks_due", "close_tasks (due_on) WHERE status <> 'done'"),
    ("posting_runs_posting", "posting_runs (requested_at) WHERE status = 'posting'"),
    ("supporting_runs_running", "supporting_runs (requested_at) WHERE status = 'running'"),
    ("pii_erasures_running", "pii_erasures (requested_at) WHERE status = 'running'"),
    (
        "run_attempts_to_observe",
        "run_attempts (first_submitted_at, run_id, attempt) "
        "WHERE state IN ('submitted', 'running') AND external_run_id IS NOT NULL",
    ),
    (
        "run_attempts_quarantined",
        "run_attempts (quarantine_until) WHERE state = 'terminated' AND quarantine_until IS NOT NULL",
    ),
    ("outbox_undelivered", "outbox (aggregate_id, id) WHERE delivered_at IS NULL"),
    ("idempotency_keys_expiry", "idempotency_keys (expires_at)"),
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
