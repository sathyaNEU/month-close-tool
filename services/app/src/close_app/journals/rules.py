"""Running journal rules (Stage 16b-2, ADR-0041).

A run is queued by a journal preparer for a period, or by a settled matching run of the match set a rule reads, and
the scheduler runs it: it has the read path. A run:

- **reads** the rule's sources, outside any transaction:
  - a match set's matched groups with a difference: two ranges of ``match.groups`` (below and above zero) at one
    version, then the day each group's match cleared from its items, by group id at one version of ``match.items``;
  - a side's items still open more than the rule's days after their date, at one version of ``match.items``;
  - or, from Postgres, a reconciliation profile's adjustment items on the period's reconciliation with no journal, or
    only a cancelled one.

  A source dated after the period's end waits for a later run. One a live journal (any not cancelled) books already is
  passed over; at most ``MAX_SOURCES`` others are taken, and the run says when more wait.
- **makes** a journal of each source in its own short transaction, as the rule's owner:
  - it takes the same turn as people's hand-offs (the advisory lock per match set and entity), or the reconciliation
    item's row, and looks again: a source a live journal books by then is passed over;
  - it books in the source's period when that takes automated entries; otherwise in the first open period after it,
    on that period's first day, as a prior-period adjustment (``original_period``);
  - it links the source, then submits the journal to be routed by the approval matrix, or approves it by the bypass
    when the rule posts directly and the matrix lets rule journals skip approval within its cap. A journal whose
    submission is refused stays a draft, and the run says why;
  - a source whose journal the checks refuse is skipped, with why; the others go on.

Each run is one audit event when it finishes; each journal is audited as any other is.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal

from sqlalchemy import Connection, RowMapping, text

from close_app import audit
from close_app.authz import Action
from close_app.errors import Problem, busy
from close_app.journals import store, workflow
from close_app.journals.notices import holders
from close_app.journals.setup import Setup, active
from close_contracts.config.journal_rules import JournalRule, MatchDifferences, MatchOpenItems
from close_contracts.fx import Rate, RateKey
from close_contracts.journals import from_rule, may_bypass
from close_contracts.query import Eq, In, QueryError, QuerySpec, Range, Sort
from close_contracts.queryable import MATCH_GROUPS, MATCH_ITEMS
from close_platform.query import Caller as ReadCaller
from close_platform.query import Page

if TYPE_CHECKING:  # the context imports matching runs, which queue rules' runs: no cycle at import time
    from close_app.context import AppContext

MAX_SOURCES: Final = 500  # journals a run makes at most; the rest wait for the next run
MAX_READ: Final = 20_000  # candidates a run reads before it stops looking, booked ones included
MAX_SKIPS: Final = 200  # skips a run records with why; it counts them all
PAGE: Final = 500
SYSTEM: Final = "system:journal-rules"
MATCHED: Final = ("active", "confirmed")  # a group's statuses once matched (pending groups are suggestions)
SourceKind = Literal["group", "item", "adjustment"]

_QUEUE: Final = text(
    "INSERT INTO journal_rule_runs (run_id, entity_id, rule_id, rule_version, period, trigger, matching_run_id, "
    "requested_by, status) VALUES (:id, :e, :r, :v, :p, :t, :m, :by, 'queued') "
    "ON CONFLICT (entity_id, rule_id, period) WHERE status = 'queued' DO NOTHING RETURNING *"
)
_QUEUED: Final = text(
    "SELECT * FROM journal_rule_runs WHERE entity_id = :e AND rule_id = :r AND period = :p AND status = 'queued'"
)
_CLAIM: Final = text(
    "UPDATE journal_rule_runs SET status = 'running', started_at = clock_timestamp() WHERE run_id = ("
    "SELECT run_id FROM journal_rule_runs WHERE status = 'queued' ORDER BY requested_at, run_id "
    "FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *"
)
_STALE: Final = text(  # a run that was running when its instance stopped
    "UPDATE journal_rule_runs SET status = 'failed', finished_at = clock_timestamp(), "
    "reason = 'the run was interrupted; queue it again' "
    "WHERE status = 'running' AND started_at < clock_timestamp() - INTERVAL '1 hour'"
)
_FINISH: Final = text(
    "UPDATE journal_rule_runs SET status = :st, finished_at = clock_timestamp(), rule_version = :v, "
    "read_versions = CAST(:versions AS jsonb), sources_read = :read, journals_made = :made, skipped = :skipped, "
    "skips = CAST(:skips AS jsonb), more_to_read = :more, reason = :why WHERE run_id = :id RETURNING *"
)
ACTIVE_RULE: Final = text(
    "SELECT * FROM config_versions WHERE kind = 'journal_rule' AND config_id = :r AND status = 'active' "
    "AND :e = ANY (entity_ids)"
)
_RULES_READING: Final = text(  # the active rules a settled matching run's match set feeds, in its entity
    "SELECT config_id, version FROM config_versions WHERE kind = 'journal_rule' AND status = 'active' "
    "AND :e = ANY (entity_ids) AND spec -> 'source' ->> 'match_set_id' = :ms ORDER BY config_id"
)
_FIRST_OPEN: Final = text("SELECT min(period) FROM accounting_periods WHERE entity_id = :e AND status = 'open'")
_OPEN_AFTER: Final = text(
    "SELECT min(period) FROM accounting_periods WHERE entity_id = :e AND period > :p AND status = 'open'"
)
_STATUS: Final = text("SELECT status FROM accounting_periods WHERE entity_id = :e AND period = :p")
_TURN: Final = text(  # the same turn as people's hand-offs of the match set's items in the entity (Stage 15e-3)
    "SELECT pg_advisory_xact_lock(hashtextextended('matching.handoff:' || :ms || ':' || :e, 0))"
)
_GROUPS_BOOKED: Final = text(
    "SELECT m.group_id FROM journal_match_groups m JOIN journals j ON j.journal_id = m.journal_id "
    "WHERE m.match_set_id = :ms AND m.group_id = ANY (:ids) AND j.status <> 'cancelled'"
)
_ITEMS_HELD: Final = text(  # an item a listed reconciling item or a journal not cancelled holds (Stage 15e-3)
    "SELECT m.match_item_id FROM reconciliation_item_matches m JOIN reconciliation_items r "
    "ON r.item_id = m.recon_item_id WHERE m.match_set_id = :ms AND m.match_item_id = ANY (:ids) "
    "AND r.removed_at IS NULL "
    "UNION SELECT m.match_item_id FROM journal_match_items m JOIN journals j ON j.journal_id = m.journal_id "
    "WHERE m.match_set_id = :ms AND m.match_item_id = ANY (:ids) AND j.status <> 'cancelled'"
)
_ADJUSTMENTS: Final = text(
    "SELECT i.item_id, i.amount_minor, i.arose_on, i.description, i.reference, r.currency, r.period "
    "FROM reconciliation_items i JOIN reconciliations r "
    "ON r.entity_id = i.entity_id AND r.period = i.period AND r.profile_id = i.profile_id "
    "LEFT JOIN journals j ON j.journal_id = i.journal_id "
    "WHERE i.entity_id = :e AND i.profile_id = :p AND i.period = :period AND i.kind = 'adjustment' "
    "AND i.removed_at IS NULL AND i.amount_minor <> 0 AND (i.journal_id IS NULL OR j.status = 'cancelled') "
    "ORDER BY i.arose_on, i.item_id LIMIT :n"
)
_ADJUSTMENT_LOCKED: Final = text(
    "SELECT i.item_id, i.journal_id, i.removed_at, j.status AS journal_status FROM reconciliation_items i "
    "LEFT JOIN journals j ON j.journal_id = i.journal_id WHERE i.item_id = :id FOR UPDATE OF i"
)
_LINK_ADJUSTMENT: Final = text("UPDATE reconciliation_items SET journal_id = :j WHERE item_id = :id")
_LINK_GROUP: Final = text(
    "INSERT INTO journal_match_groups (journal_id, match_set_id, group_id, entity_id, currency, difference_minor, "
    "created_by) VALUES (:j, :ms, :g, :e, :cur, :d, :by)"
)
_LINK_ITEM: Final = text(
    "INSERT INTO journal_match_items (journal_id, match_set_id, match_item_id, item_version, entity_id, currency, "
    "amount_minor, created_by) VALUES (:j, :ms, :item, :v, :e, :cur, :amount, :by)"
)


class RunFailed(Exception):  # noqa: N818 (a run's outcome, not a programming error)
    """Why a run read nothing it could book from: its sources couldn't be read."""


