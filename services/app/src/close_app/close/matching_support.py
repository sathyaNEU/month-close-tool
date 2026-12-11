"""A reconciliation's supporting balance from a match set (Stage 15e-3, ADR-0039): the items of the profile's side that
were open at the period's end, in the reconciliation's entity, read through the read path.

- **Open at the period's end:** dated on or before it, and either still unmatched (open, suggested, in transit or
  held) or matched by a match that cleared after it: ``cleared_on``, the latest transaction date among a match's
  members, which every run writes since V015. A voided item is no one's. An item matched before V015 has no clearing
  date until its match set's next run, and counts as cleared meanwhile.
- **One moment:** the still-open items and those cleared since are read by currency at the version of
  ``match.items`` the first read pins, and the reconciliation's list of them is read again at that version, a page at
  a time, so what the list shows is what the balance counted.
- **The oldest still open** (Stage 17a): the transaction date of the oldest item still unmatched, in any currency, at
  the same version: what the matched auto-certification rule checks against the profile's ``stale_after_days``.
- **Each day's end** (Stage 17d-3, :func:`read_days`): what was open at each business day's end of the period, from
  five grouped reads at the month's read's version: the items open the day before the period started (its two
  sections), the still-unmatched and the matched items dated in the period by day, and the matched items by the day
  they cleared in it. An item is open from its transaction date until its match cleared, never before, so these sum
  exactly (:func:`close_contracts.config.reconciliation.open_each_day`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Final, Literal

from close_app.context import AppContext
from close_app.identity import Principal
from close_app.readpath import run_query
from close_contracts.config.reconciliation import open_each_day
from close_contracts.query import Aggregate, Eq, Filter, In, QuerySpec, Range, Sort
from close_contracts.queryable import MATCH_ITEMS
from close_platform.query import Page

OPEN: Final = ("held", "in_transit", "open", "suggested")
Section = Literal["open", "cleared"]
SECTIONS: Final[tuple[Section, ...]] = ("open", "cleared")
LISTED: Final = (
    "match_set_id", "item_id", "role", "status", "transaction_date", "value_date", "currency", "amount_minor",
    "reference", "reference_2", "description", "group_id", "cleared_on",
)  # fmt: skip
PAGE: Final = 100


@dataclass(frozen=True)
class MatchingRead:
    """What one read of a match set's side found open at a period's end, by currency: (items, total in minor units)."""

    version: int | None
    open: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    cleared: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    oldest_open: date | None = None  # Stage 17a: the oldest item still unmatched, in any currency

    def counted(self, currency: str) -> tuple[int, int, int, int]:
        """The items still open and their total, and those cleared since and theirs, in ``currency``."""
        n_open, open_minor = self.open.get(currency, (0, 0))
        n_cleared, cleared_minor = self.cleared.get(currency, (0, 0))
        return n_open, open_minor, n_cleared, cleared_minor

    def others(self, currency: str) -> dict[str, int]:
        """How many items in other currencies were open at the period's end, which a balance in ``currency`` leaves
        out."""
        out: dict[str, int] = {}
        for found in (self.open, self.cleared):
            for c, (n, _) in found.items():
                if c != currency:
                    out[c] = out.get(c, 0) + n
        return dict(sorted(out.items()))


def key(support: Mapping[str, Any]) -> tuple[str, str]:
    return str(support["match_set_id"]), str(support["side"])


def filters(
    support: Mapping[str, Any], period_end: date, section: Section, currency: str | None = None
) -> tuple[Filter, ...]:
    """The side's items dated on or before the period's end that were open at it: still unmatched, or cleared since;
    in ``currency`` when given."""
    after = (period_end + timedelta(days=1)).isoformat()
    base: tuple[Filter, ...] = (
        Eq("match_set_id", str(support["match_set_id"])),
        Eq("role", str(support["side"])),
        Range("transaction_date", None, after),
        *(() if currency is None else (Eq("currency", currency),)),
    )
    if section == "open":
        return (*base, In("status", OPEN))
    return (*base, Eq("status", "matched"), Range("cleared_on", after, None))


def _by_currency(
    ctx: AppContext, p: Principal, entity_id: str, wanted: tuple[Filter, ...], version: int | None
) -> tuple[dict[str, tuple[int, int]], int | None]:
    spec = QuerySpec(
        MATCH_ITEMS.key,
        filters=wanted,
        group_by=("currency",),
        aggregates=(Aggregate("count", "items"), Aggregate("sum", "amount_minor", "amount_minor")),
        limit=1000,
    )
    page = run_query(ctx, spec, p, [entity_id], version=version)
    found = {str(r["currency"]): (int(r["items"] or 0), int(r["amount_minor"] or 0)) for r in page.rows}
    return found, page.version


def _oldest(ctx: AppContext, p: Principal, entity_id: str, wanted: tuple[Filter, ...], version: int) -> date | None:
    order = (Sort("transaction_date"), Sort("match_set_id"), Sort("item_id"))  # ends with the unique key
    spec = QuerySpec(MATCH_ITEMS.key, ("transaction_date", "match_set_id", "item_id"), wanted, order, limit=1)
    page = run_query(ctx, spec, p, [entity_id], version=version)
    if not page.rows:
        return None
    found = page.rows[0]["transaction_date"]
    return found if isinstance(found, date) else date.fromisoformat(str(found))


def read(ctx: AppContext, p: Principal, entity_id: str, period_end: date, support: Mapping[str, Any]) -> MatchingRead:
    """The side's items open at the period's end, by currency, at one version of ``match.items``, and the oldest still
    unmatched."""
    still = filters(support, period_end, "open")
    still_open, version = _by_currency(ctx, p, entity_id, still, None)
    if version is None:  # no matching run has written the table yet
        return MatchingRead(None)
    cleared, _ = _by_currency(ctx, p, entity_id, filters(support, period_end, "cleared"), version)
    oldest = _oldest(ctx, p, entity_id, still, version) if any(n for n, _ in still_open.values()) else None
    return MatchingRead(version, still_open, cleared, oldest)


def items(
    ctx: AppContext,
    p: Principal,
    entity_id: str,
    period_end: date,
    *,
    support: Mapping[str, Any],
    section: Section,
    currency: str,
    version: int,
    cursor: str | None = None,
) -> Page:
    """A page of the items a read counted in ``currency``, at the version it pinned: the oldest first."""
    order = (Sort("transaction_date"), Sort("match_set_id"), Sort("item_id"))
    spec = QuerySpec(MATCH_ITEMS.key, LISTED, filters(support, period_end, section, currency), order, limit=PAGE)
    return run_query(ctx, spec, p, [entity_id], cursor, version=None if cursor is not None else version)


# ---------------------------------------------------------------------------------------------- days (Stage 17d-3)

ByDay = Mapping[str, Mapping[date, tuple[int, int]]]  # currency -> day -> (items, total in minor units)


@dataclass(frozen=True)
class MatchingDays:
    """What one read found of a side's items over a period, by currency (Stage 17d-3): what was open the day before it
    started, the items dated in it by day, and those that cleared in it by day; at one version of ``match.items``."""

    version: int | None
    opening: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    dated: ByDay = field(default_factory=dict)
    cleared: ByDay = field(default_factory=dict)

    def each_day(self, currency: str, days: Sequence[date]) -> list[tuple[int, int]]:
        """The items open at each day's end in ``currency``, and their total."""
        n0, minor0 = self.opening.get(currency, (0, 0))
        dated, cleared = self.dated.get(currency, {}), self.cleared.get(currency, {})
        counts = open_each_day(n0, {d: n for d, (n, _) in dated.items()}, {d: n for d, (n, _) in cleared.items()}, days)
        totals = open_each_day(
            minor0, {d: m for d, (_, m) in dated.items()}, {d: m for d, (_, m) in cleared.items()}, days
        )
        return list(zip(counts, totals, strict=True))


