"""The journal workflow's scheduled tasks. Each takes an as-of time (Postgres ``clock_timestamp()`` by default), so
tests move time without sleeping, and each is idempotent, as every scheduler task must be (ADR-0007).

- **Recurring journals** (:func:`run_recurring`). Each active recurring journal gets one journal per due period, on
  its day. The unique index on ``(recurring_id, recurring_period)`` backs this. The journal is created as a draft
  for its preparer, or approved directly when it is marked ``auto_approve`` and the approval matrix lets it bypass
  approval (flagged). A period that isn't open, or a preparer who has lost the role, skips the journal, and the
  preparer is notified once.
- **Reminders and escalation** (:func:`run_reminders`). A journal or batch waiting at a level gets a reminder to
  that level's eligible approvers after ``first_after_hours``, then every ``repeat_every_hours``. After
  ``escalate_after`` reminders, each further reminder also notifies the next level's approvers and the controller.
  Notification dedup keys make each one once.

Stage 12a bounds a tick's work by what is due, not by history: only what waits past its first reminder is read, each
entity's approvers are looked up once, only the latest due reminder is written (after a gap, one, not a burst), and a
tick's notifications are written in one statement.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final

from sqlalchemy import Connection, Engine, RowMapping, text

from close_app import workflow_configs
from close_app.authz import APPROVE_LEVEL, POLICY, Action, Role
from close_app.errors import Problem
from close_app.journals import store, workflow
from close_app.journals.setup import Setup, active
from close_contracts.config.journal_workflow import RecurringJournal
from close_contracts.fx import Rate, RateKey
from close_contracts.journals import from_recurring, may_bypass
from close_platform.query.rates import RateLookup

_NOTIFY: Final = text(
    "INSERT INTO notifications (notification_id, user_id, kind, dedup_key, entity_id, journal_id, batch_id, message) "
    "VALUES (:id, :u, :k, :key, :e, :j, :b, :msg) ON CONFLICT (dedup_key) DO NOTHING RETURNING notification_id"
)
# Stage 13a: through their own grants or a group's (effective_roles, migration 0019); Stage 13c: not those the
# workspace says are gone
_HOLDERS: Final = text(
    "SELECT DISTINCT e.user_id FROM effective_roles e WHERE e.role = ANY (:roles) AND e.scope = :e "
    "AND NOT EXISTS (SELECT 1 FROM people p WHERE p.user_id = e.user_id AND p.gone_since IS NOT NULL)"
)
_EXISTS: Final = text("SELECT 1 FROM journals WHERE recurring_id = :r AND recurring_period = :p")
_PERIOD: Final = text("SELECT status FROM accounting_periods WHERE entity_id = :e AND period = :p")
# Stage 12a: of the due (recurring journal, period) pairs, those still without their journal, with their period's
# status, in one statement: the unique index answers each pair.
_MISSING: Final = text(
    "SELECT d.recurring_id, d.period, a.status "
    "FROM unnest(CAST(:ids AS text[]), CAST(:periods AS text[]), CAST(:entities AS text[])) "
    "AS d (recurring_id, period, entity_id) "
    "LEFT JOIN accounting_periods a ON a.entity_id = d.entity_id AND a.period = d.period "
    "WHERE NOT EXISTS "
    "(SELECT 1 FROM journals j WHERE j.recurring_id = d.recurring_id AND j.recurring_period = d.period)"
)
_NOTIFY_ALL: Final = text(
    "INSERT INTO notifications "
    "(notification_id, user_id, kind, dedup_key, entity_id, journal_id, batch_id, message, task_ref) "
    "SELECT * FROM unnest(CAST(:ids AS uuid[]), CAST(:users AS text[]), CAST(:kinds AS text[]), "
    "CAST(:keys AS text[]), CAST(:entities AS text[]), CAST(:journals AS uuid[]), CAST(:batches AS uuid[]), "
    "CAST(:messages AS text[]), CAST(:refs AS text[])) "
    "ON CONFLICT (dedup_key) DO NOTHING RETURNING notification_id"
)
# What waits past its first reminder (``since``: the latest level start that is due one), by the partial indexes.
_WAITING_JOURNALS: Final = text(
    "SELECT journal_id AS id, NULL::uuid AS batch_id, entity_id, number::text AS label, created_by, submission, "
    "current_level, level_since FROM journals "
    "WHERE status = 'pending_approval' AND batch_id IS NULL AND level_since <= :since"
)
_WAITING_BATCHES: Final = text(
    "SELECT NULL::uuid AS id, batch_id, entity_id, 'batch ' || batch_id::text AS label, created_by, submission, "
    "current_level, level_since FROM journal_batches WHERE status = 'pending_approval' AND level_since <= :since"
)
# Who has had a hand in each waiting journal's or batch's submission, for all of them at once.
_APPROVED_BY: Final = text(
    "SELECT a.journal_id, a.approver, a.on_behalf_of FROM journal_approvals a "
    "JOIN unnest(CAST(:ids AS uuid[]), CAST(:subs AS integer[])) AS w (journal_id, submission) "
    "ON a.journal_id = w.journal_id AND a.submission = w.submission"
)
_BATCH_PREPARERS: Final = text(
    "SELECT DISTINCT batch_id, created_by FROM journals WHERE batch_id = ANY (CAST(:b AS uuid[]))"
)
_BATCH_APPROVED_BY: Final = text(
    "SELECT DISTINCT a.batch_id, a.approver, a.on_behalf_of FROM journal_approvals a "
    "JOIN journals j ON j.journal_id = a.journal_id "
    "WHERE a.batch_id = ANY (CAST(:b AS uuid[])) AND a.submission = j.submission"
)


def notify(
    tx: Connection,
    *,
    user_id: str,
    kind: str,
    key: str,
    entity_id: str,
    message: str,
    journal_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
) -> bool:
    inserted = tx.execute(
        _NOTIFY,
        {
            "id": uuid.uuid4(),
            "u": user_id,
            "k": kind,
            "key": key,
            "e": entity_id,
            "j": journal_id,
            "b": batch_id,
            "msg": message,
        },
    ).first()
    return inserted is not None


def holders(tx: Connection, entity_id: str, action: Action) -> set[str]:
    roles = [r.value for r in Role if action in POLICY[r]]
    return {str(u) for (u,) in tx.execute(_HOLDERS, {"roles": roles, "e": entity_id})}


class Holders:
    """Who holds each action in each entity, looked up once per tick (Stage 12a)."""

    def __init__(self, tx: Connection) -> None:
        self._tx = tx
        self._found: dict[tuple[str, Action], set[str]] = {}

    def __call__(self, entity_id: str, action: Action) -> set[str]:
        key = (entity_id, action)
        if key not in self._found:
            self._found[key] = holders(self._tx, entity_id, action)
        return self._found[key]


@dataclass(frozen=True)
class Notice:
    """A notification to write; a scheduler tick writes its notices together (:func:`notify_all`)."""

    user_id: str
    kind: str
    key: str
    entity_id: str
    message: str
    journal_id: uuid.UUID | None = None
    batch_id: uuid.UUID | None = None
    task_ref: str | None = None


def notify_all(tx: Connection, notices: Iterable[Notice]) -> int:
    """Write the notices whose keys aren't written yet, in one statement however many there are. Returns how many
    were written."""
    fresh = list({n.key: n for n in notices}.values())
    if not fresh:
        return 0
    written = tx.execute(
        _NOTIFY_ALL,
        {
            "ids": [uuid.uuid4() for _ in fresh],
            "users": [n.user_id for n in fresh],
            "kinds": [n.kind for n in fresh],
            "keys": [n.key for n in fresh],
            "entities": [n.entity_id for n in fresh],
            "journals": [n.journal_id for n in fresh],
            "batches": [n.batch_id for n in fresh],
            "messages": [n.message for n in fresh],
            "refs": [n.task_ref for n in fresh],
        },
    )
    return len(written.all())


def _months(first: str, last: str) -> list[str]:
    out, year, month = [], int(first[:4]), int(first[5:])
    while f"{year}-{month:02d}" <= last:
        out.append(f"{year}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def due_periods(recurring: RecurringJournal, at: datetime) -> list[str]:
    """The periods whose journal is due by ``at``: due by the schedule, and on or after its day."""
    last = store.period_of(at.date())
    if recurring.last_period is not None:
        last = min(last, recurring.last_period)
    return [
        p
        for p in _months(recurring.first_period, last)
        if recurring.due(p) and at.date() >= date(int(p[:4]), int(p[5:]), recurring.day)
    ]


def _rate(
    engine: Engine, recurring: RecurringJournal, day: date, rates: RateLookup | None
) -> tuple[Rate | None, str | None]:
    """The rate an auto-approved foreign-currency journal needs to bypass approval, looked up before the
    transaction; or why it can't be had (the journal is then skipped this time and tried again next run)."""
    if not recurring.auto_approve or recurring.currency is None:
        return None, None
    with engine.connect() as conn:
        functional = active(conn).entity(recurring.entity_id).functional_currency
    if recurring.currency == functional:
        return None, None
    key = RateKey(recurring.currency, functional, day)
    if rates is None:
        return None, "exchange rates are unavailable"
    found = rates.rates([key]).get(key)
    return (found, None) if found is not None else (None, f"no {key.label()} rate has been published yet")


