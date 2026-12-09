"""Housekeeping (Stage 12a): the control plane's transport and inbox tables stop growing with history.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-09

- **The outbox.** Delivered events, and the receipts their consumers keep, are purged a week on (the app may delete
  them already). A dead-lettered event stays for an operator. Each purge finds its rows by an index.
- **Notifications.** The app may not delete them (0004). ``purge_notifications(batch)`` deletes, as their owner, only
  reminders and escalations: read 90 days ago, or written a year ago. A skipped recurring journal's notice is evidence
  for the period's export, and stays. The app may run the function, and nothing else deletes a notification.
"""

from __future__ import annotations

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

REMINDERS = "('reminder', 'escalation', 'task_due', 'task_escalation')"
INDEXES = (
    ("outbox_delivered", "outbox (delivered_at) WHERE delivered_at IS NOT NULL"),
    ("outbox_receipts_by_time", "outbox_receipts (applied_at)"),
    ("notifications_purgeable", f"notifications (created_at) WHERE kind IN {REMINDERS}"),
)
PURGE = """
CREATE FUNCTION purge_notifications(batch integer) RETURNS integer
LANGUAGE sql SECURITY DEFINER SET search_path = close, pg_temp AS $$
  WITH gone AS (
    DELETE FROM notifications WHERE notification_id IN (
      SELECT notification_id FROM notifications
      WHERE kind IN ('reminder', 'escalation', 'task_due', 'task_escalation')
        AND created_at < clock_timestamp() - interval '90 days'
        AND (read_at < clock_timestamp() - interval '90 days' OR created_at < clock_timestamp() - interval '365 days')
      LIMIT least(greatest(batch, 0), 10000))
    RETURNING 1)
  SELECT count(*)::integer FROM gone
$$"""


def upgrade() -> None:
    op.execute(PURGE)
    op.execute("REVOKE ALL ON FUNCTION purge_notifications(integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION purge_notifications(integer) TO close_app")
    with op.get_context().autocommit_block():  # CONCURRENTLY can't run in a transaction
        for name, on in INDEXES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
            op.execute(f"CREATE INDEX CONCURRENTLY {name} ON {on}")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name, _ in reversed(INDEXES):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
    op.execute("DROP FUNCTION IF EXISTS purge_notifications(integer)")
