"""One matching run, continued from what earlier runs left: the matching stand-in's plan (Stage 15a, ADR-0031).

The reference matcher (:mod:`close_engine.reference.matcher`) decides a match set's groups from an empty state. A run
of the stand-in continues from the match set's current state in ``match.items``: this module works out, for one match
set and one entity, what changes and the rows the run writes. The job (:mod:`close_engine.jobs.match_reference`) reads
the inputs at versions pinned for the run and writes the rows. This module reads and writes no table, so its tests run
without Spark.

- **Members.** The landing rows of the bound data sources are normalized (:mod:`close_engine.reference.items`), and
  the match set's scopes decide which of the entity's items are members. A row a data source rejects, two different
  rows under one identity, and an item in the scope of two roles refuse the run.
- **Held items.** An item already matched keeps its state. Every other member (new, open, in transit or in a pending
  suggestion) is in the run's pool, and the pool runs through the reference matcher's waterfall, with the run's date as
  ``as_of`` for the timing rules. So a suggestion nobody has confirmed never decides an automatic match: an automatic
  rule may take its items, which supersedes it. A suggestion the run makes again (the same rule and items) keeps its
  group; one it doesn't make again is superseded, and its items take what the run decided.
- **Corrections** (the roadmap's matching state rules). A member whose landing row changed since its latest version
  gets the next version. If the match set held it, its group becomes ``broken`` and the group's other members reopen;
  the item itself reopens with its new content and joins the pool. A member gone from its source (the row deleted, or
  no longer kept by the source's filter) gets a void version and becomes ``voided``; one that left the match set's
  scope becomes ``voided`` too, without a void version, since other match sets may still use it. An item that moved
  to another entity refuses the run: each entity's items have a writer of their own.
- **Orphans.** A live group that no item points at was written by a run that ended before committing its items, and
  that was never completed. The next run of its entity supersedes it, with the reason ``incomplete_run``.
- **Rows.** Item versions, group members, groups, timing classifications, the state log and the items, each keyed on
  deterministic ids, and only what changes: a rerun of the same inputs writes nothing.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Final

from close_contracts.binding import bind
from close_contracts.config.data_source import DataSource
from close_contracts.config.match_set import STAND_IN_RULE_KINDS, MatchSet
from close_contracts.dsl import DslEvalError
from close_contracts.dsl.typecheck import DslTypeError
from close_contracts.table_schemas import ITEM_FIELD_NAMES
from close_engine.reference.conditions import Calendars
from close_engine.reference.items import IdentityConflictError, Item, normalize, unique_by_identity
from close_engine.reference.matcher import Group, Result, members_of, run
from close_engine.reference.runner import digest

HELD: Final = frozenset({"matched"})  # an item in a live group keeps it; suggestions are worked out again
LIVE: Final = frozenset({"active", "pending", "confirmed"})  # groups items point at
SUPPORTED: Final = STAND_IN_RULE_KINDS
NO_CURRENCY: Final = "XXX"  # ISO 4217's code for no currency: a group across currencies
REASON: Final = {"matched": "auto_rule", "suggested": "suggested", "in_transit": "in_transit"}
SHOWN: Final = (*ITEM_FIELD_NAMES, "source_key")  # Stage 15b: an item row carries its version's fields
OPENED: Final = {None: "first_seen", "in_transit": "transit_lapsed", "suggested": "suggestion_withdrawn"}


class RefusedError(Exception):
    """A run that must not write: its configuration or inputs can't be run as they are."""


@dataclass(frozen=True)
class SourceRows:
    """One bound data source and its landing table's rows (every entity's), read at the Delta version given."""

    source: DataSource
    rows: Sequence[Mapping[str, Any]]
    version: int


@dataclass(frozen=True)
class State:
    """What earlier runs left for the match set, read at the run's pinned versions."""

    items: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # match.items of the match set, by item
    versions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # each item's latest item_versions row
    groups: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # the match set's live groups, by id
    members: Mapping[str, Sequence[str]] = field(default_factory=dict)  # those groups' item ids (group_items)
    timing: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # each item's latest timing classification


@dataclass
class Plan:
    """What one run writes, table by table, in the order the job commits them, and its totals."""

    item_versions: list[dict[str, Any]] = field(default_factory=list)
    group_items: list[dict[str, Any]] = field(default_factory=list)
    groups: list[dict[str, Any]] = field(default_factory=list)
    timing: list[dict[str, Any]] = field(default_factory=list)
    state_log: list[dict[str, Any]] = field(default_factory=list)
    items: list[dict[str, Any]] = field(default_factory=list)
    totals: dict[str, Any] = field(default_factory=dict)
    result: Result | None = None