def _one_recurring(
    engine: Engine, recurring: RecurringJournal, period: str, rates: RateLookup | None, status: str | None
) -> bool:
    """``status``: the period's, as the tick read it. Only a period that takes the journal needs its rate (a rate
    lookup is a read-path query); the transaction reads the status again before it acts on it."""
    day = date(int(period[:4]), int(period[5:]), recurring.day)
    rate, missing = _rate(engine, recurring, day, rates) if status in store.TAKES_AUTOMATED else (None, None)
    with engine.begin() as tx:
        if tx.execute(_EXISTS, {"r": recurring.recurring_id, "p": period}).first() is not None:
            return False
        setup = active(tx)
        status = tx.execute(_PERIOD, {"e": recurring.entity_id, "p": period}).scalar()
        reason = None
        if status not in store.TAKES_AUTOMATED:
            reason = f"period {period} is {status or 'not opened'}"
        elif recurring.preparer not in holders(tx, recurring.entity_id, Action.JOURNAL_PREPARE):
            reason = f"{recurring.preparer} is no longer a preparer in {recurring.entity_id}"
        elif missing is not None:
            reason = missing
        if reason is None:
            try:
                return _create_recurring(tx, setup, recurring, period, rate)
            except Problem as exc:
                reason = f"{exc.title}: {exc.detail or ''}".rstrip(": ")
        notify(
            tx,
            user_id=recurring.preparer,
            kind="recurring_skipped",
            key=f"recurring_skipped:{recurring.recurring_id}:{period}",
            entity_id=recurring.entity_id,
            message=f"recurring journal {recurring.recurring_id} wasn't created for {period}: {reason}",
        )
        return False