def _by_day(
    ctx: AppContext, p: Principal, entity_id: str, wanted: tuple[Filter, ...], *, on: str, version: int
) -> dict[str, dict[date, tuple[int, int]]]:
    spec = QuerySpec(
        MATCH_ITEMS.key,
        filters=wanted,
        group_by=("currency", on),
        aggregates=(Aggregate("count", "items"), Aggregate("sum", "amount_minor", "amount_minor")),
        limit=1000,
    )
    out: dict[str, dict[date, tuple[int, int]]] = {}
    for r in run_query(ctx, spec, p, [entity_id], version=version).rows:
        value = r[on]
        day = value if isinstance(value, date) else date.fromisoformat(str(value))
        found = out.setdefault(str(r["currency"]), {})
        n, minor = found.get(day, (0, 0))
        found[day] = (n + int(r["items"] or 0), minor + int(r["amount_minor"] or 0))
    return out


def read_days(
    ctx: AppContext,
    p: Principal,
    entity_id: str,
    support: Mapping[str, Any],
    *,
    first_day: date,
    last_day: date,
    version: int | None,
) -> MatchingDays:
    """The side's items open at each day's end from ``first_day`` to ``last_day``, at ``version`` (the month's read's,
    so the days and the month agree); nothing when no run has written the table."""
    if version is None:
        return MatchingDays(None)
    before = first_day - timedelta(days=1)
    opening: dict[str, tuple[int, int]] = {}
    for section in SECTIONS:
        found, _ = _by_currency(ctx, p, entity_id, filters(support, before, section), version)
        for currency, (n, minor) in found.items():
            n0, minor0 = opening.get(currency, (0, 0))
            opening[currency] = (n0 + n, minor0 + minor)
    side = (Eq("match_set_id", str(support["match_set_id"])), Eq("role", str(support["side"])))
    start, after = first_day.isoformat(), (last_day + timedelta(days=1)).isoformat()
    in_period = Range("transaction_date", start, after)
    still = _by_day(ctx, p, entity_id, (*side, in_period, In("status", OPEN)), on="transaction_date", version=version)
    matched = (*side, in_period, Eq("status", "matched"), Range("cleared_on", start, None))
    dated = _by_day(ctx, p, entity_id, matched, on="transaction_date", version=version)
    for currency, days in still.items():
        mine = dated.setdefault(currency, {})
        for day, (n, minor) in days.items():
            n0, minor0 = mine.get(day, (0, 0))
            mine[day] = (n0 + n, minor0 + minor)
    cleared_in = (*side, Eq("status", "matched"), Range("cleared_on", start, after))
    cleared = _by_day(ctx, p, entity_id, cleared_in, on="cleared_on", version=version)
    return MatchingDays(version, opening, dated, cleared)