@dataclass(frozen=True)
class Source:
    """One thing a rule books: a matched group's difference, an open item, or a reconciliation's adjustment."""

    kind: SourceKind
    ref: str  # the group's, item's or reconciling item's id
    amount_minor: int  # signed: positive books a debit to the rule's amount line
    currency: str
    on: date  # its own date: the day the match cleared, the item's date, the day the adjustment arose
    reference: str  # how its journal describes it
    item_version: int | None = None
    period: str | None = None  # an adjustment's reconciliation period


@dataclass
class Read:
    sources: list[Source] = field(default_factory=list)
    versions: dict[str, int] = field(default_factory=dict)
    candidates: int = 0  # read, booked ones included
    more: bool = False  # it stopped before reading all of them


@dataclass
class Outcome:
    made: int = 0
    skipped: int = 0
    skips: list[dict[str, str]] = field(default_factory=list)

    def skip(self, source: Source, why: str) -> None:
        self.skipped += 1
        if len(self.skips) < MAX_SKIPS:
            self.skips.append({"kind": source.kind, "ref": source.ref, "why": why[:500]})


# ---------------------------------------------------------------------------------------------- queueing


def run_json(row: RowMapping) -> dict[str, Any]:
    """A run as the API answers it."""
    out = {k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in row.items()}
    for key in ("requested_at", "started_at", "finished_at"):
        out[key] = row[key].isoformat() if row[key] is not None else None
    return out


