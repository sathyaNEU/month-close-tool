"""Daily reconciliations (Stage 17d-3, ADR-0047): a reconciliation day for each business day of the entity's calendar
in the period, each with its balances at the day's end, done when the matched rule certifies it or the preparer
explains it. The month's reconciliation waits for its days.

- **Made with the month's** (:func:`make`), from the calendar read before the transaction (:func:`calendar_for`): the
  read path's calendar lookup, as close checklists use it. The calendar's code and version stay on the reconciliation.
- **Read on each refresh** (:func:`record`, inside the refresh's transaction, on what the refresh read before it):
  - **a day's GL balance** is the period's closing balance less what the ledger's detail dates after the day
    (:func:`close_contracts.config.reconciliation.day_end_balances`). It is recorded only when the detail ties: the
    period's subledger and journal lines sum to the GL's activity for the accounts. Otherwise the days keep their
    last read, and the refresh's history says why;
  - **a match set's day:** its side's items open at the day's end, in the reconciliation's currency, at the version
    the month's read pinned (:func:`close_app.close.matching_support.read_days`). A bank day's supporting balance is
    the statement's, which its preparer enters when explaining it;
  - **a done day whose balances moved** is open again, its explanation or certification kept only in the history.
- **The matched rule** certifies an open day the read reached (it ended before the read began) when the match set's
  latest run settled after the day, the difference is within the allowance, and no item still open was older than
  the profile's limit at the day's end.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

from sqlalchemy import Connection, RowMapping, text

from close_app.close.matching_support import MatchingDays, key
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.journals import periods
from close_app.ledger.balances import Dated
from close_contracts.config.reconciliation import (
    STALE_AFTER_DAYS,
    age_days,
    allowance,
    auto_certifies,
    day_end_balances,
)

DAY_FIELDS: Final = (
    "day", "gl_minor", "gl_read_at", "supporting_minor", "supporting_note", "matching_read", "status", "explanation",
    "explained_by", "explained_at", "certified_at", "evidence", "row_version",
)  # fmt: skip
_DAYS: Final = text(
    "SELECT * FROM reconciliation_days WHERE entity_id = :e AND period = :p AND profile_id = :r ORDER BY day"
)
_DAYS_LOCKED: Final = text(
    "SELECT * FROM reconciliation_days WHERE entity_id = :e AND period = :p AND profile_id = :r ORDER BY day FOR UPDATE"
)
_DAY_LOCKED: Final = text(
    "SELECT * FROM reconciliation_days WHERE entity_id = :e AND period = :p AND profile_id = :r AND day = :d FOR UPDATE"
)
_COUNTS: Final = text(
    "SELECT count(*) AS total, count(*) FILTER (WHERE status = 'open') AS open FROM reconciliation_days "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_MAKE: Final = text("INSERT INTO reconciliation_days (entity_id, period, profile_id, day) VALUES (:e, :p, :r, :d)")
_RECORD: Final = text(
    "UPDATE reconciliation_days SET gl_minor = :gl, gl_read_at = :at, supporting_minor = :s, supporting_note = :n, "
    "matching_read = CAST(:m AS jsonb), status = :status, explanation = :x, explained_by = :xby, explained_at = :xat, "
    "certified_at = :cat, evidence = CAST(:ev AS jsonb), row_version = row_version + 1 "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r AND day = :d"
)
_EXPLAINED: Final = text(
    "UPDATE reconciliation_days SET status = 'explained', explanation = :x, explained_by = :by, "
    "explained_at = clock_timestamp(), supporting_minor = :s, supporting_note = :n, row_version = row_version + 1 "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r AND day = :d"
)
_LATEST_RUN: Final = text(
    "SELECT run_id, settled_at FROM matching_runs WHERE match_set_id = :ms AND entity_id = :e AND status = 'succeeded' "
    "ORDER BY settled_at DESC, run_id DESC LIMIT 1"
)
DAILY: Final = "daily"


# ---------------------------------------------------------------------------------------------- the calendar


@dataclass(frozen=True)
class Calendar:
    """The business days of an entity's calendar in a period, read before generating: its code, the version read, and
    the days."""

    code: str
    version: int | None
    days: tuple[date, ...]


def calendar_for(ctx: AppContext, entity_id: str, period: str) -> Calendar:
    """The entity's business days in the period, through the read path's calendar lookup (never inside a
    transaction). Refused when the lake has no calendar for the entity, or it doesn't cover every day of the period."""
    if ctx.calendars is None:
        raise Problem(503, "Business calendars aren't available", "the read path isn't configured")
    start, end = periods.bounds(period)
    found = ctx.calendars.calendar(entity_id, start, end)
    if found is None:
        detail = f"ref.entities has no calendar code for {entity_id}, and a daily reconciliation needs one"
        raise Problem(422, "The entity has no business calendar", detail, kind="validation-failed")
    every = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    missing = [d for d in every if d not in found.days]
    if missing:
        detail = f"{found.calendar_code} has no days for {missing[0].isoformat()} to {missing[-1].isoformat()}"
        raise Problem(422, "The calendar doesn't cover the period", detail, kind="validation-failed")
    return Calendar(found.calendar_code, found.version, tuple(d for d in every if found.days[d]))


