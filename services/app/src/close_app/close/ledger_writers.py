"""The writer check in the app (Stage 11a, ADR-0024): only the engine's jobs wrote the engine's tables in a period.

It reads, through the read path's history reader, every commit to the engine's match and ledger tables from a day
before the period's first day until now (a day early, so no entity's time zone leaves a gap between one period's window
and the next), and judges each by ``close_platform.query.writers``: the jobs' identity on Databricks
(``CLOSE_JOBS_IDENTITY``), or locally the engine's run metadata. The close checklist's ``ledger_writers`` check runs it,
and the period's evidence pack lists every commit it read.

Like the GL's reads, it never runs inside a database transaction.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Final

from sqlalchemy import Connection, text

from close_app.context import AppContext
from close_app.errors import Problem
from close_platform.query import QueryBusyError, QueryTimeoutError, writers
from close_platform.query.writers import WriterCheck

_STARTS: Final = text("SELECT starts_on FROM accounting_periods WHERE entity_id = :e AND period = :p")
LEAD: Final = timedelta(days=1)


def window_start(starts_on: date) -> datetime:
    """Where a period's window starts: a day before its first day, at midnight UTC."""
    return datetime(starts_on.year, starts_on.month, starts_on.day, tzinfo=UTC) - LEAD


def period_window_start(conn: Connection, entity_id: str, period: str) -> datetime:
    """The window's start for an entity's period, from the period's first day (the calendar month's when the entity
    has no such period yet)."""
    starts_on = conn.execute(_STARTS, {"e": entity_id, "p": period}).scalar()
    if starts_on is None:
        year, month = (int(part) for part in period.split("-"))
        starts_on = date(year, month, 1)
    return window_start(starts_on)


def run(ctx: AppContext, since: datetime) -> WriterCheck:
    """Every commit to the engine's tables from ``since`` until now, judged. A read path that is busy or can't be
    reached is a 503 to retry, and a history read that outlasts the timeout a 504."""
    if ctx.history is None:
        raise Problem(503, "The engine's tables can't be read", "no read path is configured")
    try:
        return writers.check(ctx.history, since=since, until=datetime.now(tz=UTC), identity=ctx.settings.jobs_identity)
    except QueryBusyError:  # busy, or unreachable (QueryUnavailableError)
        raise Problem(503, "The read path is busy", "retry shortly") from None
    except QueryTimeoutError:
        raise Problem(504, "Reading the engine's history timed out") from None