def period_end(period: str) -> date:
    year, month = int(period[:4]), int(period[5:])
    return date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)


def period_start(period: str) -> date:
    return date(int(period[:4]), int(period[5:]), 1)


def queue(
    tx: Connection,
    *,
    rule_id: str,
    rule_version: int,
    entity_id: str,
    period: str,
    requested_by: str,
    matching_run_id: str | None = None,
) -> tuple[RowMapping, bool]:
    """A run queued, or the one already waiting for the same rule, entity and period (False)."""
    params = {
        "id": uuid.uuid4(),
        "e": entity_id,
        "r": rule_id,
        "v": rule_version,
        "p": period,
        "t": "matching_run" if matching_run_id is not None else "person",
        "m": matching_run_id,
        "by": requested_by,
    }
    for _ in range(3):  # the one waiting may be claimed between the two statements: then nothing waits, try again
        made = tx.execute(_QUEUE, params).mappings().first()
        if made is not None:
            return made, True
        waiting = tx.execute(_QUEUED, {"e": entity_id, "r": rule_id, "p": period}).mappings().first()
        if waiting is not None:
            return waiting, False
    raise busy("The rule's runs are changing")


def after_matching(tx: Connection, run: RowMapping) -> int:
    """A settled matching run queues a run of each active rule that reads its match set in its entity, for the
    entity's first open period. Returns how many it queued."""
    period = tx.execute(_FIRST_OPEN, {"e": run["entity_id"]}).scalar()
    if period is None:
        return 0
    queued = 0
    for rule_id, version in tx.execute(_RULES_READING, {"e": run["entity_id"], "ms": run["match_set_id"]}):
        _, made = queue(
            tx,
            rule_id=str(rule_id),
            rule_version=int(version),
            entity_id=str(run["entity_id"]),
            period=str(period),
            requested_by=SYSTEM,
            matching_run_id=str(run["run_id"]),
        )
        queued += int(made)
    return queued


# ---------------------------------------------------------------------------------------------- reading