def make(tx: Connection, key_: Mapping[str, Any], days: Sequence[date]) -> None:
    """A new daily reconciliation's days, open, one per business day."""
    if days:
        tx.execute(_MAKE, [dict(key_) | {"d": d} for d in days])


# ---------------------------------------------------------------------------------------------- reading


def _key(row: RowMapping) -> dict[str, Any]:
    return {"e": row["entity_id"], "p": row["period"], "r": row["profile_id"]}


def counts(tx: Connection, row: RowMapping) -> tuple[int, int]:
    """How many days the reconciliation has, and how many are still open."""
    if row["frequency"] != DAILY:
        return 0, 0
    found = tx.execute(_COUNTS, _key(row)).one()
    return int(found.total), int(found.open)


def _utc_day(at: datetime) -> date:
    return at.astimezone(UTC).date()


def reached(day: date, read_at: datetime | None) -> bool:
    """Whether a read made at ``read_at`` saw the whole day: it began after the day ended."""
    return read_at is not None and day < _utc_day(read_at)


def day_json(d: RowMapping) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in DAY_FIELDS:
        v = d[k]
        out[k] = v.isoformat() if isinstance(v, date | datetime) else v
    gl, supporting = d["gl_minor"], d["supporting_minor"]
    return out | {
        "difference_minor": None if gl is None or supporting is None else gl - supporting,
        "reached": reached(d["day"], d["gl_read_at"]),
    }


def of(tx: Connection, row: RowMapping) -> list[dict[str, Any]]:
    """The reconciliation's days, the first first (none unless it is daily)."""
    if row["frequency"] != DAILY:
        return []
    return [day_json(d) for d in tx.execute(_DAYS, _key(row)).mappings()]


# ---------------------------------------------------------------------------------------------- recording


@dataclass(frozen=True)
class DaysRead:
    """What a refresh read for the days of one daily reconciliation: the month's closing balance and activity for its
    accounts, what the ledger's detail dates in the period, and its match set's items open each day (if it has one)."""

    started: datetime
    accounts: tuple[str, ...]
    closing_minor: int
    activity_minor: int
    dated: Dated | None
    matching: MatchingDays | None
    oldest_open: date | None


def _gl(read: DaysRead, days: Sequence[date]) -> tuple[list[int] | None, str | None]:
    """Each day's GL balance, or why the read can't give them."""
    if read.dated is None:
        return None, "the ledger's detail wasn't read"
    detail_total = sum(read.dated.total(a) for a in read.accounts)
    if detail_total != read.activity_minor:
        why = (
            f"the ledger's lines for {', '.join(read.accounts)} move {detail_total} in the period and its GL "
            f"{read.activity_minor}: a journaling run may be writing; refresh again once it has finished"
        )
        return None, why
    return day_end_balances(read.closing_minor, read.dated.days_of(read.accounts), days), None


def _rule(
    row: RowMapping, day: date, *, gl: int, supporting: int, latest: Mapping[str, Any] | None, oldest: date | None
) -> tuple[bool, dict[str, Any]]:
    """The matched rule on one day, by the contract's auto_certifies, at the day's end."""
    allows, allowed_from = allowance(gl, row["tolerance_minor"], row["tolerance_bps"])
    young = oldest if oldest is not None and oldest <= day else None
    matching = (
        None
        if latest is None
        else {
            "run_id": str(latest["run_id"]),
            "after_period_end": _utc_day(latest["settled_at"]) > day,
            "oldest_open_days": None if young is None else age_days(young, day),
            "stale_after_days": row["stale_after_days"] or STALE_AFTER_DAYS,
            "ended": "the day",
        }
    )
    ok, evidence = auto_certifies(
        "matched",
        gl_minor=gl,
        supporting_minor=supporting,
        unexplained_minor=gl - supporting,
        tolerance_minor=allows,
        activity_minor=0,
        lines=0,
        previous=None,
        matching=matching,
    )
    extra = {
        "day": day.isoformat(),
        "allowance_minor": allows,
        "allowance_from": allowed_from,
        "run_settled_at": None if latest is None else latest["settled_at"].isoformat(),
        "oldest_open_on": None if young is None else young.isoformat(),
    }
    return ok, evidence | extra


