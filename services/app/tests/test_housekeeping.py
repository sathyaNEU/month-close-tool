"""Housekeeping (Stage 12a): the purges finish, batch after batch, and take only what is past its retention.

- **Idempotency keys** whose 24 hours are up, until none is left, or until the run's time budget is spent.
- **The outbox:** events delivered a week ago and receipts as old; an undelivered or dead-lettered event stays.
- **Notifications:** reminders and escalations read 90 days ago or written a year ago, through the one function the
  app may run; a skipped recurring journal's notice is evidence and stays, and the app can't delete one itself.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

from close_app import housekeeping, idempotency

pytestmark = pytest.mark.pg

_KEY = text(
    "INSERT INTO idempotency_keys (principal, method, route, key, request_sha256, response_status, response_body, "
    "expires_at) VALUES ('u1', 'POST', '/api/v1/x', :k, '\\x00', 201, '{}', now() + make_interval(hours => :h))"
)
_EVENT = text(
    "INSERT INTO outbox (event_id, topic, aggregate_id, payload, delivered_at, dead_at) "
    "VALUES (:e, 't', :a, '{}', now() - make_interval(days => :delivered), now() - make_interval(days => :dead))"
)
_RECEIPT = text(
    "INSERT INTO outbox_receipts (consumer, event_id, applied_at) VALUES ('c', :e, now() - make_interval(days => :d))"
)
_NOTE = text(
    "INSERT INTO notifications (notification_id, user_id, kind, dedup_key, entity_id, message, created_at, read_at) "
    "VALUES (:id, 'u1', :kind, :key, 'US01', 'm', now() - make_interval(days => :made), "
    "now() - make_interval(days => :read))"
)


def _left(engine: Engine, sql: str) -> list[Any]:
    with engine.connect() as conn:
        return sorted(conn.execute(text(sql)).scalars())


def test_expired_keys_are_purged_until_none_is_left_or_the_budget_is_spent(engine: Engine) -> None:
    with engine.begin() as tx:
        for i in range(7):
            tx.execute(_KEY, {"k": f"expired-{i:04d}", "h": -1})
        tx.execute(_KEY, {"k": "still-live-0001", "h": 23})
    assert idempotency.purge_expired(engine, batch=3, budget_s=0) == 3  # the budget is spent after one batch
    assert idempotency.purge_expired(engine, batch=3) == 4  # three, then one: a short batch, so done
    assert idempotency.purge_expired(engine, batch=3) == 0
    assert _left(engine, "SELECT key FROM idempotency_keys") == ["still-live-0001"]


def test_delivered_events_and_receipts_go_a_week_on_and_nothing_undelivered_does(engine: Engine) -> None:
    kept, gone = [], []
    with engine.begin() as tx:
        for i in range(5):  # delivered eight days ago: past the week
            gone.append(uuid.uuid4())
            tx.execute(_EVENT, {"e": gone[-1], "a": f"run:{i}", "delivered": 8, "dead": None})
        kept.append(uuid.uuid4())  # delivered yesterday
        tx.execute(_EVENT, {"e": kept[-1], "a": "run:recent", "delivered": 1, "dead": None})
        kept.append(uuid.uuid4())  # never delivered
        tx.execute(_EVENT, {"e": kept[-1], "a": "run:waiting", "delivered": None, "dead": None})
        kept.append(uuid.uuid4())  # dead-lettered a month ago: an operator's to look at
        tx.execute(_EVENT, {"e": kept[-1], "a": "run:dead", "delivered": None, "dead": 30})
        for event_id in gone:
            tx.execute(_RECEIPT, {"e": event_id, "d": 8})
        tx.execute(_RECEIPT, {"e": kept[0], "d": 1})
    assert housekeeping.purge_outbox(engine, batch=2) == 5 + 5
    assert _left(engine, "SELECT event_id FROM outbox") == sorted(kept)
    assert _left(engine, "SELECT event_id FROM outbox_receipts") == [kept[0]]
    assert housekeeping.purge_outbox(engine, batch=2) == 0


def test_old_reminders_go_through_the_function_and_evidence_stays(engine: Engine) -> None:
    rows = {
        "read-long-ago": ("reminder", 101, 95),  # read more than 90 days ago: goes
        "task-read-long-ago": ("task_due", 120, 91),
        "escalation-unread-a-year": ("escalation", 400, None),  # never read, written over a year ago: goes
        "unread-recent": ("reminder", 100, None),  # unread, under a year: stays for its reader
        "read-lately": ("escalation", 100, 10),
        "skipped-recurring": ("recurring_skipped", 400, 399),  # evidence for the period's export: stays
    }
    with engine.begin() as tx:
        for key, (kind, made, read) in rows.items():
            tx.execute(_NOTE, {"id": uuid.uuid4(), "kind": kind, "key": key, "made": made, "read": read})
    assert housekeeping.purge_notifications(engine, batch=2) == 3
    assert _left(engine, "SELECT dedup_key FROM notifications") == ["read-lately", "skipped-recurring", "unread-recent"]
    with pytest.raises(ProgrammingError, match="permission denied"), engine.begin() as tx:
        tx.execute(text("DELETE FROM notifications"))  # the app's own role still can't
    with engine.begin() as tx:
        assert tx.execute(text("SELECT purge_notifications(-5)")).scalar_one() == 0