def _page(ctx: AppContext, spec: QuerySpec, entity_id: str, version: int | None) -> Iterator[Page]:
    """Every page of ``spec`` in the entity, the first at ``version`` (the latest when None), the rest following it."""
    if ctx.query is None:
        raise RunFailed("the read path isn't configured")
    caller = ReadCaller(SYSTEM, frozenset({entity_id}))
    cursor: str | None = None
    while True:
        try:
            page = ctx.query.run(spec, caller, cursor, version=None if cursor is not None else version)
        except QueryError as exc:
            raise RunFailed(f"the read path refused the query: {exc}") from None
        yield page
        if page.next_cursor is None:
            return
        cursor = page.next_cursor


def _groups(ctx: AppContext, source: MatchDifferences, entity_id: str, read: Read) -> None:
    base = (Eq("match_set_id", source.match_set_id), In("status", MATCHED))
    columns = ("match_set_id", "group_id", "currency", "difference_minor", "updated_at")
    found: list[Mapping[str, Any]] = []
    version: int | None = None
    for bounds in (Range("difference_minor", None, 0), Range("difference_minor", 1, None)):
        spec = QuerySpec(
            MATCH_GROUPS.key, columns, (*base, bounds), (Sort("match_set_id"), Sort("group_id")), limit=PAGE
        )
        for page in _page(ctx, spec, entity_id, version):
            version = page.version if version is None else version
            found.extend(page.rows)
            if len(found) >= MAX_READ:
                read.more = True
                break
        if read.more:
            break
    if version is None:
        return  # no matching run has written the table yet
    read.versions["match.groups"] = version
    read.candidates += len(found)
    cleared = _cleared_on(ctx, source.match_set_id, entity_id, [str(g["group_id"]) for g in found], read)
    with ctx.engine.connect() as conn:
        booked = _booked(conn, _GROUPS_BOOKED, source.match_set_id, [str(g["group_id"]) for g in found])
    for g in found:
        group_id = str(g["group_id"])
        if group_id in booked or str(g["currency"]) == "XXX":
            continue  # booked already; or a group in several currencies, which has no difference of its own
        day = cleared.get(group_id) or _day_of(g["updated_at"])
        read.sources.append(
            Source("group", group_id, int(g["difference_minor"]), str(g["currency"]), day, f"match {group_id}")
        )


def _day_of(micros: Any) -> date:
    return date(1970, 1, 1) + timedelta(microseconds=int(micros))


def _cleared_on(ctx: AppContext, ms: str, entity_id: str, group_ids: Sequence[str], read: Read) -> dict[str, date]:
    """The day each group's match cleared, as its items carry it, at one version of ``match.items``."""
    out: dict[str, date] = {}
    version = read.versions.get("match.items")
    for start in range(0, len(group_ids), 200):
        chunk = tuple(group_ids[start : start + 200])
        wanted = (Eq("match_set_id", ms), In("group_id", chunk), Eq("status", "matched"))
        spec = QuerySpec(
            MATCH_ITEMS.key,
            ("match_set_id", "item_id", "group_id", "cleared_on"),
            wanted,
            (Sort("match_set_id"), Sort("item_id")),
            limit=PAGE,
        )
        for page in _page(ctx, spec, entity_id, version):
            version = page.version if version is None else version
            for row in page.rows:
                if row["cleared_on"] is not None:
                    day = date.fromisoformat(str(row["cleared_on"]))
                    out[str(row["group_id"])] = max(out.get(str(row["group_id"]), day), day)
    if version is not None:
        read.versions["match.items"] = version
    return out