def record(tx: Connection, row: RowMapping, read: DaysRead) -> dict[str, Any]:
    """Record a refresh's read on a daily reconciliation's days (its row as just recorded): their GL balances when the
    read ties, a match set's supporting balances, a done day that moved opened again, and the matched rule tried on
    each open day the read reached. What happened, for the refresh's history."""
    days = list(tx.execute(_DAYS_LOCKED, _key(row)).mappings())
    on = [d["day"] for d in days]
    gl_each, why = _gl(read, on)
    support = row["matching_support"] if row["supporting_source"] == "match_set" else None
    each: list[tuple[int, int]] | None = None
    latest: Mapping[str, Any] | None = None
    if support is not None and read.matching is not None and read.matching.version is not None:
        run = tx.execute(_LATEST_RUN, {"ms": support["match_set_id"], "e": row["entity_id"]}).mappings().first()
        latest = None if run is None else dict(run)
        if latest is not None:  # as the month's: no supporting balance before the match set has run in the entity
            each = read.matching.each_day(row["currency"], on)
    rule = row["auto_rule"] == "matched" and support is not None
    out: dict[str, Any] = {"days": len(days), "gl": "read" if why is None else why, "moved": 0, "certified": 0}
    for i, d in enumerate(days):
        gl, read_at = (d["gl_minor"], d["gl_read_at"]) if gl_each is None else (gl_each[i], read.started)
        supporting, note, matching_read = d["supporting_minor"], d["supporting_note"], d["matching_read"]
        if each is not None and support is not None:
            n, total = each[i]
            supporting = -total if support.get("negate") else total
            note = f"match set {support['match_set_id']}, side {support['side']}: {n} items open at the day's end"
            matching_read = {
                "version": read.matching.version if read.matching else None,
                "open_items": n,
                "open_minor": total,
                "latest_run_id": None if latest is None else str(latest["run_id"]),
            }
        status, explained, certified, evidence = d["status"], d["explanation"], d["certified_at"], d["evidence"]
        explained_by, explained_at = d["explained_by"], d["explained_at"]
        moved = gl != d["gl_minor"] or supporting != d["supporting_minor"]
        if status != "open" and moved:
            status, explained, explained_by, explained_at, certified, evidence = ("open", None, None, None, None, None)
            out["moved"] += 1
        if status == "open":  # the rule's say on this read, or none: never an earlier read's
            evidence = None
            if rule and gl is not None and supporting is not None and reached(d["day"], read_at):
                ok, evidence = _rule(
                    row, d["day"], gl=gl, supporting=supporting, latest=latest, oldest=read.oldest_open
                )
                if ok:
                    status, certified = "certified", read.started
                    out["certified"] += 1
        tx.execute(
            _RECORD,
            _key(row)
            | {
                "d": d["day"],
                "gl": gl,
                "at": read_at,
                "s": supporting,
                "n": note,
                "m": None if matching_read is None else json.dumps(matching_read, default=str),
                "status": status,
                "x": explained,
                "xby": explained_by,
                "xat": explained_at,
                "cat": certified,
                "ev": None if evidence is None else json.dumps(evidence, default=str),
            },
        )
    _, still_open = counts(tx, row)
    return out | {"open": still_open}


def explain(
    tx: Connection, row: RowMapping, day: date, *, by: str, explanation: str, supporting_minor: int | None
) -> tuple[RowMapping, RowMapping]:
    """Its preparer explains one open day of an open daily reconciliation (checked by the caller): a bank day with
    the statement's balance, a match set's with what its items give. The day as it was, and as it now is."""
    if row["frequency"] != DAILY:
        raise Problem(409, "The reconciliation isn't daily", f"{row['profile_id']} has no days", kind="conflict")
    found = tx.execute(_DAY_LOCKED, _key(row) | {"d": day}).mappings().first()
    if found is None:
        detail = f"{day.isoformat()} isn't a business day of {row['profile_id']}'s {row['period']}"
        raise Problem(404, "Not found", detail, kind="not-found")
    if found["status"] == "certified":
        raise Problem(409, "The day is certified by its rule", "a certified day needs no explanation", kind="conflict")
    if not reached(day, found["gl_read_at"]):
        why = "refresh once the day has ended: a day is explained on balances read after it"
        raise Problem(409, "The day's balances weren't read after it ended", why, kind="conflict")
    entered = row["supporting_source"] == "entered"
    if entered and supporting_minor is None:
        why = "a bank day is explained with the statement's closing balance for the day"
        raise Problem(422, "Give the statement's balance", why, kind="validation-failed")
    if not entered and supporting_minor is not None:
        why = "the match set gives the day's supporting balance: refresh to read it"
        raise Problem(422, "The supporting balance is read", why, kind="validation-failed")
    if not entered and found["supporting_minor"] is None:
        why = "refresh once the match set has a run in the entity"
        raise Problem(409, "The day has no supporting balance yet", why, kind="conflict")
    supporting = supporting_minor if entered else found["supporting_minor"]
    note = "the statement's closing balance for the day" if entered else found["supporting_note"]
    tx.execute(_EXPLAINED, _key(row) | {"d": day, "x": explanation, "by": by, "s": supporting, "n": note})
    now = tx.execute(_DAY_LOCKED, _key(row) | {"d": day}).mappings().one()
    return found, now


def supports_of(daily: Sequence[Mapping[Any, Any]]) -> dict[tuple[str, str], Mapping[str, Any]]:
    """The match sets (and sides) the daily reconciliations read their days' supporting balances from."""
    return {key(r["matching_support"]): r["matching_support"] for r in daily if r["matching_support"] is not None}