def _create_recurring(
    tx: Connection, setup: Setup, recurring: RecurringJournal, period: str, rate: Rate | None
) -> bool:
    day = date(int(period[:4]), int(period[5:]), recurring.day)
    savepoint = tx.begin_nested()
    try:
        row = workflow.create(
            tx,
            setup,
            from_recurring(recurring, day),
            created_by=recurring.preparer,
            actor=store.SYSTEM,
            request_id=None,
            source="recurring",
            recurring=(recurring.recurring_id, period),
        )
        frozen = workflow.frozen_amounts(tx, setup, row, rate) if recurring.auto_approve else None
        if frozen is not None and may_bypass("recurring", frozen.debits, row["functional_currency"], setup.matrix):
            reason = "recurring journal; the approval matrix lets it skip approval"
            row = workflow.bypass(tx, setup, row, reason, None, frozen=frozen)
            workflow.auto_reverse(tx, setup, row, None)
        savepoint.commit()
    except Problem:
        savepoint.rollback()
        raise
    return True


def run_recurring(engine: Engine, *, as_of: datetime | None = None, rates: RateLookup | None = None) -> int:
    """Create every recurring journal due by ``as_of``. Returns how many were created. ``rates`` serves the
    auto-approved ones in a foreign currency, which are converted as they bypass approval."""
    with engine.begin() as tx:
        at = as_of or workflow.now(tx)
        recurring = workflow_configs.context(tx, ("active",)).recurring
        due = [(r, period) for _, r in sorted(recurring.items()) for period in due_periods(r, at)]
        if not due:
            return 0
        pairs = {
            "ids": [r.recurring_id for r, _ in due],
            "periods": [period for _, period in due],
            "entities": [r.entity_id for r, _ in due],
        }
        missing = {(i, p): status for i, p, status in tx.execute(_MISSING, pairs)}
    created = 0
    for r, period in due:  # a pair with its journal made is done, and costs nothing more
        if (r.recurring_id, period) in missing:
            created += _one_recurring(engine, r, period, rates, missing[(r.recurring_id, period)])
    return created