def _open_items(ctx: AppContext, source: MatchOpenItems, entity_id: str, cutoff: date, read: Read) -> None:
    """The side's items still open more than the rule's days before the period's end."""
    latest = cutoff - timedelta(days=source.older_than_days)
    wanted = (
        Eq("match_set_id", source.match_set_id),
        Eq("role", source.side),
        Eq("status", "open"),
        Range("transaction_date", None, (latest + timedelta(days=1)).isoformat()),
    )
    columns = ("match_set_id", "item_id", "item_version", "currency", "amount_minor", "transaction_date", "reference")
    spec = QuerySpec(
        MATCH_ITEMS.key, columns, wanted, (Sort("transaction_date"), Sort("match_set_id"), Sort("item_id")), limit=PAGE
    )
    found: list[Mapping[str, Any]] = []
    for page in _page(ctx, spec, entity_id, None):
        if page.version is not None:
            read.versions.setdefault("match.items", page.version)
        found.extend(page.rows)
        if len(found) >= MAX_READ:
            read.more = True
            break
    read.candidates += len(found)
    with ctx.engine.connect() as conn:
        held = _booked(conn, _ITEMS_HELD, source.match_set_id, [str(i["item_id"]) for i in found])
    for item in found:
        item_id = str(item["item_id"])
        amount = int(item["amount_minor"])
        cap = source.up_to_minor.get(str(item["currency"]))
        if item_id in held or amount == 0 or (cap is not None and abs(amount) > cap):
            continue  # held by a reconciling item or a journal; or nothing to book; or over the cap, left for a person
        read.sources.append(
            Source(
                "item", item_id, amount, str(item["currency"]), date.fromisoformat(str(item["transaction_date"])),
                str(item.get("reference") or item_id), item_version=int(item["item_version"]),
            )
        )  # fmt: skip


def _adjustments(ctx: AppContext, profile_id: str, entity_id: str, period: str, read: Read) -> None:
    with ctx.engine.connect() as conn:
        rows = conn.execute(_ADJUSTMENTS, {"e": entity_id, "p": profile_id, "period": period, "n": MAX_SOURCES + 1})
        found = list(rows.mappings())
    read.candidates += len(found)
    read.more = len(found) > MAX_SOURCES
    for row in found[:MAX_SOURCES]:
        reference = str(row["reference"] or row["description"])[:200]
        read.sources.append(
            Source(
                "adjustment", str(row["item_id"]), int(row["amount_minor"]), str(row["currency"]), row["arose_on"],
                reference, period=str(row["period"]),
            )
        )  # fmt: skip


def _booked(conn: Connection, query: Any, match_set_id: str, ids: Sequence[str]) -> set[str]:
    out: set[str] = set()
    for start in range(0, len(ids), 1000):
        found = conn.execute(query, {"ms": match_set_id, "ids": list(ids[start : start + 1000])}).scalars()
        out.update(str(x) for x in found)
    return out


def read_sources(ctx: AppContext, rule: JournalRule, entity_id: str, period: str) -> Read:
    """What the rule would book for the period, booked sources passed over, at most ``MAX_SOURCES`` of them."""
    read = Read()
    end = period_end(period)
    if isinstance(rule.source, MatchDifferences):
        _groups(ctx, rule.source, entity_id, read)
    elif isinstance(rule.source, MatchOpenItems):
        _open_items(ctx, rule.source, entity_id, end, read)
    else:
        _adjustments(ctx, rule.source.profile_id, entity_id, period, read)
    waiting = [s for s in read.sources if s.on <= end]  # dated after the period's end: a later run's
    if len(waiting) > MAX_SOURCES:
        read.more = True
    read.sources = sorted(waiting, key=lambda s: (s.on, s.ref))[:MAX_SOURCES]
    return read


# ---------------------------------------------------------------------------------------------- making


def booking(
    tx: Connection, rule: JournalRule, entity_id: str, source: Source, run_period: str
) -> tuple[date, str | None]:
    """The journal's date, and the period it belongs to when that one no longer takes entries (a prior-period
    adjustment, booked on the first day of the first open period after it)."""
    if rule.period == "first_open":
        first = tx.execute(_FIRST_OPEN, {"e": entity_id}).scalar()
        if first is None:
            raise Problem(409, "No period is open", f"{entity_id} has no open period", kind="conflict")
        return period_end(str(first)), None
    wanted = period_end(source.period or run_period) if rule.period == "reconciliation_period" else source.on
    belongs = store.period_of(wanted)
    if tx.execute(_STATUS, {"e": entity_id, "p": belongs}).scalar() in store.TAKES_AUTOMATED:
        return wanted, None
    later = tx.execute(_OPEN_AFTER, {"e": entity_id, "p": belongs}).scalar()
    if later is None:
        detail = f"{belongs} doesn't take automated entries, and no later period is open"
        raise Problem(409, "No open period to book in", detail, kind="conflict")
    return period_start(str(later)), belongs