def row_hash(row: Mapping[str, Any]) -> str:
    """The SHA-256 of a landing row: its values as JSON text, keys sorted (dates, decimals and times as strings)."""
    return hashlib.sha256(json.dumps(dict(row), sort_keys=True, default=str).encode()).hexdigest()


def restricted(match_set: MatchSet, entity_id: str) -> MatchSet:
    """The match set for one entity: refused when it spans entities by design, doesn't cover the entity, or has a rule
    the reference matcher can't run."""
    if match_set.kind == "intercompany":
        raise RefusedError(f"{match_set.match_set_id} matches across entities: the stand-in runs one entity at a time")
    if entity_id not in match_set.entity_ids:
        raise RefusedError(f"{match_set.match_set_id} doesn't cover {entity_id}")
    unsupported = sorted({str(r.kind) for r in match_set.pass_rules} - {str(k) for k in SUPPORTED})
    fx = [r.rule_id for r in match_set.pass_rules for c in r.conditions if getattr(c, "mode", "") == "fx_converted"]
    if unsupported or fx:
        raise RefusedError(
            f"{match_set.match_set_id} has rules the reference matcher can't run: kinds {unsupported}, "
            f"FX-converted currency in {fx}"
        )
    return match_set.model_copy(update={"entity_ids": (entity_id,)})


@dataclass(frozen=True)
class _Sources:
    items: dict[str, list[Item]]  # by data source: every item the source keeps, any entity
    hashes: dict[str, str]  # item id -> its landing row's hash
    tables: dict[str, tuple[str, int]]  # data source -> (landing table, Delta version read)


def _normalized(sources: Sequence[SourceRows], calendars: Calendars) -> _Sources:
    items: dict[str, list[Item]] = {}
    hashes: dict[str, str] = {}
    tables: dict[str, tuple[str, int]] = {}
    for s in sources:
        sid = s.source.source_id
        if sid in items:
            continue  # a source bound to two roles is read once
        try:
            normalized = normalize(bind(s.source), s.rows, calendars)
            raw = dict(unique_by_identity(s.rows, s.source.identity_key, s.source.landing_table))
        except (IdentityConflictError, DslTypeError, DslEvalError) as exc:
            raise RefusedError(f"{sid}: {exc}") from None
        if normalized.rejected:
            first = normalized.rejected[:3]
            raise RefusedError(f"{sid} rejected {len(normalized.rejected)} rows (first: {first})")
        items[sid] = normalized.items
        hashes.update((i.item_id, row_hash(raw[i.source_key])) for i in normalized.items)
        tables[sid] = (s.source.landing_table, s.version)
    return _Sources(items, hashes, tables)


def _version_row(
    item: Item, version: int, table: tuple[str, int], hashed: str, *, void: bool, run_id: str, at: datetime
) -> dict[str, Any]:
    return {
        "data_source_id": item.source_id,
        "item_id": item.item_id,
        "item_version": version,
        **{name: item.fields.get(name) for name in ITEM_FIELD_NAMES},
        "source_table": table[0],
        "source_version": table[1],
        "source_key": item.source_key,
        "row_hash": hashed,
        "is_void": void,
        "run_id": run_id,
        "created_at": at,
    }


def _void_row(latest: Mapping[str, Any], run_id: str, at: datetime) -> dict[str, Any]:
    """The next version of an item whose source row is gone: its last content, marked void."""
    return {
        **{k: latest[k] for k in ("data_source_id", "item_id", *ITEM_FIELD_NAMES, "source_table", "source_version")},
        "item_version": int(latest["item_version"]) + 1,
        "source_key": latest["source_key"],
        "row_hash": latest["row_hash"],
        "is_void": True,
        "run_id": run_id,
        "created_at": at,
    }


def _amounts(group: Group, result: Result, match_set: MatchSet) -> tuple[str, int]:
    """A group's currency and difference: the absolute net of its rule's left side less its right side's, when every
    member has one currency; otherwise no currency and no difference (each side shows its own)."""
    rule = next(r for r in match_set.pass_rules if r.rule_id == group.rule_id)
    left, right = rule.sides[0].value, rule.sides[-1].value
    members = [result.members[i] for i in group.item_ids]
    currencies = {m.row[f"{m.role}.currency"] for m in members}
    if len(currencies) != 1:
        return NO_CURRENCY, 0
    sums = Counter[str]()
    for m in members:
        sums[m.role] += int(m.row[f"{m.role}.amount_minor"])
    return currencies.pop(), abs(sums[left]) - abs(sums[right])


