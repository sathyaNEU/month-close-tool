"""A match set's results through the read path (Stage 15b): its items, its groups, a group's members and an item's
moves, for one entity at a time, from the tables the matching runs write.

Each query reads one table, scoped to the caller's entity by the query engine, so the results show only what the
caller may read. The read path gives dates as ISO strings and timestamps as microseconds since the epoch; these
functions turn the timestamps into ISO 8601 for the API.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final, Literal

from close_app.context import AppContext
from close_app.errors import Problem
from close_app.identity import Principal
from close_app.readpath import run_query
from close_contracts.query import Aggregate, Eq, Filter, In, Prefix, QuerySpec, Range, Row, Sort
from close_contracts.queryable import MATCH_GROUP_ITEMS, MATCH_GROUPS, MATCH_ITEM_STATE_LOG, MATCH_ITEMS

ITEM_STATUSES: Final = ("open", "matched", "suggested", "in_transit", "held", "voided")  # held: 15b-2
GROUP_STATUSES: Final = ("active", "pending", "confirmed", "rejected", "superseded", "unmatched", "broken")
ITEM_COLUMNS: Final = tuple(c.name for c in MATCH_ITEMS.columns)
GROUP_COLUMNS: Final = tuple(c.name for c in MATCH_GROUPS.columns)
MEMBER_COLUMNS: Final = tuple(c.name for c in MATCH_GROUP_ITEMS.columns)
MOVE_COLUMNS: Final = tuple(c.name for c in MATCH_ITEM_STATE_LOG.columns)
TIMESTAMPS: Final = frozenset({"updated_at", "created_at", "at"})
ItemSort = Literal["transaction_date", "amount_minor", "updated_at"]
EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)


def iso(micros: int | None) -> str | None:
    """A timestamp the read path gives as microseconds since the epoch, in ISO 8601 (UTC)."""
    return None if micros is None else (EPOCH + timedelta(microseconds=micros)).isoformat()


def _shown(row: Row) -> dict[str, Any]:
    return {k: iso(v) if k in TIMESTAMPS and isinstance(v, int) else v for k, v in row.items()}


@dataclass(frozen=True)
class ItemFilter:
    """Which of a match set's items to list: every condition given must hold."""

    statuses: Sequence[str] = ()
    role: str | None = None
    currency: str | None = None
    from_date: date | None = None  # transaction date, inclusive
    to_date: date | None = None  # transaction date, inclusive
    min_amount: int | None = None  # minor units, inclusive
    max_amount: int | None = None  # minor units, inclusive
    reference: str | None = None  # the reference starts with it

    def filters(self, match_set_id: str) -> tuple[Filter, ...]:
        out: list[Filter] = [Eq("match_set_id", match_set_id)]
        if self.statuses:
            out.append(In("status", tuple(sorted(set(self.statuses)))))
        if self.role is not None:
            out.append(Eq("role", self.role))
        if self.currency is not None:
            out.append(Eq("currency", self.currency))
        if self.from_date is not None or self.to_date is not None:
            high = None if self.to_date is None else (self.to_date + timedelta(days=1)).isoformat()
            out.append(Range("transaction_date", None if self.from_date is None else self.from_date.isoformat(), high))
        if self.min_amount is not None or self.max_amount is not None:
            out.append(Range("amount_minor", self.min_amount, None if self.max_amount is None else self.max_amount + 1))
        if self.reference:
            out.append(Prefix("reference", self.reference))
        return tuple(out)


@dataclass(frozen=True)
class Page:
    rows: list[dict[str, Any]]
    next_cursor: str | None
    version: int | None


def items(
    ctx: AppContext,
    p: Principal,
    entity_id: str,
    match_set_id: str,
    which: ItemFilter,
    *,
    sort: ItemSort = "transaction_date",
    descending: bool = False,
    page_size: int = 100,
    cursor: str | None = None,
) -> tuple[Page, list[dict[str, Any]] | None]:
    """A page of the match set's items in the entity, and, with the first page, what the filter finds in all: its items
    and their total, by currency."""
    filters = which.filters(match_set_id)
    order = (Sort(sort, descending), Sort("match_set_id"), Sort("item_id"))
    page = run_query(
        ctx, QuerySpec(MATCH_ITEMS.key, ITEM_COLUMNS, filters, order, limit=page_size), p, [entity_id], cursor
    )
    totals = None
    if cursor is None:
        grouped = QuerySpec(
            MATCH_ITEMS.key,
            filters=filters,
            group_by=("currency",),
            aggregates=(Aggregate("count", "items"), Aggregate("sum", "amount_minor", "amount_minor")),
            limit=1000,
        )
        totals = [
            {"currency": r["currency"], "items": int(r["items"] or 0), "amount_minor": int(r["amount_minor"] or 0)}
            for r in run_query(ctx, grouped, p, [entity_id]).rows
        ]
    return Page([_shown(r) for r in page.rows], page.next_cursor, page.version), totals


