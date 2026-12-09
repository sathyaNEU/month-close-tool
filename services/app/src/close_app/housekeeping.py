"""Housekeeping (Stage 12a): the purges that keep the control plane's tables from growing with history.

Each purge runs batch after batch, each in a transaction of its own so no lock is held long, until a batch comes back
short (done) or its time budget is spent (the next run goes on from there). A backlog is cleared in one run, not
10,000 rows an hour.

- ``idempotency-purge``, hourly: stored responses whose 24 hours are up (Stage 11b, ``idempotency.purge_expired``).
- ``outbox-purge``, hourly: outbox events delivered a week ago, and the receipts their consumers kept as long. An event
  is delivered again only between its handler's commit and its mark, moments apart, so a week-old receipt guards
  nothing. A dead-lettered event stays for an operator.
- ``notifications-purge``, daily: reminders and escalations read 90 days ago or written a year ago, through
  ``purge_notifications`` (migration 0016), as the app may not delete a notification itself.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Final

from sqlalchemy import Connection, Engine, text

BATCH: Final = 5_000
BUDGET_S: Final = 30.0
OUTBOX_KEPT_DAYS: Final = 7
_DELIVERED: Final = text(
    "DELETE FROM outbox WHERE id IN (SELECT id FROM outbox "
    "WHERE delivered_at < now() - make_interval(days => :days) LIMIT :n)"
)
_RECEIPTS: Final = text(
    "DELETE FROM outbox_receipts WHERE ctid IN (SELECT ctid FROM outbox_receipts "
    "WHERE applied_at < now() - make_interval(days => :days) LIMIT :n)"
)
_NOTIFICATIONS: Final = text("SELECT purge_notifications(:n)")


def in_batches(
    engine: Engine, one: Callable[[Connection, int], int], *, batch: int = BATCH, budget_s: float = BUDGET_S
) -> int:
    """Run ``one`` (it deletes at most ``batch`` rows and says how many) until a batch comes back short or
    ``budget_s`` is spent. Returns how many rows went."""
    total, started = 0, time.monotonic()
    while True:
        with engine.begin() as tx:
            gone = one(tx, batch)
        total += gone
        if gone < batch or time.monotonic() - started >= budget_s:
            return total


def purge_outbox(
    engine: Engine, *, batch: int = BATCH, budget_s: float = BUDGET_S, kept_days: int = OUTBOX_KEPT_DAYS
) -> int:
    """Delivered events and their consumers' receipts, ``kept_days`` on. Returns how many rows went."""

    def events(tx: Connection, n: int) -> int:
        return int(tx.execute(_DELIVERED, {"n": n, "days": kept_days}).rowcount)

    def receipts(tx: Connection, n: int) -> int:
        return int(tx.execute(_RECEIPTS, {"n": n, "days": kept_days}).rowcount)

    return in_batches(engine, events, batch=batch, budget_s=budget_s) + in_batches(
        engine, receipts, batch=batch, budget_s=budget_s
    )


def purge_notifications(engine: Engine, *, batch: int = BATCH, budget_s: float = BUDGET_S) -> int:
    """Reminders and escalations past their retention (the function holds the rules). Returns how many went."""

    def reminders(tx: Connection, n: int) -> int:
        return int(tx.execute(_NOTIFICATIONS, {"n": n}).scalar_one())

    return in_batches(engine, reminders, batch=batch, budget_s=budget_s)