class _Log:
    """The state log's rows, numbered per item in the order the run moved it."""

    def __init__(self, match_set_id: str, entity_id: str, run_id: str, at: datetime) -> None:
        self.ms, self.entity_id, self.run_id, self.at = match_set_id, entity_id, run_id, at
        self.rows: list[dict[str, Any]] = []
        self.seq: Counter[str] = Counter()

    def move(self, item_id: str, before: str | None, after: str, group_id: str | None, reason: str) -> None:
        self.seq[item_id] += 1
        self.rows.append(
            {
                "match_set_id": self.ms,
                "item_id": item_id,
                "run_id": self.run_id,
                "seq": self.seq[item_id],
                "from_status": before,
                "to_status": after,
                "group_id": group_id,
                "reason": reason,
                "at": self.at,
                "entity_id": self.entity_id,
            }
        )


def _entity_of(state: State, item_id: str) -> str | None:
    found = state.versions.get(item_id)
    return None if found is None else str(found["entity_id"])


def _held_group(row: Mapping[str, Any]) -> str | None:
    if row["status"] == "matched":
        return row["group_id"]  # type: ignore[no-any-return]
    if row["status"] == "suggested":
        return row["suggestion_group_id"]  # type: ignore[no-any-return]
    return None


def plan_run(
    match_set: MatchSet,
    entity_id: str,
    sources: Sequence[SourceRows],
    state: State,
    *,
    run_id: str,
    at: datetime,
    as_of: date,
    calendars: Calendars,
) -> Plan:
    """Continue the match set's matching for ``entity_id`` from ``state`` over the sources' current rows."""
    restricted_set = restricted(match_set, entity_id)
    found = _normalized(sources, calendars)
    planner = _Run(restricted_set, entity_id, found, state, run_id=run_id, at=at, calendars=calendars)
    planner.versions()
    planner.corrections()
    planner.match(as_of)
    planner.finals()
    planner.groups()
    planner.timing()
    return planner.finish()