def groups(
    ctx: AppContext,
    p: Principal,
    entity_id: str,
    match_set_id: str,
    statuses: Sequence[str] = (),
    *,
    page_size: int = 100,
    cursor: str | None = None,
) -> Page:
    """A page of the match set's groups in the entity, the latest changed first."""
    filters: list[Filter] = [Eq("match_set_id", match_set_id)]
    if statuses:
        filters.append(In("status", tuple(sorted(set(statuses)))))
    order = (Sort("updated_at", descending=True), Sort("match_set_id"), Sort("group_id"))
    spec = QuerySpec(MATCH_GROUPS.key, GROUP_COLUMNS, tuple(filters), order, limit=page_size)
    page = run_query(ctx, spec, p, [entity_id], cursor)
    return Page([_shown(r) for r in page.rows], page.next_cursor, page.version)


def _all(ctx: AppContext, p: Principal, entity_id: str, spec: QuerySpec) -> list[Row]:
    """Every row of ``spec``, a page at a time (for what is small by nature: a group's members, an item's moves)."""
    found: list[Row] = []
    cursor = None
    while True:
        page = run_query(ctx, spec, p, [entity_id], cursor)
        found.extend(page.rows)
        cursor = page.next_cursor
        if cursor is None or len(found) >= 2000:
            return found


def group(ctx: AppContext, p: Principal, entity_id: str, match_set_id: str, group_id: str) -> dict[str, Any]:
    """A group and its members as they were matched, each with what its item is now."""
    key = (Eq("match_set_id", match_set_id), Eq("group_id", group_id))
    one = QuerySpec(MATCH_GROUPS.key, GROUP_COLUMNS, key, (Sort("match_set_id"), Sort("group_id")), limit=1)
    found = run_query(ctx, one, p, [entity_id]).rows
    if not found:
        raise Problem(404, "No such group", f"{group_id} isn't a group of {match_set_id} in {entity_id}")
    members = _all(
        ctx,
        p,
        entity_id,
        QuerySpec(
            MATCH_GROUP_ITEMS.key,
            MEMBER_COLUMNS,
            key,
            (Sort("role"), Sort("match_set_id"), Sort("group_id"), Sort("item_id")),
            limit=500,
        ),
    )
    now = items_by_id(ctx, p, entity_id, match_set_id, [str(m["item_id"]) for m in members])
    return {
        "group": _shown(found[0]),
        "members": [{**_shown(m), "item": now.get(str(m["item_id"]))} for m in members],
    }


def members_of(
    ctx: AppContext, p: Principal, entity_id: str, match_set_id: str, group_ids: Sequence[str]
) -> list[dict[str, Any]]:
    """The members of some groups (Stage 15d: worked in bulk), each with its item's version now, for a command that
    names them as a person sees them: by group, then side and item."""
    out: list[dict[str, Any]] = []
    ids = sorted(set(group_ids))
    for start in range(0, len(ids), 200):
        chunk = tuple(ids[start : start + 200])
        key = (Eq("match_set_id", match_set_id), In("group_id", chunk))
        order = (Sort("match_set_id"), Sort("group_id"), Sort("item_id"))  # the unique key: pages hold
        out += [_shown(m) for m in _all(ctx, p, entity_id, QuerySpec(MATCH_GROUP_ITEMS.key, MEMBER_COLUMNS, key, order,
                                                                       limit=500))]  # fmt: skip
    now = items_by_id(ctx, p, entity_id, match_set_id, [str(m["item_id"]) for m in out])
    out.sort(key=lambda m: (str(m["group_id"]), str(m["role"]), str(m["item_id"])))
    return [
        {
            "group_id": m["group_id"],
            "item_id": m["item_id"],
            "role": m["role"],
            "item_version": int((now.get(str(m["item_id"])) or m)["item_version"]),
        }
        for m in out
    ]


def items_by_id(
    ctx: AppContext, p: Principal, entity_id: str, match_set_id: str, item_ids: Sequence[str]
) -> Mapping[str, dict[str, Any]]:
    """The items' current rows, by id, read a few hundred at a time (the read path's limit on ``In``)."""
    out: dict[str, dict[str, Any]] = {}
    ids = sorted(set(item_ids))
    for start in range(0, len(ids), 200):
        chunk = tuple(ids[start : start + 200])
        spec = QuerySpec(
            MATCH_ITEMS.key,
            ITEM_COLUMNS,
            (Eq("match_set_id", match_set_id), In("item_id", chunk)),
            (Sort("match_set_id"), Sort("item_id")),
            limit=len(chunk),
        )
        out.update({str(r["item_id"]): _shown(r) for r in run_query(ctx, spec, p, [entity_id]).rows})
    return out


def history(ctx: AppContext, p: Principal, entity_id: str, match_set_id: str, item_id: str) -> dict[str, Any]:
    """An item as it is, and every move the match set's runs made it, in the order they made them."""
    now = items_by_id(ctx, p, entity_id, match_set_id, [item_id]).get(item_id)
    if now is None:
        raise Problem(404, "No such item", f"{item_id} isn't an item of {match_set_id} in {entity_id}")
    moves = _all(
        ctx,
        p,
        entity_id,
        QuerySpec(
            MATCH_ITEM_STATE_LOG.key,
            MOVE_COLUMNS,
            (Eq("match_set_id", match_set_id), Eq("item_id", item_id)),
            (Sort("at"), Sort("match_set_id"), Sort("item_id"), Sort("run_id"), Sort("seq")),
            limit=500,
        ),
    )
    return {"item": now, "moves": [_shown(m) for m in moves]}