def _involved(tx: Connection, waiting: list[RowMapping]) -> dict[uuid.UUID, set[str]]:
    """Each waiting journal's or batch's preparers and approvers of its submission, never reminded: three statements
    for all of them."""
    journals = [w for w in waiting if w["batch_id"] is None]
    batches = [w["batch_id"] for w in waiting if w["batch_id"] is not None]
    found: dict[uuid.UUID, set[str]] = {w["id"] or w["batch_id"]: {str(w["created_by"])} for w in waiting}
    if journals:
        ids, subs = [w["id"] for w in journals], [w["submission"] for w in journals]
        for journal_id, approver, on_behalf_of in tx.execute(_APPROVED_BY, {"ids": ids, "subs": subs}):
            found[journal_id] |= {str(a) for a in (approver, on_behalf_of) if a}
    if batches:
        for batch_id, preparer in tx.execute(_BATCH_PREPARERS, {"b": batches}):
            found[batch_id].add(str(preparer))
        for batch_id, approver, on_behalf_of in tx.execute(_BATCH_APPROVED_BY, {"b": batches}):
            found[batch_id] |= {str(a) for a in (approver, on_behalf_of) if a}
    return found


def run_reminders(engine: Engine, *, as_of: datetime | None = None) -> int:
    """Write the reminders and escalations due by ``as_of``: for each waiting journal or batch, its latest. Returns
    how many notifications were written."""
    with engine.begin() as tx:
        try:
            setup = active(tx)
        except Problem:
            return 0  # nothing can be waiting before the workflow is set up
        at = as_of or workflow.now(tx)
        rules = setup.matrix.reminders
        since = {"since": at - timedelta(hours=rules.first_after_hours)}
        waiting = [*tx.execute(_WAITING_JOURNALS, since).mappings(), *tx.execute(_WAITING_BATCHES, since).mappings()]
        involved, approvers, notices = _involved(tx, waiting), Holders(tx), []
        for item in waiting:
            hours = (at - item["level_since"]).total_seconds() / 3600
            due = 1 + int((hours - rules.first_after_hours) // rules.repeat_every_hours)
            level, entity_id = int(item["current_level"]), str(item["entity_id"])
            subject = f"{'batch' if item['batch_id'] else 'journal'}:{item['batch_id'] or item['id']}"
            base, mine = f"{subject}:{item['submission']}:{level}", involved[item["id"] or item["batch_id"]]
            about = {"entity_id": entity_id, "journal_id": item["id"], "batch_id": item["batch_id"]}
            message = f"{entity_id} {item['label']} has waited {int(hours)} h for level {level} approval"
            notices += [
                Notice(user, "reminder", f"reminder:{base}:{due}:{user}", message=message, **about)
                for user in sorted(approvers(entity_id, APPROVE_LEVEL[level]) - mine)
            ]
            escalations = due - rules.escalate_after
            if escalations > 0:
                above = APPROVE_LEVEL.get(level + 1)
                targets = (approvers(entity_id, above) if above else set()) | approvers(entity_id, Action.PERIOD_MANAGE)
                message = f"{entity_id} {item['label']} is overdue at level {level} ({int(hours)} h)"
                notices += [
                    Notice(user, "escalation", f"escalation:{base}:{escalations}:{user}", message=message, **about)
                    for user in sorted(targets - mine)
                ]
        return notify_all(tx, notices)