class _Run:
    """One run's plan, worked out phase by phase."""

    def __init__(
        self,
        match_set: MatchSet,
        entity_id: str,
        found: _Sources,
        state: State,
        *,
        run_id: str,
        at: datetime,
        calendars: Calendars,
    ) -> None:
        self.match_set, self.entity_id, self.found, self.state = match_set, entity_id, found, state
        self.run_id, self.at, self.calendars = run_id, at, calendars
        self.ms = match_set.match_set_id
        self.everywhere = {i.item_id: i for items in found.items.values() for i in items}
        self.entity_items = {
            sid: [i for i in items if i.fields.get("entity_id") == entity_id] for sid, items in found.items.items()
        }
        try:
            self.members = members_of(match_set, self.entity_items, calendars)
        except (ValueError, DslEvalError) as exc:  # two roles' scopes, or one identity with two contents
            raise RefusedError(str(exc)) from None
        self.ours = {i: row for i, row in state.items.items() if self._entity(i) == entity_id or i in self.members}
        self._refuse_moves()
        self.out = Plan()
        self.log = _Log(self.ms, entity_id, run_id, at)
        self.version: dict[str, int] = {}  # each member's version after the run
        self.written: dict[str, Mapping[str, Any]] = {}  # the version rows this run writes, by item
        self.changed: set[str] = set()  # members whose content or role this match set last saw differently
        self.voiding: dict[str, str] = {}  # item -> reason, for items the match set no longer has
        self.void_version: dict[str, int] = {}  # their versions after the run
        self.broken: set[str] = set()
        self.reopened: dict[str, str] = {}  # item -> the broken group it left
        self.held: set[str] = set()
        self.pool: set[str] = set()
        self.result = Result(self.ms, run_id, {})
        self.final: dict[str, dict[str, Any]] = {}
        self.kept: dict[str, str] = {}  # this run's pending group -> the earlier suggestion it makes again
        self.superseded: list[str] = []  # earlier suggestions this run doesn't make again
        self.orphans: list[str] = []

    def _entity(self, item_id: str) -> str | None:
        found = self.state.versions.get(item_id)
        return None if found is None else str(found["entity_id"])

    def _shown(self, item_id: str) -> dict[str, Any]:
        """The fields of the item's version after the run, which its row carries for the read path (Stage 15b): the
        version this run writes, or else the latest one the match set's sources have."""
        version = self.written.get(item_id) or self.state.versions.get(item_id) or {}
        return {name: version.get(name) for name in SHOWN}

    def _refuse_moves(self) -> None:
        def moved(item_id: str) -> bool:
            if item_id in self.members:
                return self._entity(item_id) not in (None, self.entity_id)
            other = self.everywhere.get(item_id)
            return other is not None and other.fields.get("entity_id") != self.entity_id

        found = sorted(i for i, row in self.ours.items() if row["status"] != "voided" and moved(i))
        if found:
            raise RefusedError(
                f"{len(found)} items moved between entities (first: {found[0]}): each entity's items have their own "
                "writer"
            )

    def versions(self) -> None:
        """The next version for every member whose row is new or changed, and a void one for rows gone."""
        for item_id, member in sorted(self.members.items()):
            latest = self.state.versions.get(item_id)
            hashed = self.found.hashes[item_id]
            if latest is not None and latest["row_hash"] == hashed and not latest["is_void"]:
                self.version[item_id] = int(latest["item_version"])
            else:
                self.version[item_id] = 1 if latest is None else int(latest["item_version"]) + 1
                table = self.found.tables[member.source_id]
                item = self.everywhere[item_id]
                written = _version_row(
                    item, self.version[item_id], table, hashed, void=False, run_id=self.run_id, at=self.at
                )
                self.out.item_versions.append(written)
                self.written[item_id] = written
            before = self.ours.get(item_id)
            if before is not None and (
                before["item_version"] != self.version[item_id] or before["role"] != member.role
            ):
                self.changed.add(item_id)
        for item_id, row in sorted(self.ours.items()):
            if item_id in self.members or row["status"] == "voided":
                continue
            if item_id in self.everywhere:
                self.voiding[item_id] = "out_of_scope"  # still a source item, outside this match set's scopes
                continue
            self.voiding[item_id] = "source_voided"
            latest = self.state.versions.get(item_id)
            if latest is None:
                continue
            if latest["is_void"]:
                self.void_version[item_id] = int(latest["item_version"])  # another match set voided it already
            else:
                void = _void_row(latest, self.run_id, self.at)
                self.out.item_versions.append(void)
                self.written[item_id] = void
                self.void_version[item_id] = int(latest["item_version"]) + 1

    def corrections(self) -> None:
        """A held item that changed or left breaks its group, and the group's other members reopen."""
        for item_id in sorted(self.changed | set(self.voiding)):
            held_in = _held_group(self.ours[item_id])
            if held_in is not None:
                self.broken.add(held_in)
        for item_id, row in sorted(self.ours.items()):
            held_in = _held_group(row)
            if held_in is not None and held_in in self.broken:
                self.reopened[item_id] = held_in
        for item_id, group_id in sorted(self.reopened.items()):
            before = self.ours[item_id]["status"]
            if item_id in self.voiding:
                self.log.move(item_id, before, "voided", group_id, self.voiding[item_id])
            else:
                reason = "source_corrected" if item_id in self.changed else "group_broken"
                self.log.move(item_id, before, "open", group_id, reason)
        for item_id, reason in sorted(self.voiding.items()):
            if item_id not in self.reopened:
                self.log.move(item_id, self.ours[item_id]["status"], "voided", None, reason)
        for item_id in sorted(self.members):
            if item_id in self.ours and self.ours[item_id]["status"] == "voided":
                self.log.move(item_id, "voided", "open", None, "source_restored")

    def match(self, as_of: date) -> None:
        """Run the waterfall over every member not held as it was."""
        self.held = {
            i
            for i in self.members
            if i in self.ours and self.ours[i]["status"] in HELD and i not in self.changed and i not in self.reopened
        }
        self.pool = set(self.members) - self.held
        pool = {sid: [i for i in items if i.item_id in self.pool] for sid, items in self.entity_items.items()}
        try:
            self.result = run(self.match_set, pool, run_id=self.run_id, calendars=self.calendars, as_of=as_of)
        except NotImplementedError as exc:
            raise RefusedError(str(exc)) from None
        except DslEvalError as exc:
            raise RefusedError(f"a rule can't be evaluated on these items: {exc}") from None
        self.out.result = self.result

    def _suggestions(self) -> None:
        """Which of this run's suggestions an earlier run made already (the same rule and items), and which earlier
        suggestions this run doesn't make again."""
        earlier: dict[str, list[str]] = {}
        for item_id, row in self.ours.items():
            if row["status"] == "suggested" and item_id in self.pool and item_id not in self.reopened:
                earlier.setdefault(row["suggestion_group_id"], []).append(item_id)
        by_content: dict[tuple[str, tuple[str, ...]], str] = {}
        for group_id, ids in earlier.items():
            found = self.state.groups.get(group_id)
            if found is None:
                raise RefusedError(f"group {group_id} is held by items but isn't a live group of {self.ms}")
            by_content[(str(found["rule_id"]), tuple(sorted(ids)))] = group_id
        for group in self.result.groups:
            if group.status == "pending":
                again = by_content.get((group.rule_id, tuple(sorted(group.item_ids))))
                if again is not None:
                    self.kept[group.group_id] = again
        self.superseded = sorted(set(earlier) - set(self.kept.values()))

    def finals(self) -> None:
        """Each item's state after the run, the moves that got it there, and the rows of those that changed."""
        result = self.result
        self._suggestions()
        active = {i: g.group_id for g in result.groups if g.status == "active" for i in g.item_ids}
        pending = {
            i: self.kept.get(g.group_id, g.group_id) for g in result.groups if g.status == "pending" for i in g.item_ids
        }
        for item_id, member in sorted(self.members.items()):
            before = self.ours.get(item_id)
            if item_id in self.held and before is not None:
                status, group_id, suggestion = before["status"], before["group_id"], before["suggestion_group_id"]
            else:
                status, group_id, suggestion = result.status[item_id], active.get(item_id), pending.get(item_id)
                start, was_in = (None, None) if before is None else (before["status"], _held_group(before))
                if item_id in self.reopened or start == "voided":
                    start, was_in = "open", None  # its earlier moves this run left it open
                if (start, was_in) != (status, group_id or suggestion):
                    reason = OPENED[start] if status == "open" else REASON[status]
                    self.log.move(item_id, start, status, group_id or suggestion, reason)
            self.final[item_id] = {
                "data_source_id": member.source_id,
                "role": member.role,
                "item_version": self.version[item_id],
                "status": status,
                "group_id": group_id,
                "suggestion_group_id": suggestion,
                **self._shown(item_id),
            }
        for item_id in self.voiding:
            row = self.ours[item_id]
            self.final[item_id] = {
                "data_source_id": row["data_source_id"],
                "role": row["role"],
                "item_version": self.void_version.get(item_id, row["item_version"]),
                "status": "voided",
                "group_id": None,
                "suggestion_group_id": None,
                **self._shown(item_id),
            }
        compared = ("data_source_id", "role", "item_version", "status", "group_id", "suggestion_group_id", *SHOWN)
        for item_id, row in sorted(self.final.items()):
            before = self.ours.get(item_id)
            if before is not None and all(before.get(k) == row[k] for k in compared):
                continue  # unchanged: nothing to write (a row from before Stage 15b has no fields yet, so it is)
            self.out.items.append(
                {
                    "match_set_id": self.ms,
                    "item_id": item_id,
                    **row,
                    "updated_run_id": self.run_id,
                    "updated_at": self.at,
                }
            )
        self.out.state_log = sorted(self.log.rows, key=lambda r: (r["item_id"], r["seq"]))

    def groups(self) -> None:
        """This run's groups and their members, the groups it broke, and orphans of runs that never committed."""
        state = self.state
        pointed = {g for row in state.items.values() for g in (row["group_id"], row["suggestion_group_id"]) if g}
        self.orphans = sorted(
            g
            for g, row in state.groups.items()
            if row["status"] in LIVE
            and g not in pointed
            and state.members.get(g)
            and all(self._entity(i) == self.entity_id for i in state.members[g])
        )
        for group in self.result.groups:
            if group.group_id in self.kept:
                continue  # an earlier run's suggestion, made again: it stands as it is
            currency, difference = _amounts(group, self.result, self.match_set)
            for item_id in group.item_ids:
                m = self.result.members[item_id]
                self.out.group_items.append(
                    {
                        "match_set_id": self.ms,
                        "group_id": group.group_id,
                        "item_id": item_id,
                        "item_version": self.version[item_id],
                        "role": m.role,
                        "amount_minor": int(m.row[f"{m.role}.amount_minor"]),
                        "entity_id": self.entity_id,
                    }
                )
            self.out.groups.append(
                {
                    "match_set_id": self.ms,
                    "group_id": group.group_id,
                    "rule_id": group.rule_id,
                    "match_type": group.match_type,
                    "status": group.status,
                    "ambiguous": group.ambiguous,
                    "currency": currency,
                    "difference_minor": difference,
                    "reason_code": None,
                    "created_run_id": self.run_id,
                    "created_at": self.at,
                    "updated_run_id": self.run_id,
                    "updated_at": self.at,
                    "entity_id": self.entity_id,
                    "item_count": len(group.item_ids),
                }
            )
        ended = [
            ("broken", "source_corrected", sorted(self.broken)),
            ("superseded", "superseded", self.superseded),
            ("superseded", "incomplete_run", self.orphans),
        ]
        ending: set[str] = set()
        for status, reason, ids in ended:
            for group_id in ids:
                earlier = state.groups.get(group_id)
                if earlier is None:
                    raise RefusedError(f"group {group_id} is held by items but isn't a live group of {self.ms}")
                ending.add(group_id)
                self.out.groups.append(
                    {
                        **earlier,
                        **self._group_size(group_id, earlier),
                        "status": status,
                        "reason_code": reason,
                        "updated_run_id": self.run_id,
                        "updated_at": self.at,
                    }
                )
        for group_id, row in sorted(state.groups.items()):  # live groups written before Stage 15b get their fields
            members = state.members.get(group_id, ())
            if (
                group_id not in ending
                and row["status"] in LIVE
                and members
                and all(self._entity(i) == self.entity_id for i in members)
                and (row.get("entity_id") is None or row.get("item_count") is None)
            ):
                self.out.groups.append(
                    {**row, **self._group_size(group_id, row), "updated_run_id": self.run_id, "updated_at": self.at}
                )

    def _group_size(self, group_id: str, row: Mapping[str, Any]) -> dict[str, Any]:
        """A group's entity and member count (Stage 15b): the row's own, or else worked out from its members."""
        count = row.get("item_count")
        return {
            "entity_id": row.get("entity_id") or self.entity_id,
            "item_count": count if count is not None else len(self.state.members.get(group_id, ())),
        }

    def timing(self) -> None:
        """A classification whenever an in-transit item's rule or expected clear date is new."""
        for item_id in sorted(i for i, row in self.final.items() if row["status"] == "in_transit" and i in self.pool):
            rule_id, expected = self.result.timing_rule[item_id], self.result.expected_clear[item_id]
            latest = self.state.timing.get(item_id)
            if latest is not None and (latest["rule_id"], latest["expected_clear_date"]) == (rule_id, expected):
                continue
            self.out.timing.append(
                {
                    "match_set_id": self.ms,
                    "item_id": item_id,
                    "rule_id": rule_id,
                    "expected_clear_date": expected,
                    "run_id": self.run_id,
                    "classified_at": self.at,
                }
            )

    def finish(self) -> Plan:
        result, out = self.result, self.out
        decided = Counter(result.status[i] for i in self.pool)
        statuses = Counter(row["status"] for row in self.final.values())
        created = Counter(g.status for g in result.groups)
        out.totals = {
            "items": len(self.members),
            "held": len(self.held),
            "pool": len(self.pool),
            "new_items": sum(1 for r in out.item_versions if r["item_version"] == 1),
            "corrected": len(self.changed),
            "voided": len(self.voiding),
            "matched": decided.get("matched", 0),
            "suggested": decided.get("suggested", 0),
            "in_transit": decided.get("in_transit", 0),
            "open": decided.get("open", 0),
            "statuses": dict(sorted(statuses.items())),
            "groups": {
                "automatic": created.get("active", 0),
                "suggested": created.get("pending", 0) - len(self.kept),
                "kept": len(self.kept),
                "superseded": created.get("superseded", 0) + len(self.superseded),
                "broken": len(self.broken),
                "orphaned": len(self.orphans),
            },
            "by_rule": {rule: dict(sorted(metrics.items())) for rule, metrics in sorted(result.metrics.items())},
            "digest": digest(result),
            "rows": {
                "item_versions": len(out.item_versions),
                "group_items": len(out.group_items),
                "groups": len(out.groups),
                "timing": len(out.timing),
                "state_log": len(out.state_log),
                "items": len(out.items),
            },
        }
        return out