def _take(tx: Connection, rule: JournalRule, entity_id: str, source: Source) -> str | None:
    """The source's turn, and why it can't be booked now (None: it can)."""
    if source.kind == "adjustment":
        row = tx.execute(_ADJUSTMENT_LOCKED, {"id": source.ref}).mappings().first()
        if row is None or row["removed_at"] is not None:
            return "the adjustment is no longer listed"
        if row["journal_id"] is not None and row["journal_status"] != "cancelled":
            return f"journal {row['journal_id']} books it already"
        return None
    match_set_id = rule.match_set_id
    if match_set_id is None:  # pragma: no cover - a matching source always names its match set
        raise RuntimeError("a matching source without a match set")
    tx.execute(_TURN, {"ms": match_set_id, "e": entity_id})
    query = _GROUPS_BOOKED if source.kind == "group" else _ITEMS_HELD
    if _booked(tx, query, match_set_id, [source.ref]):
        return "a journal or reconciling item holds it already"
    return None


def _link(tx: Connection, rule: JournalRule, entity_id: str, source: Source, journal: RowMapping) -> None:
    params = {"j": journal["journal_id"], "ms": rule.match_set_id, "e": entity_id, "cur": source.currency,
              "by": journal["created_by"]}  # fmt: skip
    if source.kind == "group":
        tx.execute(_LINK_GROUP, params | {"g": source.ref, "d": source.amount_minor})
    elif source.kind == "item":
        tx.execute(_LINK_ITEM, params | {"item": source.ref, "v": source.item_version, "amount": source.amount_minor})
    else:
        tx.execute(_LINK_ADJUSTMENT, {"j": journal["journal_id"], "id": source.ref})


def _rate(ctx: AppContext, setup: Setup, entity_id: str, source: Source, day: date) -> Rate | None:
    """The rate a foreign-currency journal is submitted at, looked up before its transaction; None when it is in the
    functional currency, or when no rate is published (its submission is then refused, and it stays a draft)."""
    functional = setup.entity(entity_id).functional_currency
    if source.currency == functional or ctx.rates is None:
        return None
    key = RateKey(source.currency, functional, day)
    return ctx.rates.rates([key]).get(key)


def make(
    ctx: AppContext, rule: JournalRule, *, version: int, entity_id: str, source: Source, run_period: str, actor: str
) -> str:
    """One source's journal, in its own transaction: ``made``, ``drafted: <why>`` when its submission was refused,
    or why it was skipped (raised as a Problem)."""
    with ctx.engine.connect() as conn:
        setup = active(conn)
        day, _ = booking(conn, rule, entity_id, source, run_period)
    rate = _rate(ctx, setup, entity_id, source, day)
    with ctx.engine.begin() as tx:
        setup = active(tx)
        held = _take(tx, rule, entity_id, source)
        if held is not None:
            return f"passed: {held}"
        if rule.owner not in holders(tx, entity_id, Action.JOURNAL_PREPARE):
            raise Problem(
                409, "The rule's owner can't prepare journals", f"{rule.owner} in {entity_id}", kind="conflict"
            )
        day, original = booking(tx, rule, entity_id, source, run_period)
        draft = from_rule(rule, accounting_date=day, amount_minor=source.amount_minor, currency=source.currency,
                          reference=source.reference)  # fmt: skip
        row = workflow.create(
            tx, setup, draft, created_by=rule.owner, actor=actor, request_id=None, source="rule",
            rule=(rule.rule_id, version), original_period=original,
        )  # fmt: skip
        _link(tx, rule, entity_id, source, row)
        savepoint = tx.begin_nested()
        try:
            frozen = workflow.frozen_amounts(tx, setup, row, rate)
            if rule.posting == "direct" and may_bypass("rule", frozen.debits, row["functional_currency"], setup.matrix):
                reason = f"journal rule {rule.rule_id}; the approval matrix lets it skip approval"
                row = workflow.bypass(tx, setup, row, reason, None, frozen=frozen)
                workflow.auto_reverse(tx, setup, row, None)
            else:
                at = workflow.now(tx)
                params = workflow.routed(tx, setup, row, at, frozen)
                workflow.mark_submitted(tx, row, params, actor=actor, at=at, request_id=None,
                                        conversion=frozen.conversion)  # fmt: skip
            savepoint.commit()
        except Problem as exc:
            savepoint.rollback()
            return f"drafted: {why(exc)}"
        return "made"


def why(exc: Problem) -> str:
    """A refusal as a run records it: its title, its detail, and its first issues' messages."""
    issues = [str(i.get("message", "")) for i in exc.extra.get("issues", [])[:3] if isinstance(i, dict)]
    parts = [exc.title, *([exc.detail] if exc.detail else []), *issues]
    return ": ".join(parts[:2]) + ("; " + "; ".join(parts[2:]) if len(parts) > 2 else "")


# ---------------------------------------------------------------------------------------------- running


def run_queued(ctx: AppContext, *, limit: int = 5) -> int:
    """Run up to ``limit`` queued runs, oldest first. Returns how many ran."""
    with ctx.engine.begin() as tx:
        tx.execute(_STALE)
    ran = 0
    while ran < limit:
        with ctx.engine.begin() as tx:
            run = tx.execute(_CLAIM).mappings().first()
        if run is None:
            break
        execute(ctx, run)
        ran += 1
    return ran


def execute(ctx: AppContext, run: RowMapping) -> RowMapping:
    """One claimed run: the rule's active version read, its sources read and booked, the run finished and audited."""
    entity_id, period = str(run["entity_id"]), str(run["period"])
    actor = SYSTEM if run["trigger"] == "matching_run" else str(run["requested_by"])
    with ctx.engine.connect() as conn:
        found = conn.execute(ACTIVE_RULE, {"r": run["rule_id"], "e": entity_id}).mappings().first()
    if found is None:
        version = int(run["rule_version"])
        return _finish(ctx, run, "failed", version=version, read=Read(), outcome=Outcome(), why="the rule isn't active")
    rule, version = JournalRule.model_validate(found["spec"]), int(found["version"])
    try:
        read = read_sources(ctx, rule, entity_id, period)
    except RunFailed as exc:
        return _finish(ctx, run, "failed", version=version, read=Read(), outcome=Outcome(), why=str(exc))
    outcome = Outcome()
    for source in read.sources:
        try:
            result = make(
                ctx, rule, version=version, entity_id=entity_id, source=source, run_period=period, actor=actor
            )
        except Problem as exc:
            outcome.skip(source, why(exc))
            continue
        if result == "made":
            outcome.made += 1
        elif result.startswith("drafted: "):
            outcome.made += 1
            outcome.skip(source, result)  # made, but left a draft: the run lists why
        # "passed": booked by someone else meanwhile, nothing to say
    return _finish(ctx, run, "succeeded", version=version, read=read, outcome=outcome, why=None)


def _finish(
    ctx: AppContext, run: RowMapping, status: str, *, version: int, read: Read, outcome: Outcome, why: str | None
) -> RowMapping:
    with ctx.engine.begin() as tx:
        row = (
            tx.execute(
                _FINISH,
                {
                    "id": run["run_id"],
                    "st": status,
                    "v": version,
                    "versions": json.dumps(read.versions, sort_keys=True),
                    "read": read.candidates,
                    "made": outcome.made,
                    "skipped": outcome.skipped,
                    "skips": json.dumps(outcome.skips),
                    "more": read.more,
                    "why": why,
                },
            )
            .mappings()
            .one()
        )
        audit.append(
            tx,
            audit.Event(
                SYSTEM if run["trigger"] == "matching_run" else str(run["requested_by"]),
                f"journal_rule.{status}",
                entity_ids=(str(run["entity_id"]),),
                target=f"journal_rule_run:{run['run_id']}",
                payload={
                    "rule_id": run["rule_id"],
                    "rule_version": version,
                    "period": run["period"],
                    "read": read.candidates,
                    "made": outcome.made,
                    "skipped": outcome.skipped,
                    "more_to_read": read.more,
                    "reason": why,
                },
            ),
            None,
        )
    return row
