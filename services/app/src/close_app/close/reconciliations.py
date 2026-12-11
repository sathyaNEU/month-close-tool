"""Account reconciliations (Stage 8c, ADR-0023): a Postgres state machine per entity, period and profile, run like the
close tasks (:mod:`close_app.close.checklists`).

- **Generating** (:func:`generate`). The controller generates an entity's reconciliations for a period from the
  active profiles, one per profile due, each a frozen copy of its profile, so a later version never changes a close in
  progress. Generating again adds only the ones a later version made due. A new reconciliation carries the items of
  the latest earlier certified reconciliation of its profile, keeping the day each arose, except adjustments whose
  journal has posted by then.
- **The GL balance** is read through the read path outside any transaction (:func:`read_gl`), Postgres time first, as
  8b's checks do, and recorded with that time (:func:`refresh`). A reconciliation whose balance is unchanged keeps its
  sign-offs and is current again; one whose balance moved goes back to open. A read older than the one recorded is
  ignored. The preparer enters the supporting balance with its source (:func:`support`), and the items that explain
  the difference (:func:`add_item`, :func:`remove_item`, :func:`link_item`).
- **Certification** moves ``open -> prepared -> certified``, and for high risk ``prepared -> reviewed -> certified``.
  - Its preparer prepares once the unexplained difference is within the tolerance.
  - Its reviewer reviews, which certifies it below high risk; for high risk its approver approves after them.
  - Every sign-off needs the GL balance current. Nobody reviews or approves their own preparation, and the approver
    is neither the preparer nor the reviewer (the table's constraints enforce it too).
  - A reviewer or approver sends it back to open with a reason. The controller reopens one with a reason, or
    reassigns one that isn't certified.
  - Acting on a reconciliation assigned to someone else is a 409, never a 403, because the role allows it.
- **Auto-certification.** When a refresh leaves a low or medium risk reconciliation open and its profile has a rule,
  the rule is tried. It uses the entered (or computed) supporting balance or, when there is none, the rule's own:
  zero for ``zero_balance``, otherwise the previous certified reconciliation's. When it holds, the reconciliation is
  certified by ``system:auto-certification`` with the evidence. A person who sends one back or reopens it turns the
  rule off for that reconciliation, so a person certifies it.
- **Computed supporting balances** (Stage 8c-2): a profile whose supporting balance comes from the supporting-balances
  job reads, on each refresh, the latest settled run's balance for its entity, period and source, with the run; a
  balance that moved sends a signed-off reconciliation back to open, as a moved GL balance does. It can't be typed in.
- **Moves take turns** on an entity's period (an advisory lock), then hold the period ``FOR SHARE``: they happen only
  while it takes entries (open or soft-closed), and never interleave with its close.
- **The close** waits for every generated reconciliation to be certified and current (:mod:`close_app.close.gate`).
  The ``reconciliations_certified`` check (:func:`check`) also needs every reconciliation the active profiles make
  due to be generated.
- **Schedules** (Stage 17b): a prepaid or accrual reconciliation's supporting balance is its schedule's, computed again
  whenever its preparer adds, removes or settles a line, and on each refresh; it can't be typed in. Generating carries
  the previous certified reconciliation's live lines: prepaid lines not fully amortized, and accruals still open.
- **Account groups** (Stage 17d-1): a profile may reconcile more accounts with its own as one; the reconciliation's
  GL balance is the sum of theirs.
- **Checklists and statements** (Stage 17c-2): a reconciliation copies its profile's checklist and its profile set's
  statements when it is generated. Its preparer answers the checklist while it is open; preparing is refused until
  every question is answered and every no says why, and the preparation's history keeps the answers. Each sign-off
  that has a statement must send the SHA-256 of the statement it affirmed.
- **History.** Every move adds a row to the insert-only ``reconciliation_events`` and an audit event.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Final

from sqlalchemy import Connection, RowMapping, text

from close_app import audit, close_configs
from close_app.authz import Action, holds
from close_app.close import gate, matching_support, recon_days, supporting
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.identity import Principal
from close_app.journals import periods, store
from close_app.ledger.balances import Dated, balances, dated
from close_contracts.config.reconciliation import (
    AGE_BUCKETS,
    MAX_SCHEDULE_LINES,
    SCHEDULED,
    STALE_AFTER_DAYS,
    accrual_open,
    accrual_overdue,
    age_bucket,
    age_days,
    allowance,
    amortized_in,
    auto_certifies,
    checklist_gaps,
    last_month,
    schedule_balance,
    statement_sha256,
    unamortized,
    unexplained,
    within,
)
from close_contracts.journals import for_people

AUTO: Final = "system:auto-certification"  # the actor of a certification a profile's rule makes
MAX_ITEMS: Final = 1000  # a reconciliation's items; a longer list belongs in a supporting schedule
FIELDS: Final = (
    "entity_id", "period", "profile_id", "profiles_id", "profiles_version", "name", "account", "risk", "frequency",
    "preparer", "reviewer", "approver", "supporting_source", "currency", "tolerance_minor", "auto_rule",
    "instructions", "status", "gl_minor", "activity_minor", "gl_lines", "gl_read_at", "supporting_minor",
    "supporting_note", "supporting_run_id", "prepared_by", "prepared_at", "reviewed_by", "reviewed_at", "approved_by",
    "approved_at", "certified_at", "auto_evidence", "generated_by", "generated_at", "row_version", "matching_support",
    "matching_read", "tolerance_bps", "stale_after_days", "template", "checklist", "checklist_answers", "statements",
    "group_accounts", "calendar_code", "calendar_version",
)  # fmt: skip
ITEM_FIELDS: Final = (
    "item_id", "kind", "description", "reference", "amount_minor", "arose_on", "expected_clear_on", "journal_id",
    "carried_from", "created_by", "created_at", "removed_by", "removed_at",
)  # fmt: skip
LINE_FIELDS: Final = (  # Stage 17b
    "line_id", "kind", "description", "reference", "amount_minor", "starts", "months", "expected_by", "settled_in",
    "settled_by", "settled_at", "carried_from", "created_by", "created_at", "removed_by", "removed_at",
)  # fmt: skip
_TURN: Final = text(  # an entity's period's reconciliation moves, one at a time
    "SELECT pg_advisory_xact_lock(hashtextextended('close.reconciliations:' || :e || ':' || :p, 0))"
)
_PERIOD_SHARE: Final = text("SELECT status FROM accounting_periods WHERE entity_id = :e AND period = :p FOR SHARE")
_PERIOD: Final = text("SELECT status FROM accounting_periods WHERE entity_id = :e AND period = :p")
_ONE: Final = text("SELECT * FROM reconciliations WHERE entity_id = :e AND period = :p AND profile_id = :r")
_ONE_LOCKED: Final = text(
    "SELECT * FROM reconciliations WHERE entity_id = :e AND period = :p AND profile_id = :r FOR UPDATE"
)
_ALL_LOCKED: Final = text(
    "SELECT * FROM reconciliations WHERE entity_id = :e AND period = :p ORDER BY profile_id FOR UPDATE"
)
_ANY: Final = text("SELECT 1 FROM reconciliations WHERE entity_id = :e AND period = :p LIMIT 1")
_GENERATED: Final = text(
    "SELECT profile_id, status, gl_read_at FROM reconciliations WHERE entity_id = :e AND period = :p "
    "ORDER BY profile_id"
)
_INSERT: Final = text(
    "INSERT INTO reconciliations (entity_id, period, profile_id, profiles_id, profiles_version, name, account, risk, "
    "frequency, preparer, reviewer, approver, supporting_source, currency, tolerance_minor, auto_rule, instructions, "
    "status, generated_by, matching_support, tolerance_bps, stale_after_days, template, checklist, statements, "
    "group_accounts, calendar_code, calendar_version) VALUES (:e, :p, :r, :pid, :pv, :name, :account, :risk, :freq, "
    ":prep, :rev, :appr, :src, :cur, :tol, :auto, :ins, 'open', :by, CAST(:ms AS jsonb), :bps, :stale, :tpl, "
    "CAST(:checklist AS jsonb), CAST(:statements AS jsonb), :group, :cal, :calv) "
    "ON CONFLICT (entity_id, period, profile_id) DO NOTHING RETURNING profile_id"
)
_PREVIOUS: Final = text(  # the latest earlier certified reconciliation of the profile
    "SELECT * FROM reconciliations WHERE entity_id = :e AND profile_id = :r AND period < :p AND status = 'certified' "
    "ORDER BY period DESC LIMIT 1"
)
_CARRY: Final = text(  # its items still listed, but not adjustments whose journal has posted by this period (posted,
    # or confirmed by the ERP since: both are booked)
    "INSERT INTO reconciliation_items (item_id, entity_id, period, profile_id, kind, description, reference, "
    "amount_minor, arose_on, expected_clear_on, journal_id, carried_from, created_by) "
    "SELECT gen_random_uuid(), i.entity_id, :p, i.profile_id, i.kind, i.description, i.reference, i.amount_minor, "
    "i.arose_on, i.expected_clear_on, i.journal_id, i.item_id, :by FROM reconciliation_items i "
    "LEFT JOIN journals j ON j.journal_id = i.journal_id "
    "WHERE i.entity_id = :e AND i.period = :prev AND i.profile_id = :r AND i.removed_at IS NULL "
    "AND (i.kind <> 'adjustment' OR j.journal_id IS NULL "
    "OR j.status NOT IN ('posted', 'erp_confirmed', 'erp_rejected') OR j.period > :p)"
)
_ITEMS: Final = text(
    "SELECT * FROM reconciliation_items WHERE entity_id = :e AND period = :p AND profile_id = :r "
    "ORDER BY arose_on, created_at, item_id"
)
_ITEM_TOTAL: Final = text(
    "SELECT coalesce(sum(amount_minor), 0) AS total, count(*) AS n FROM reconciliation_items "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r AND removed_at IS NULL"
)
_ITEM_LOCKED: Final = text(
    "SELECT * FROM reconciliation_items WHERE item_id = :i AND entity_id = :e AND period = :p AND profile_id = :r "
    "FOR UPDATE"
)
_ADD_ITEM: Final = text(
    "INSERT INTO reconciliation_items (item_id, entity_id, period, profile_id, kind, description, reference, "
    "amount_minor, arose_on, expected_clear_on, journal_id, created_by) VALUES (:i, :e, :p, :r, :kind, :desc, :ref, "
    ":amount, :arose, :clear, :j, :by)"
)
_REMOVE_ITEM: Final = text(
    "UPDATE reconciliation_items SET removed_by = :by, removed_at = clock_timestamp() WHERE item_id = :i"
)
_LINK_ITEM: Final = text("UPDATE reconciliation_items SET journal_id = :j WHERE item_id = :i")
_TOUCH: Final = text(  # its items changed
    "UPDATE reconciliations SET row_version = row_version + 1 WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_JOURNAL: Final = text("SELECT entity_id, number, status, period FROM journals WHERE journal_id = :j")
_CARRY_PLANS: Final = text(  # Stage 17c-1: the open plans of the items just carried in, each onto its new item
    "INSERT INTO reconciliation_action_plans (plan_id, item_id, entity_id, period, profile_id, owner, due_on, action, "
    "carried_from, created_by) "
    "SELECT gen_random_uuid(), n.item_id, n.entity_id, n.period, n.profile_id, a.owner, a.due_on, a.action, "
    "a.plan_id, :by FROM reconciliation_items n "
    "JOIN reconciliation_action_plans a ON a.item_id = n.carried_from AND a.status = 'open' "
    "WHERE n.entity_id = :e AND n.period = :p AND n.profile_id = :r RETURNING carried_from"
)
_PLANS_CARRIED: Final = text(
    "UPDATE reconciliation_action_plans SET status = 'carried', closed_by = :by, closed_at = clock_timestamp(), "
    "closed_note = 'carried to ' || :p WHERE plan_id = ANY (:ids)"
)
_LINES: Final = text(  # Stage 17b: a reconciliation's schedule, removed lines included
    "SELECT * FROM reconciliation_schedule_lines WHERE entity_id = :e AND period = :p AND profile_id = :r "
    "ORDER BY starts, created_at, line_id"
)
_LIVE_LINES: Final = text(
    "SELECT * FROM reconciliation_schedule_lines WHERE entity_id = :e AND period = :p AND profile_id = :r "
    "AND removed_at IS NULL ORDER BY starts, created_at, line_id"
)
_CARRIED_LINES: Final = text(  # the previous certified reconciliation's lines of the template's kind, not removed
    "SELECT * FROM reconciliation_schedule_lines WHERE entity_id = :e AND period = :prev AND profile_id = :r "
    "AND kind = :kind AND removed_at IS NULL ORDER BY starts, created_at, line_id"
)
_LINE_LOCKED: Final = text(
    "SELECT * FROM reconciliation_schedule_lines WHERE line_id = :l AND entity_id = :e AND period = :p "
    "AND profile_id = :r FOR UPDATE"
)
_ADD_LINE: Final = text(
    "INSERT INTO reconciliation_schedule_lines (line_id, entity_id, period, profile_id, kind, description, reference, "
    "amount_minor, starts, months, expected_by, carried_from, created_by) VALUES (:l, :e, :p, :r, :kind, :desc, :ref, "
    ":amount, :starts, :months, :expected, :carried, :by)"
)
_REMOVE_LINE: Final = text(
    "UPDATE reconciliation_schedule_lines SET removed_by = :by, removed_at = clock_timestamp() WHERE line_id = :l"
)
_SETTLE_LINE: Final = text(
    "UPDATE reconciliation_schedule_lines SET settled_in = :in, settled_by = :by, settled_at = clock_timestamp() "
    "WHERE line_id = :l"
)
_EVENT: Final = text(
    "INSERT INTO reconciliation_events (event_id, entity_id, period, profile_id, action, actor, note, detail) "
    "VALUES (:id, :e, :p, :r, :a, :by, :note, CAST(:detail AS jsonb))"
)
_HISTORY: Final = text(
    "SELECT action, actor, at, note, detail FROM reconciliation_events WHERE entity_id = :e AND period = :p "
    "AND profile_id = :r ORDER BY at, event_id"
)
_READ: Final = text(
    "UPDATE reconciliations SET gl_minor = :gl, activity_minor = :act, gl_lines = :lines, gl_read_at = :at, "
    "row_version = row_version + 1 WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_RESET: Final = text(  # back to open, every sign-off cleared: the balance it attested moved
    "UPDATE reconciliations SET status = 'open', prepared_by = NULL, prepared_at = NULL, reviewed_by = NULL, "
    "reviewed_at = NULL, approved_by = NULL, approved_at = NULL, certified_at = NULL, auto_evidence = NULL, "
    "row_version = row_version + 1 WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_OPENED: Final = text(  # back to open by a person, who also turns its auto-certification rule off
    "UPDATE reconciliations SET status = 'open', prepared_by = NULL, prepared_at = NULL, reviewed_by = NULL, "
    "reviewed_at = NULL, approved_by = NULL, approved_at = NULL, certified_at = NULL, auto_evidence = NULL, "
    "auto_rule = NULL, row_version = row_version + 1 WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_COMPUTED: Final = text(  # Stage 8c-2: a computed supporting balance and the run it came from
    "UPDATE reconciliations SET supporting_minor = :s, supporting_note = :n, supporting_run_id = :run, "
    "row_version = row_version + 1 WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_MATCHED: Final = text(  # Stage 15e-3: a supporting balance read from a match set, and what the read found
    "UPDATE reconciliations SET supporting_minor = :s, supporting_note = :n, matching_read = CAST(:m AS jsonb), "
    "row_version = row_version + 1 WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_SUPPORTS: Final = text(  # the match sets the period's reconciliations (or one) read their supporting balance from
    "SELECT DISTINCT matching_support FROM reconciliations WHERE entity_id = :e AND period = :p "
    "AND supporting_source = 'match_set' AND (CAST(:r AS text) IS NULL OR profile_id = :r)"
)
_DAILY: Final = text(  # Stage 17d-3: the period's daily reconciliations (or one), whose days a refresh reads too
    "SELECT account, group_accounts, matching_support FROM reconciliations WHERE entity_id = :e AND period = :p "
    "AND frequency = 'daily' AND (CAST(:r AS text) IS NULL OR profile_id = :r)"
)
_LATEST_MATCHING_RUN: Final = text(
    "SELECT run_id, settled_at FROM matching_runs WHERE match_set_id = :ms AND entity_id = :e AND status = 'succeeded' "
    "ORDER BY settled_at DESC, run_id DESC LIMIT 1"
)
_ANSWERED: Final = text(  # Stage 17c-2: the checklist's answers as they now are
    "UPDATE reconciliations SET checklist_answers = CAST(:answers AS jsonb), row_version = row_version + 1 "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_SUPPORTED: Final = text(
    "UPDATE reconciliations SET supporting_minor = :s, supporting_note = :n, row_version = row_version + 1 "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_PREPARED: Final = text(
    "UPDATE reconciliations SET status = 'prepared', prepared_by = :by, prepared_at = clock_timestamp(), "
    "row_version = row_version + 1 WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_REVIEWED: Final = text(  # high risk: the approver certifies it
    "UPDATE reconciliations SET status = 'reviewed', reviewed_by = :by, reviewed_at = clock_timestamp(), "
    "row_version = row_version + 1 WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_REVIEWED_CERTIFIED: Final = text(
    "UPDATE reconciliations SET status = 'certified', reviewed_by = :by, reviewed_at = clock_timestamp(), "
    "certified_at = clock_timestamp(), row_version = row_version + 1 "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_APPROVED: Final = text(
    "UPDATE reconciliations SET status = 'certified', approved_by = :by, approved_at = clock_timestamp(), "
    "certified_at = clock_timestamp(), row_version = row_version + 1 "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_AUTO_CERTIFIED: Final = text(
    "UPDATE reconciliations SET status = 'certified', supporting_minor = :s, supporting_note = :n, "
    "certified_at = clock_timestamp(), auto_evidence = CAST(:ev AS jsonb), row_version = row_version + 1 "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_REASSIGNED: Final = text(
    "UPDATE reconciliations SET preparer = :prep, reviewer = :rev, approver = :appr, row_version = row_version + 1 "
    "WHERE entity_id = :e AND period = :p AND profile_id = :r"
)
_LIST: Final = text(
    "SELECT r.*, coalesce(s.total, 0) AS items_minor, coalesce(s.n, 0) AS item_count, s.oldest, "
    "coalesce(a.open, 0) AS open_plans, coalesce(a.overdue, 0) AS overdue_plans, "
    "coalesce(d.total, 0) AS days_total, coalesce(d.open, 0) AS days_open "
    "FROM reconciliations r LEFT JOIN LATERAL (SELECT sum(i.amount_minor) AS total, count(*) AS n, "
    "min(i.arose_on) AS oldest FROM reconciliation_items i WHERE i.entity_id = r.entity_id AND i.period = r.period "
    "AND i.profile_id = r.profile_id AND i.removed_at IS NULL) s ON true "
    "LEFT JOIN LATERAL (SELECT count(*) AS open, count(*) FILTER (WHERE x.due_on < current_date) AS overdue "
    "FROM reconciliation_action_plans x WHERE x.entity_id = r.entity_id AND x.period = r.period "
    "AND x.profile_id = r.profile_id AND x.status = 'open') a ON true "
    "LEFT JOIN LATERAL (SELECT count(*) AS total, count(*) FILTER (WHERE y.status = 'open') AS open "
    "FROM reconciliation_days y WHERE y.entity_id = r.entity_id AND y.period = r.period "
    "AND y.profile_id = r.profile_id) d ON true "
    "WHERE r.entity_id = :e AND r.period = :p "
    "AND (CAST(:st AS text) IS NULL OR r.status = :st) "
    "AND (CAST(:risk AS text) IS NULL OR r.risk = :risk) "
    "AND (CAST(:me AS text) IS NULL OR (r.status = 'open' AND r.preparer = :me) "
    "  OR (r.status = 'prepared' AND r.reviewer = :me) OR (r.status = 'reviewed' AND r.approver = :me)) "
    "AND (CAST(:ca AS text) IS NULL OR (r.account, r.profile_id) > (:ca, :cr)) "
    "ORDER BY r.account, r.profile_id LIMIT :limit"
)
_COUNTS: Final = text(
    "SELECT status, risk, count(*) AS n, count(*) FILTER (WHERE gl_read_at IS NULL "
    "OR gl_read_at < CAST(:changed AS timestamptz)) AS not_current FROM reconciliations "
    "WHERE entity_id = :e AND period = :p GROUP BY status, risk"
)
STATUSES: Final = ("open", "prepared", "reviewed", "certified")
RISKS: Final = ("low", "medium", "high")


def _plain(value: Any) -> Any:
    if isinstance(value, date | datetime):
        return value.isoformat()
    return str(value) if isinstance(value, uuid.UUID) else value


def target(entity_id: str, period: str, profile_id: str | None = None) -> str:
    if profile_id is None:
        return f"reconciliations:{entity_id}:{period}"
    return f"reconciliation:{entity_id}:{period}:{profile_id}"


def _key(row: RowMapping | dict[str, Any]) -> dict[str, Any]:
    return {"e": row["entity_id"], "p": row["period"], "r": row["profile_id"]}


def _conflict(title: str, detail: str | None = None) -> Problem:
    return Problem(409, title, detail, kind="conflict")


def _invalid(title: str, detail: str | None = None) -> Problem:
    return Problem(422, title, detail, kind="validation-failed")


def _none_generated(entity_id: str, period: str) -> Problem:
    return Problem(404, "Not found", f"no reconciliations are generated for {entity_id} {period}", kind="not-found")


# ---------------------------------------------------------------------------------------------- reading


@dataclass(frozen=True)
class Moment:
    """What an answer's ``current`` and ``allowed_actions`` depend on, read once per request."""

    takes_entries: bool  # the period is open or soft-closed
    ledger_changed: datetime | None


def moment(tx: Connection, entity_id: str, period: str) -> Moment:
    status = tx.execute(_PERIOD, {"e": entity_id, "p": period}).scalar()
    changed = tx.execute(gate.LEDGER_CHANGED, {"e": entity_id}).scalar()
    return Moment(status in store.TAKES_MANUAL, changed)


def allowed(row: RowMapping) -> tuple[int, str]:
    """The difference the reconciliation allows now (Stage 17a): the larger of its amount and its percentage of the
    GL balance as last read; and which of the two it is."""
    return allowance(row["gl_minor"], row["tolerance_minor"], row["tolerance_bps"])


def as_json(
    row: RowMapping,
    *,
    items_minor: int,
    item_count: int,
    p: Principal | None = None,
    at: Moment | None = None,
    days: tuple[int, int] = (0, 0),
) -> dict[str, Any]:
    out = {k: _plain(row[k]) for k in FIELDS}
    gl, supporting = row["gl_minor"], row["supporting_minor"]
    left = None if gl is None or supporting is None else unexplained(gl, supporting, [items_minor])
    read = row["gl_read_at"]
    allows, allowed_from = allowed(row)
    out |= {
        "statement_sha256": {step: statement_sha256(str(t)) for step, t in (row["statements"] or {}).items()},
        "checklist_gaps": checklist_gaps(row["checklist"] or [], row["checklist_answers"] or {}),
        "items_minor": items_minor,
        "item_count": item_count,
        "unexplained_minor": left,
        "allowance_minor": allows,
        "allowance_from": allowed_from,
        "within_tolerance": None if left is None else within(left, allows),
        "current": None if read is None or at is None else gate.read_current(read, at.ledger_changed),
        "days_total": days[0],  # Stage 17d-3: a daily reconciliation's business days, and those still open
        "days_open": days[1],
    }
    if p is not None and at is not None:
        out["allowed_actions"] = allowed_actions(p, row, left, at, days_open=days[1])
    return out


def allowed_actions(p: Principal, row: RowMapping, left: int | None, at: Moment, *, days_open: int = 0) -> list[str]:
    """What the caller may do to the reconciliation now, by the rules its steps check, so a client offers only those.
    The steps still check every rule; a move someone else makes first can still refuse one of these."""
    if not at.takes_entries:
        return []
    entity_id, status, me = row["entity_id"], row["status"], p.user_id
    current = gate.read_current(row["gl_read_at"], at.ledger_changed)
    reviews = holds(p.assignments, Action.CLOSE_REVIEW, entity_id)
    manages = holds(p.assignments, Action.PERIOD_MANAGE, entity_id)
    out: list[str] = []
    if row["preparer"] == me and holds(p.assignments, Action.CLOSE_PREPARE, entity_id):
        out.append("refresh")
        if status == "open":
            out.append("edit")
            answered = not checklist_gaps(row["checklist"] or [], row["checklist_answers"] or {})
            if current and left is not None and within(left, allowed(row)[0]) and answered and not days_open:
                out.append("prepare")
    if reviews and status == "prepared" and row["reviewer"] == me:
        out += [*(["review"] if current and row["prepared_by"] != me else []), "send_back"]
    if reviews and status == "reviewed" and row["approver"] == me:
        signed = me in (row["prepared_by"], row["reviewed_by"])
        out += [*(["approve"] if current and not signed else []), "send_back"]
    if manages and status != "open":
        out.append("reopen")
    if manages and status != "certified":
        out.append("reassign")
    return out


def one(tx: Connection, entity_id: str, period: str, profile_id: str, *, lock: bool = False) -> RowMapping:
    row = tx.execute(_ONE_LOCKED if lock else _ONE, {"e": entity_id, "p": period, "r": profile_id}).mappings().first()
    if row is None:
        raise Problem(404, "Not found", f"reconciliation {entity_id} {period} {profile_id}", kind="not-found")
    return row


def _reload(tx: Connection, row: RowMapping) -> RowMapping:
    return one(tx, row["entity_id"], row["period"], row["profile_id"])


def _items_total(tx: Connection, row: RowMapping) -> tuple[int, int]:
    found = tx.execute(_ITEM_TOTAL, _key(row)).one()
    return int(found.total), int(found.n)


def answer(tx: Connection, row: RowMapping, p: Principal) -> dict[str, Any]:
    """A reconciliation as a move answers with it."""
    total, n = _items_total(tx, row)
    at = moment(tx, row["entity_id"], row["period"])
    return as_json(row, items_minor=total, item_count=n, p=p, at=at, days=recon_days.counts(tx, row))


def item_json(item: RowMapping, period_end: date) -> dict[str, Any]:
    out = {k: _plain(item[k]) for k in ITEM_FIELDS}
    days = age_days(item["arose_on"], period_end)
    return out | {"age_days": days, "age_bucket": age_bucket(days), "removed": item["removed_at"] is not None}


def detail(tx: Connection, p: Principal, entity_id: str, period: str, profile_id: str) -> dict[str, Any]:
    """A reconciliation with its items and their ages at the period's end, the previous certified one, and its
    history."""
    row = one(tx, entity_id, period, profile_id)
    items = list(tx.execute(_ITEMS, _key(row)).mappings())
    listed = [i for i in items if i["removed_at"] is None]
    _, end = periods.bounds(period)
    out = as_json(
        row,
        items_minor=sum(int(i["amount_minor"]) for i in listed),
        item_count=len(listed),
        p=p,
        at=moment(tx, entity_id, period),
        days=recon_days.counts(tx, row),
    )
    ages = {b: {"count": 0, "amount_minor": 0} for b in AGE_BUCKETS}
    for i in listed:
        bucket = ages[age_bucket(age_days(i["arose_on"], end))]
        bucket["count"] += 1
        bucket["amount_minor"] += int(i["amount_minor"])
    previous = tx.execute(_PREVIOUS, _key(row)).mappings().first()
    out["previous"] = (
        None
        if previous is None
        else {k: _plain(previous[k]) for k in ("period", "gl_minor", "supporting_minor", "certified_at", "status")}
    )
    return out | {
        "period_end": end.isoformat(),
        "items": [item_json(i, end) for i in items],
        "ages": ages,
        "schedule": schedule_json(tx, row),  # Stage 17b
        "days": recon_days.of(tx, row),  # Stage 17d-3
        "history": history(tx, entity_id, period, profile_id),
    }


def history(tx: Connection, entity_id: str, period: str, profile_id: str) -> list[dict[str, Any]]:
    rows = tx.execute(_HISTORY, {"e": entity_id, "p": period, "r": profile_id}).mappings()
    return [{k: _plain(r[k]) for k in ("action", "actor", "at", "note", "detail")} for r in rows]


def page(
    tx: Connection,
    p: Principal,
    entity_id: str,
    period: str,
    *,
    status: str | None,
    risk: str | None,
    waiting_on_me: bool,
    after: tuple[str, str] | None,
    limit: int,
) -> tuple[list[dict[str, Any]], tuple[str, str] | None]:
    """A page of the period's reconciliations by account, and where the next page starts (None at the end)."""
    rows = (
        tx.execute(
            _LIST,
            {
                "e": entity_id,
                "p": period,
                "st": status,
                "risk": risk,
                "me": p.user_id if waiting_on_me else None,
                "ca": after[0] if after else None,
                "cr": after[1] if after else None,
                "limit": limit + 1,
            },
        )
        .mappings()
        .all()
    )
    at = moment(tx, entity_id, period)
    _, end = periods.bounds(period)
    items = []
    for r in rows[:limit]:
        days = (int(r["days_total"]), int(r["days_open"]))  # Stage 17d-3
        out = as_json(r, items_minor=int(r["items_minor"]), item_count=int(r["item_count"]), p=p, at=at, days=days)
        out["oldest_item_days"] = None if r["oldest"] is None else age_days(r["oldest"], end)
        out["open_plans"], out["overdue_plans"] = int(r["open_plans"]), int(r["overdue_plans"])  # Stage 17c-1
        items.append(out)
    last = rows[limit - 1] if len(rows) > limit else None
    return items, (None if last is None else (str(last["account"]), str(last["profile_id"])))


def summary(tx: Connection, entity_id: str, period: str) -> dict[str, Any]:
    """The period's reconciliations counted by status and risk, how many aren't current, and which due ones the
    active profiles still need generated."""
    changed = tx.execute(gate.LEDGER_CHANGED, {"e": entity_id}).scalar()
    by_status = dict.fromkeys(STATUSES, 0)
    by_risk = dict.fromkeys(RISKS, 0)
    not_current = 0
    for r in tx.execute(_COUNTS, {"e": entity_id, "p": period, "changed": changed}).mappings():
        by_status[r["status"]] += int(r["n"])
        by_risk[r["risk"]] += int(r["n"])
        not_current += int(r["not_current"])
    generated = {str(r["profile_id"]) for r in tx.execute(_GENERATED, {"e": entity_id, "p": period}).mappings()}
    found = close_configs.active_recon_profiles(tx)
    missing = sorted({x.profile_id for x in found[0].due(entity_id, period)} - generated) if found else []
    return {
        "entity_id": entity_id,
        "period": period,
        "total": sum(by_status.values()),
        "by_status": by_status,
        "by_risk": by_risk,
        "not_current": not_current,
        "not_generated": len(missing),
        "not_generated_ids": missing[:50],
        "profiles": None if found is None else {"profiles_id": found[1], "version": found[2]},
    }


# ---------------------------------------------------------------------------------------------- moves' helpers


def _turn(tx: Connection, entity_id: str, period: str) -> None:
    """A move's turn on the period's reconciliations, taken before anything is read, then the period held
    ``FOR SHARE``: it must exist and still take entries."""
    tx.execute(_TURN, {"e": entity_id, "p": period})
    status = tx.execute(_PERIOD_SHARE, {"e": entity_id, "p": period}).scalar()
    if status is None:
        raise Problem(404, "Not found", f"period {entity_id} {period}", kind="not-found")
    if status not in store.TAKES_MANUAL:
        raise _conflict(f"The period is {status}", f"{entity_id} {period}")


def _assigned(row: RowMapping, who: str, user_id: str) -> None:
    if row[who] != user_id:
        detail = f"{row['profile_id']}'s {who} is {row[who]}" if row[who] else f"{row['profile_id']} has no {who}"
        raise _conflict(f"The reconciliation's {who} is someone else", detail)


def _current(tx: Connection, row: RowMapping) -> None:
    changed = tx.execute(gate.LEDGER_CHANGED, {"e": row["entity_id"]}).scalar()
    if not gate.read_current(row["gl_read_at"], changed):
        detail = "the ledger changed after the GL balance was read: refresh it"
        raise _conflict("The GL balance isn't current", detail)


def _event(
    tx: Connection,
    row: RowMapping | dict[str, Any],
    action: str,
    actor: str,
    *,
    note: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    tx.execute(
        _EVENT,
        _key(row)
        | {
            "id": uuid.uuid4(),
            "a": action,
            "by": actor,
            "note": note,
            "detail": json.dumps(detail, default=str) if detail is not None else None,
        },
    )


def _audit(tx: Connection, actor: str, action: str, row: RowMapping, request_id: str | None, **payload: Any) -> None:
    event = audit.Event(
        actor,
        f"close.reconciliation.{action}",
        entity_ids=(row["entity_id"],),
        target=target(row["entity_id"], row["period"], row["profile_id"]),
        payload={"status": row["status"], "row_version": row["row_version"], **payload},
    )
    audit.append(tx, event, request_id)


def _open_for_preparer(
    tx: Connection, entity_id: str, period: str, profile_id: str, *, p: Principal, verb: str = "change"
) -> RowMapping:
    """Its turn, then the reconciliation locked: its preparer's, and open."""
    _turn(tx, entity_id, period)
    row = one(tx, entity_id, period, profile_id, lock=True)
    _assigned(row, "preparer", p.user_id)
    if row["status"] != "open":
        raise _conflict(f"Cannot {verb} a {row['status']} reconciliation", "send it back or reopen it first")
    return row


# ---------------------------------------------------------------------------------------------- generating


def _carried(tx: Connection, key: dict[str, Any], template: str, by: str) -> dict[str, Any]:
    """What a new reconciliation takes from its profile's previous certified one: its items still listed (with their
    open action plans, Stage 17c-1) and its schedule's lines (Stage 17b), whose balance it then records."""
    previous = tx.execute(_PREVIOUS, key).mappings().first()
    n = 0 if previous is None else tx.execute(_CARRY, key | {"prev": previous["period"], "by": by}).rowcount
    plans = 0
    if n:  # the carried adjustments' open plans go with them
        earlier = [r[0] for r in tx.execute(_CARRY_PLANS, key | {"by": by})]
        if earlier:
            tx.execute(_PLANS_CARRIED, {"by": by, "p": key["p"], "ids": earlier})
        plans = len(earlier)
    lines = 0
    if template in SCHEDULED:  # its schedule, and the balance it gives
        if previous is not None:
            lines = _carry_lines(tx, key, previous["period"], template, by)
        _scheduled(tx, one(tx, key["e"], key["p"], key["r"]))
    return {
        "carried_items": n,
        "carried_lines": lines,
        "carried_plans": plans,
        "carried_from": None if previous is None else previous["period"],
    }


def needs_calendar(conn: Connection, entity_id: str, period: str) -> bool:
    """Whether a profile the active set makes due in the period is daily (Stage 17d-3), so generating needs the
    entity's calendar, read before the transaction."""
    found = close_configs.active_recon_profiles(conn)
    return found is not None and any(x.frequency == "daily" for x in found[0].due(entity_id, period))


def generate(
    tx: Connection,
    entity_id: str,
    period: str,
    *,
    p: Principal,
    request_id: str | None,
    calendar: recon_days.Calendar | None = None,
) -> dict[str, Any]:
    """Generate the reconciliations the active profiles make due for the entity in the period, carrying items; a daily
    one with a day for each business day of ``calendar`` (Stage 17d-3). A daily profile activated after the calendar
    was read (so none was) waits for the next generation, as one activated after this one would."""
    _turn(tx, entity_id, period)
    found = close_configs.active_recon_profiles(tx)
    if found is None:
        raise _conflict("No reconciliation profiles are active")
    profiles, profiles_id, version = found
    due = profiles.due(entity_id, period)
    if not due:
        raise _conflict("No reconciliation is due", f"the active profiles have none for {entity_id} in {period}")
    entity = close_configs.active_entity(tx, entity_id)
    if entity is None:
        raise _invalid("The entity isn't in the active entity set", entity_id)
    made: list[str] = []
    waiting: list[str] = []
    carried = carried_lines = 0
    for profile in due:
        key = {"e": entity_id, "p": period, "r": profile.profile_id}
        daily = calendar if profile.frequency == "daily" else None
        if profile.frequency == "daily" and calendar is None:  # activated since the calendar was read (or not)
            waiting.append(profile.profile_id)
            continue
        created = tx.execute(
            _INSERT,
            key
            | {
                "pid": profiles_id,
                "pv": version,
                "name": profile.name,
                "account": profile.account,
                "risk": profile.risk,
                "freq": profile.frequency,
                "prep": profile.preparer,
                "rev": profile.reviewer,
                "appr": profile.approver,
                "src": profile.supporting,
                "cur": entity.functional_currency,
                "tol": profile.tolerance(entity.functional_currency),
                "bps": profile.tolerance_bps,  # Stage 17a
                "stale": profile.stale_after(),
                "tpl": profile.template,  # Stage 17b
                "checklist": json.dumps([q.model_dump() for q in profile.checklist]),  # Stage 17c-2
                "statements": json.dumps(profiles.statements.named()),
                "group": list(profile.group),  # Stage 17d-1
                "auto": profile.auto_certify,
                "ins": profile.instructions,
                "by": p.user_id,
                "ms": None if profile.matching is None else json.dumps(profile.matching.model_dump(mode="json")),
                "cal": None if daily is None else daily.code,  # Stage 17d-3
                "calv": None if daily is None else daily.version,
            },
        ).first()
        if created is None:  # generated already, by an earlier version or a concurrent request
            continue
        if daily is not None:  # Stage 17d-3: its days, one per business day
            recon_days.make(tx, key, daily.days)
        took = _carried(tx, key, profile.template, p.user_id)
        carried += took["carried_items"]
        carried_lines += took["carried_lines"]
        made.append(profile.profile_id)
        detail = {"profiles_id": profiles_id, "version": version, **took}
        if daily is not None:
            detail |= {"calendar": daily.code, "calendar_version": daily.version, "days": len(daily.days)}
        _event(
            tx,
            {"entity_id": entity_id, "period": period, "profile_id": profile.profile_id},
            "generate",
            p.user_id,
            detail=detail,
        )
    if not made and waiting:
        why = f"{', '.join(waiting[:5])} became due while generating: generate again"
        raise _conflict("The business calendar wasn't read", why)
    if not made:
        raise _conflict("The period's reconciliations are generated", f"every one due for {entity_id} in {period}")
    payload = {
        "profiles_id": profiles_id,
        "version": version,
        "generated": len(made),
        "carried_items": carried,
        "carried_lines": carried_lines,
    }
    event = audit.Event(
        p.user_id,
        "close.reconciliation.generate",
        entity_ids=(entity_id,),
        target=target(entity_id, period),
        payload=payload | {"first": made[:50]},
    )
    audit.append(tx, event, request_id)
    return {
        "entity_id": entity_id,
        "period": period,
        "profiles_id": profiles_id,
        "profiles_version": version,
        "generated": made,
        "carried_items": carried,
        "carried_lines": carried_lines,
    }


# ---------------------------------------------------------------------------------------------- balances


@dataclass(frozen=True)
class GlRead:
    """An entity's GL balances for a period, read outside any transaction, and the Postgres time taken first."""

    started: datetime
    accounts: dict[str, tuple[int, int, int]]  # account -> (closing, net activity, lines in the period)
    # Stage 15e-3: each match set and side a reconciliation reads its supporting balance from, as read then
    matching: Mapping[tuple[str, str], matching_support.MatchingRead] = field(default_factory=dict)
    # Stage 17d-3: what the ledger dates in the period for daily reconciliations' accounts, and their match sets'
    # items open at each day's end
    dated: Dated | None = None
    matching_days: Mapping[tuple[str, str], matching_support.MatchingDays] = field(default_factory=dict)

    def balance(self, account: str) -> tuple[int, int, int]:
        return self.accounts.get(account, (0, 0, 0))

    def balance_of(self, accounts: list[str]) -> tuple[int, int, int]:
        """The sum of several accounts' balances, a group's (Stage 17d-1): closing, activity and lines."""
        found = [self.balance(a) for a in accounts]
        return sum(f[0] for f in found), sum(f[1] for f in found), sum(f[2] for f in found)


def read_gl(ctx: AppContext, p: Principal, entity_id: str, period: str, profile_id: str | None = None) -> GlRead:
    """The period's GL balances, and the match sets its reconciliations (or ``profile_id``'s) are supported by, each
    read once at one version (Stage 15e-3)."""
    with ctx.engine.connect() as conn:
        started: datetime = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
        supports = [r[0] for r in conn.execute(_SUPPORTS, {"e": entity_id, "p": period, "r": profile_id})]
        daily = list(conn.execute(_DAILY, {"e": entity_id, "p": period, "r": profile_id}).mappings())
    found = balances(ctx, p, entity_id, period)
    start, end = periods.bounds(period)
    matching = {
        matching_support.key(s): matching_support.read(ctx, p, entity_id, end, s)
        for s in {json.dumps(s, sort_keys=True): s for s in supports}.values()
    }
    # Stage 17d-3: the days' reads, at the month's versions
    accounts_daily = sorted({a for r in daily for a in (r["account"], *(r["group_accounts"] or []))})
    on_days = dated(ctx, p, entity_id, period, first_day=start, accounts=accounts_daily) if daily else None
    matching_days = {
        k: matching_support.read_days(
            ctx, p, entity_id, s, first_day=start, last_day=end, version=matching[k].version if k in matching else None
        )
        for k, s in recon_days.supports_of(daily).items()
    }
    accounts = {
        str(a["account"]): (
            int(a["closing_minor"]),
            int(a["closing_minor"]) - int(a["opening_minor"]),
            int(a["lines"]),
        )
        for a in found["accounts"]
    }
    return GlRead(started, accounts, matching, on_days, matching_days)


def refreshable(conn: Connection, entity_id: str, period: str, profile_id: str | None, *, p: Principal) -> None:
    """What a refresh checks before its GL read, so a refusal costs no read; the transaction checks it again."""
    status = conn.execute(_PERIOD, {"e": entity_id, "p": period}).scalar()
    if status is None:
        raise Problem(404, "Not found", f"period {entity_id} {period}", kind="not-found")
    if status not in store.TAKES_MANUAL:
        raise _conflict(f"The period is {status}", f"{entity_id} {period}")
    if profile_id is None:
        if conn.execute(_ANY, {"e": entity_id, "p": period}).first() is None:
            raise _none_generated(entity_id, period)
    else:
        _assigned(one(conn, entity_id, period, profile_id), "preparer", p.user_id)


def refresh(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str | None,
    read: GlRead,
    *,
    p: Principal,
    request_id: str | None,
) -> list[tuple[RowMapping, str]]:
    """Record ``read`` on one reconciliation (its preparer's refresh) or on every one in the period (the controller's),
    trying each open one's auto-certification rule. Returns each as it now is, with what happened to it:
    ``kept`` (a later read was recorded already), ``read``, ``reset`` (its balance moved) or ``auto_certified``."""
    _turn(tx, entity_id, period)
    if profile_id is not None:
        row = one(tx, entity_id, period, profile_id, lock=True)
        _assigned(row, "preparer", p.user_id)
        rows = [row]
    else:
        rows = list(tx.execute(_ALL_LOCKED, {"e": entity_id, "p": period}).mappings())
        if not rows:
            raise _none_generated(entity_id, period)
    one_by_one = profile_id is not None
    done = [_record(tx, row, read, actor=p.user_id, request_id=request_id, audit_read=one_by_one) for row in rows]
    if not one_by_one:  # one audit event for the period's reads; each reset and certification has its own
        outcomes = [o for _, o in done]
        payload = {o: outcomes.count(o) for o in ("kept", "read", "reset", "auto_certified")}
        event = audit.Event(
            p.user_id,
            "close.reconciliation.refresh_period",
            entity_ids=(entity_id,),
            target=target(entity_id, period),
            payload=payload | {"read_at": read.started.isoformat()},
        )
        audit.append(tx, event, request_id)
    return done


def _record(
    tx: Connection, row: RowMapping, read: GlRead, *, actor: str, request_id: str | None, audit_read: bool
) -> tuple[RowMapping, str]:
    if row["gl_read_at"] is not None and read.started <= row["gl_read_at"]:
        return row, "kept"  # a read that started later is recorded already
    gl, activity, lines = read.balance_of([row["account"], *(row["group_accounts"] or [])])
    tx.execute(_READ, _key(row) | {"gl": gl, "act": activity, "lines": lines, "at": read.started})
    detail: dict[str, Any] = {
        "gl_minor": gl,
        "previous_gl_minor": row["gl_minor"],
        "activity_minor": activity,
        "lines": lines,
        "read_at": read.started.isoformat(),
    }
    if row["supporting_source"] == "match_set":
        supporting_moved = _matched(tx, row, read, detail)
    elif row["supporting_source"] == "schedule":
        supporting_moved = _scheduled(tx, row, detail)
    else:
        supporting_moved = _computed(tx, row, detail) if row["supporting_source"] != "entered" else False
    if row["frequency"] == "daily":  # Stage 17d-3: its days, read with it
        detail["days"] = _days(tx, row, read, gl, activity)
        supporting_moved = supporting_moved or detail["days"]["moved"] > 0
    if row["status"] != "open" and (gl != row["gl_minor"] or supporting_moved):
        tx.execute(_RESET, _key(row))
        detail["reset_from"] = row["status"]
    new = _reload(tx, row)
    certified = False
    if new["status"] == "open" and new["auto_rule"] is not None:
        certified, evidence = _try_rule(tx, new)
        detail["auto_certification"] = evidence | {"certified": certified}
    _event(tx, new, "refresh", actor, detail=detail)
    if audit_read or "reset_from" in detail:
        _audit(tx, actor, "refresh", new, request_id, gl_minor=gl, reset_from=detail.get("reset_from"))
    if not certified:
        return new, "reset" if "reset_from" in detail else "read"
    done = _reload(tx, new)
    _event(tx, done, "auto_certify", AUTO, detail=done["auto_evidence"])
    _audit(tx, AUTO, "auto_certify", done, request_id, rule=done["auto_rule"], triggered_by=actor)
    return done, "auto_certified"


def _computed(tx: Connection, row: RowMapping, detail: dict[str, Any]) -> bool:
    """Record the latest settled supporting-balances run's balance for a computed source (Stage 8c-2); whether it
    differs from the one the reconciliation had."""
    found = supporting.latest(tx, row["entity_id"], row["period"], row["supporting_source"])
    if found is None:
        detail["supporting"] = "no supporting-balances run has computed it"
        return False
    value, run_id = int(found["balance_minor"]), found["run_id"]
    if value != row["supporting_minor"] or run_id != row["supporting_run_id"]:
        note = f"{row['supporting_source']}, computed by run {run_id}"
        tx.execute(_COMPUTED, _key(row) | {"s": value, "n": note, "run": run_id})
    detail |= {"supporting_minor": value, "supporting_run_id": str(run_id)}
    return row["supporting_minor"] is not None and value != row["supporting_minor"]


def _matched(tx: Connection, row: RowMapping, read: GlRead, detail: dict[str, Any]) -> bool:
    """Record the supporting balance a match set gives (Stage 15e-3): its side's items open at the period's end in the
    reconciliation's currency, as the refresh read them; whether it differs from the one the reconciliation had."""
    support = row["matching_support"]
    found = read.matching.get(matching_support.key(support))
    latest = tx.execute(_LATEST_MATCHING_RUN, {"ms": support["match_set_id"], "e": row["entity_id"]}).mappings().first()
    if found is None or found.version is None or latest is None:
        detail["supporting"] = f"match set {support['match_set_id']} has no run in {row['entity_id']}"
        return False
    n_open, open_minor, n_cleared, cleared_minor = found.counted(row["currency"])
    total = open_minor + cleared_minor
    value = -total if support.get("negate") else total
    _, end = periods.bounds(row["period"])
    others = found.others(row["currency"])
    record = {
        "version": found.version,
        "read_at": read.started.isoformat(),
        "period_end": end.isoformat(),
        "open_items": n_open,
        "open_minor": open_minor,
        "cleared_items": n_cleared,
        "cleared_minor": cleared_minor,
        "other_currencies": others,
        "latest_run_id": str(latest["run_id"]),
        "latest_run_at": latest["settled_at"].isoformat(),
        "oldest_open_on": None if found.oldest_open is None else found.oldest_open.isoformat(),  # Stage 17a
    }
    left_out = f"; {sum(others.values())} in other currencies left out" if others else ""
    note = f"match set {support['match_set_id']}, side {support['side']}: {n_open + n_cleared} items open at {end}"
    note += left_out
    tx.execute(_MATCHED, _key(row) | {"s": value, "n": note, "m": json.dumps(record)})
    detail |= {"supporting_minor": value, "matching_version": found.version, "matching_items": n_open + n_cleared}
    return row["supporting_minor"] is not None and value != row["supporting_minor"]


def _days(tx: Connection, row: RowMapping, read: GlRead, gl: int, activity: int) -> dict[str, Any]:
    """Record the refresh's read on a daily reconciliation's days (Stage 17d-3)."""
    support = row["matching_support"] if row["supporting_source"] == "match_set" else None
    month = None if support is None else read.matching.get(matching_support.key(support))
    found = recon_days.DaysRead(
        started=read.started,
        accounts=(row["account"], *(row["group_accounts"] or [])),
        closing_minor=gl,
        activity_minor=activity,
        dated=read.dated,
        matching=None if support is None else read.matching_days.get(matching_support.key(support)),
        oldest_open=None if month is None else month.oldest_open,
    )
    return recon_days.record(tx, _reload(tx, row), found)


def matching_evidence(row: RowMapping) -> dict[str, Any] | None:
    """What the matched rule checks (Stage 17a), from the reconciliation's last read of its match set: the latest run,
    whether it settled after the period's end, and the age then of the oldest item still open."""
    read = row["matching_read"]
    if not read or row["auto_rule"] != "matched":
        return None
    _, end = periods.bounds(row["period"])
    oldest = read.get("oldest_open_on")
    return {
        "run_id": read.get("latest_run_id"),
        "run_settled_at": read.get("latest_run_at"),
        "after_period_end": datetime.fromisoformat(str(read["latest_run_at"])).date() > end,
        "open_items": read.get("open_items"),
        "oldest_open_on": oldest,
        "oldest_open_days": None if oldest is None else age_days(date.fromisoformat(str(oldest)), end),
        "stale_after_days": row["stale_after_days"] or STALE_AFTER_DAYS,
    }


def _try_rule(tx: Connection, row: RowMapping) -> tuple[bool, dict[str, Any]]:
    """Try an open reconciliation's auto-certification rule on its recorded balances, certifying it if it holds."""
    rule = row["auto_rule"]
    days, days_open = recon_days.counts(tx, row)
    if days_open:  # Stage 17d-3: the month waits for its days
        return False, {"rule": rule, "reason": f"{days_open} of its {days} days are open"}
    total, _ = _items_total(tx, row)
    previous = tx.execute(_PREVIOUS, _key(row)).mappings().first()
    supporting, source = row["supporting_minor"], "entered" if row["supporting_source"] == "entered" else "computed"
    if supporting is None and rule == "zero_balance":
        supporting, source = 0, "rule"
    elif supporting is None and previous is not None:
        supporting, source = int(previous["supporting_minor"]), "previous"
    if supporting is None:
        return False, {"rule": rule, "reason": "no supporting balance is entered and no earlier one is certified"}
    left = unexplained(row["gl_minor"], supporting, [total])
    allows, allowed_from = allowed(row)
    ok, evidence = auto_certifies(
        rule,
        gl_minor=row["gl_minor"],
        supporting_minor=supporting,
        unexplained_minor=left,
        tolerance_minor=allows,
        activity_minor=row["activity_minor"],
        lines=row["gl_lines"],
        previous=None if previous is None else {"gl_minor": int(previous["gl_minor"])},
        matching=matching_evidence(row),
    )
    evidence |= {
        "supporting_from": source,
        "items_minor": total,
        "unexplained_minor": left,
        "tolerance_minor": row["tolerance_minor"],
        "tolerance_bps": row["tolerance_bps"],
        "allowance_minor": allows,
        "allowance_from": allowed_from,
        "previous_period": None if previous is None else previous["period"],
        "read_at": row["gl_read_at"].isoformat(),
    }
    if ok:
        note = {
            "entered": row["supporting_note"],
            "computed": row["supporting_note"],
            "rule": "zero: the rule certifies a zero balance on both sides",
            "previous": f"the supporting balance certified for {previous['period'] if previous else ''}",
        }[source]
        tx.execute(_AUTO_CERTIFIED, _key(row) | {"s": supporting, "n": note, "ev": json.dumps(evidence)})
    return ok, evidence


def support(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    *,
    p: Principal,
    supporting_minor: int,
    note: str,
    request_id: str | None,
) -> RowMapping:
    """The preparer enters the supporting balance, with its source and document."""
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p)
    if row["supporting_source"] != "entered":
        why = {
            "schedule": "it comes from its schedule: add, remove or settle its lines",
            "match_set": "it comes from its match set: refresh to read its items open at the period's end",
        }.get(row["supporting_source"], f"it comes from {row['supporting_source']}: refresh to read the latest run's")
        raise _conflict("The supporting balance is computed", why)
    tx.execute(_SUPPORTED, _key(row) | {"s": supporting_minor, "n": note})
    new = _reload(tx, row)
    detail = {"supporting_minor": supporting_minor, "previous_minor": row["supporting_minor"]}
    _event(tx, new, "support", p.user_id, note=note, detail=detail)
    _audit(tx, p.user_id, "support", new, request_id, supporting_minor=supporting_minor)
    return new


# ---------------------------------------------------------------------------------------------- items


@dataclass(frozen=True)
class NewItem:
    kind: str
    description: str
    reference: str
    amount_minor: int
    arose_on: date
    expected_clear_on: date | None
    journal_id: uuid.UUID | None


def _journal(tx: Connection, journal_id: uuid.UUID, entity_id: str) -> None:
    found = tx.execute(_JOURNAL, {"j": journal_id}).mappings().first()
    if found is None or found["entity_id"] != entity_id:
        raise _invalid("The journal isn't the entity's", f"no journal {journal_id} in {entity_id}")


def add_item(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    item: NewItem,
    *,
    p: Principal,
    request_id: str | None,
) -> tuple[RowMapping, uuid.UUID]:
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p)
    _, end = periods.bounds(period)
    if item.arose_on > end:
        raise _invalid("An item can't arise after the period", f"{item.arose_on} is after {end}")
    if item.kind == "timing" and item.expected_clear_on is None:
        raise _invalid("A timing item needs the day it is expected to clear")
    if item.expected_clear_on is not None and item.expected_clear_on < item.arose_on:
        raise _invalid("An item can't clear before it arises", f"{item.expected_clear_on} is before {item.arose_on}")
    if item.journal_id is not None:
        _journal(tx, item.journal_id, entity_id)
    if _items_total(tx, row)[1] >= MAX_ITEMS:
        raise _conflict(f"A reconciliation lists at most {MAX_ITEMS} items", "list the rest in a supporting schedule")
    item_id = uuid.uuid4()
    tx.execute(
        _ADD_ITEM,
        _key(row)
        | {
            "i": item_id,
            "kind": item.kind,
            "desc": item.description,
            "ref": item.reference,
            "amount": item.amount_minor,
            "arose": item.arose_on,
            "clear": item.expected_clear_on,
            "j": item.journal_id,
            "by": p.user_id,
        },
    )
    new = _touched(tx, row)
    detail = {"item_id": str(item_id), "kind": item.kind, "amount_minor": item.amount_minor}
    _event(tx, new, "add_item", p.user_id, note=item.description, detail=detail)
    _audit(tx, p.user_id, "add_item", new, request_id, **detail)
    return new, item_id


def _listed_item(tx: Connection, row: RowMapping, item_id: uuid.UUID) -> RowMapping:
    item = tx.execute(_ITEM_LOCKED, _key(row) | {"i": item_id}).mappings().first()
    if item is None:
        raise Problem(404, "Not found", f"item {item_id} of {row['profile_id']}", kind="not-found")
    if item["removed_at"] is not None:
        raise _conflict("The item was removed", f"by {item['removed_by']}")
    return item


def _touched(tx: Connection, row: RowMapping) -> RowMapping:
    tx.execute(_TOUCH, _key(row))
    return _reload(tx, row)


def remove_item(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    item_id: uuid.UUID,
    *,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Mark an item removed (it cleared, or was wrong); its row stays."""
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p)
    item = _listed_item(tx, row, item_id)
    tx.execute(_REMOVE_ITEM, {"by": p.user_id, "i": item_id})
    new = _touched(tx, row)
    detail = {"item_id": str(item_id), "kind": item["kind"], "amount_minor": int(item["amount_minor"])}
    _event(tx, new, "remove_item", p.user_id, note=item["description"], detail=detail)
    _audit(tx, p.user_id, "remove_item", new, request_id, **detail)
    return new


def link_item(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    item_id: uuid.UUID,
    *,
    journal_id: uuid.UUID,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Link an item to the journal that adjusts (or clears) it."""
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p)
    item = _listed_item(tx, row, item_id)
    _journal(tx, journal_id, entity_id)
    tx.execute(_LINK_ITEM, {"j": journal_id, "i": item_id})
    new = _touched(tx, row)
    detail = {"item_id": str(item_id), "journal_id": str(journal_id), "previous": _plain(item["journal_id"])}
    _event(tx, new, "link_item", p.user_id, detail=detail)
    _audit(tx, p.user_id, "link_item", new, request_id, **detail)
    return new


# ---------------------------------------------------------------------------------------------- schedules


@dataclass(frozen=True)
class NewLine:
    """A schedule line (Stage 17b): a prepaid line has a term in ``months`` from its first month ``starts``; an
    accrual was accrued in ``starts`` and is expected to settle in ``expected_by``."""

    description: str
    reference: str
    amount_minor: int
    starts: str
    months: int | None
    expected_by: str | None


def _counted(n: int, what: str) -> str:
    return f"{n} {what}" if n == 1 else f"{n} {what}s"


def _schedule_note(kind: str, lines: list[RowMapping], period: str) -> str:
    _, end = periods.bounds(period)
    if kind == "prepaid":
        left = sum(1 for x in lines if unamortized(int(x["amount_minor"]), x["starts"], int(x["months"]), period))
        return f"its prepaid schedule: {_counted(left, 'line')} not fully amortized at {end}"
    still = sum(1 for x in lines if accrual_open(x["starts"], x["settled_in"], period))
    return f"its accrual schedule: {_counted(still, 'accrual')} open at {end}"


def _scheduled(tx: Connection, row: RowMapping, detail: dict[str, Any] | None = None) -> bool:
    """Compute the supporting balance from the reconciliation's live schedule lines and record it with its note when
    either changed; whether the balance differs from the one the reconciliation had."""
    lines = list(tx.execute(_LIVE_LINES, _key(row)).mappings())
    value = schedule_balance(row["template"], lines, row["period"])
    note = _schedule_note(row["template"], lines, row["period"])
    if value != row["supporting_minor"] or note != row["supporting_note"]:
        tx.execute(_SUPPORTED, _key(row) | {"s": value, "n": note})
    if detail is not None:
        detail |= {"supporting_minor": value, "schedule_lines": len(lines)}
    return row["supporting_minor"] is not None and value != row["supporting_minor"]


def _carry_lines(tx: Connection, key: dict[str, Any], previous: str, kind: str, by: str) -> int:
    """Carry the previous certified reconciliation's live lines: prepaid lines not fully amortized by its period's end,
    and accruals still open then. Each keeps its months and names the line it was carried from."""
    found = tx.execute(_CARRIED_LINES, key | {"prev": previous, "kind": kind}).mappings()
    if kind == "prepaid":
        live = [x for x in found if unamortized(int(x["amount_minor"]), x["starts"], int(x["months"]), previous)]
    else:
        live = [x for x in found if accrual_open(x["starts"], x["settled_in"], previous)]
    rows = [
        key
        | {
            "l": uuid.uuid4(),
            "kind": kind,
            "desc": x["description"],
            "ref": x["reference"],
            "amount": x["amount_minor"],
            "starts": x["starts"],
            "months": x["months"],
            "expected": x["expected_by"],
            "carried": x["line_id"],
            "by": by,
        }
        for x in live
    ]
    if rows:
        tx.execute(_ADD_LINE, rows)
    return len(rows)


def line_json(line: RowMapping, period: str) -> dict[str, Any]:
    """A schedule line with what it gives at the period's end: a prepaid line's remainder, the period's amortization
    and its last month; whether an accrual is open, and overdue."""
    out = {k: _plain(line[k]) for k in LINE_FIELDS}
    amount, starts = int(line["amount_minor"]), line["starts"]
    if line["kind"] == "prepaid":
        months = int(line["months"])
        given = {
            "ends": last_month(starts, months),
            "unamortized_minor": unamortized(amount, starts, months, period),
            "amortized_in_minor": amortized_in(amount, starts, months, period),
            "open": None,
            "overdue": False,
        }
    else:
        given = {
            "ends": None,
            "unamortized_minor": None,
            "amortized_in_minor": None,
            "open": accrual_open(starts, line["settled_in"], period),
            "overdue": accrual_overdue(line["expected_by"], line["settled_in"], period),
        }
    return out | given | {"removed": line["removed_at"] is not None}


def schedule_json(tx: Connection, row: RowMapping) -> dict[str, Any] | None:
    """A prepaid or accrual reconciliation's schedule: every line, removed ones included, and what the live lines
    give."""
    kind = row["template"]
    if kind not in SCHEDULED:
        return None
    lines = [line_json(x, row["period"]) for x in tx.execute(_LINES, _key(row)).mappings()]
    live = [x for x in lines if not x["removed"]]
    return {
        "kind": kind,
        "lines": lines,
        "live": len(live),
        "balance_minor": (
            sum(x["unamortized_minor"] for x in live)
            if kind == "prepaid"
            else -sum(x["amount_minor"] for x in live if x["open"])
        ),
        "amortized_in_minor": sum(x["amortized_in_minor"] for x in live) if kind == "prepaid" else None,
        "open": sum(1 for x in live if x["open"]),
        "overdue": sum(1 for x in live if x["overdue"]),
    }


def _scheduled_for_preparer(
    tx: Connection, entity_id: str, period: str, profile_id: str, *, p: Principal
) -> RowMapping:
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p)
    if row["template"] not in SCHEDULED:
        why = f"its template is {row['template']}: only prepaid and accrual reconciliations have one"
        raise _conflict("The reconciliation has no schedule", why)
    return row


def _checked(row: RowMapping, line: NewLine) -> None:
    """A new line fits its reconciliation's template and period."""
    period = row["period"]
    if row["template"] == "prepaid":
        if line.months is None:
            raise _invalid("A prepaid line needs its term in months")
        if line.expected_by is not None:
            raise _invalid("Only an accrual has a month it is expected to settle")
        ends = last_month(line.starts, line.months)
        if ends < period:
            raise _invalid("The line is fully amortized before the period", f"it amortizes {line.starts} to {ends}")
        return
    if line.expected_by is None:
        raise _invalid("An accrual needs the month it is expected to settle")
    if line.months is not None:
        raise _invalid("Only a prepaid line has a term")
    if line.starts > period:
        raise _invalid("An accrual can't be accrued after the period", f"{line.starts} is after {period}")
    if line.expected_by < line.starts:
        raise _invalid("An accrual can't settle before it is accrued", f"{line.expected_by} is before {line.starts}")


def add_line(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    line: NewLine,
    *,
    p: Principal,
    request_id: str | None,
) -> tuple[RowMapping, uuid.UUID]:
    """Its preparer adds a line to a prepaid or accrual reconciliation's schedule, which computes its supporting
    balance again."""
    row = _scheduled_for_preparer(tx, entity_id, period, profile_id, p=p)
    _checked(row, line)
    if len(tx.execute(_LIVE_LINES, _key(row)).all()) >= MAX_SCHEDULE_LINES:
        raise _conflict(f"A schedule has at most {MAX_SCHEDULE_LINES} lines", "remove lines no longer needed")
    line_id = uuid.uuid4()
    tx.execute(
        _ADD_LINE,
        _key(row)
        | {
            "l": line_id,
            "kind": row["template"],
            "desc": line.description,
            "ref": line.reference,
            "amount": line.amount_minor,
            "starts": line.starts,
            "months": line.months,
            "expected": line.expected_by,
            "carried": None,
            "by": p.user_id,
        },
    )
    _scheduled(tx, row)
    new = _touched(tx, row)
    detail = {
        "line_id": str(line_id),
        "kind": row["template"],
        "amount_minor": line.amount_minor,
        "starts": line.starts,
        "months": line.months,
        "expected_by": line.expected_by,
        "supporting_minor": new["supporting_minor"],
    }
    _event(tx, new, "add_line", p.user_id, note=line.description, detail=detail)
    _audit(tx, p.user_id, "add_line", new, request_id, **detail)
    return new, line_id


def _live_line(tx: Connection, row: RowMapping, line_id: uuid.UUID) -> RowMapping:
    line = tx.execute(_LINE_LOCKED, _key(row) | {"l": line_id}).mappings().first()
    if line is None:
        raise Problem(404, "Not found", f"schedule line {line_id} of {row['profile_id']}", kind="not-found")
    if line["removed_at"] is not None:
        raise _conflict("The line was removed", f"by {line['removed_by']}")
    return line


def remove_line(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    line_id: uuid.UUID,
    *,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Mark a schedule line removed (it was wrong, or isn't the account's); its row stays."""
    row = _scheduled_for_preparer(tx, entity_id, period, profile_id, p=p)
    line = _live_line(tx, row, line_id)
    tx.execute(_REMOVE_LINE, {"by": p.user_id, "l": line_id})
    _scheduled(tx, row)
    new = _touched(tx, row)
    detail = {
        "line_id": str(line_id),
        "kind": line["kind"],
        "amount_minor": int(line["amount_minor"]),
        "supporting_minor": new["supporting_minor"],
    }
    _event(tx, new, "remove_line", p.user_id, note=line["description"], detail=detail)
    _audit(tx, p.user_id, "remove_line", new, request_id, **detail)
    return new


def settle_line(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    line_id: uuid.UUID,
    *,
    settled_in: str,
    note: str,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Its preparer settles an accrual in a month from the one it was accrued in up to the period."""
    row = _scheduled_for_preparer(tx, entity_id, period, profile_id, p=p)
    line = _live_line(tx, row, line_id)
    if line["kind"] != "accrual":
        raise _conflict("Only an accrual is settled", "a prepaid line amortizes over its term")
    if line["settled_in"] is not None:
        raise _conflict("The accrual is settled", f"in {line['settled_in']}, by {line['settled_by']}")
    if settled_in > period:
        raise _invalid("An accrual settles in a month up to the period", f"{settled_in} is after {period}")
    if settled_in < line["starts"]:
        raise _invalid("An accrual can't settle before it is accrued", f"{settled_in} is before {line['starts']}")
    tx.execute(_SETTLE_LINE, {"in": settled_in, "by": p.user_id, "l": line_id})
    _scheduled(tx, row)
    new = _touched(tx, row)
    detail = {
        "line_id": str(line_id),
        "amount_minor": int(line["amount_minor"]),
        "settled_in": settled_in,
        "expected_by": line["expected_by"],
        "supporting_minor": new["supporting_minor"],
    }
    _event(tx, new, "settle_line", p.user_id, note=note or None, detail=detail)
    _audit(tx, p.user_id, "settle_line", new, request_id, **detail)
    return new


# ---------------------------------------------------------------------------------------------- checklists


@dataclass(frozen=True)
class NewAnswer:
    """A checklist question's answer (Stage 17c-2): yes, no or na (not applicable), with a comment, needed for no."""

    question_id: str
    answer: str
    comment: str


def answer_checklist(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    answers: list[NewAnswer],
    *,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Its preparer answers questions of the reconciliation's checklist while it is open; a later answer replaces an
    earlier one, and the history keeps each."""
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p)
    asked = {str(q["question_id"]) for q in row["checklist"] or []}
    if not asked:
        raise _conflict("The reconciliation has no checklist", f"{profile_id}'s profile asks no questions")
    unknown = sorted({a.question_id for a in answers} - asked)
    if unknown:
        raise _invalid("The checklist doesn't ask that", f"no question {', '.join(unknown)}")
    if len({a.question_id for a in answers}) != len(answers):
        raise _invalid("A question is answered once at a time", "send each question's answer once")
    silent = [a.question_id for a in answers if a.answer == "no" and not a.comment.strip()]
    if silent:
        raise _invalid("A no needs a comment", f"say why for {', '.join(silent)}")
    at = tx.execute(text("SELECT clock_timestamp()")).scalar_one()
    now = dict(row["checklist_answers"] or {})
    for a in answers:
        now[a.question_id] = {"answer": a.answer, "comment": a.comment.strip(), "by": p.user_id, "at": at.isoformat()}
    tx.execute(_ANSWERED, _key(row) | {"answers": json.dumps(now)})
    new = _reload(tx, row)
    detail = {a.question_id: {"answer": a.answer, "comment": a.comment.strip()} for a in answers}
    _event(tx, new, "answer", p.user_id, detail=detail)
    _audit(tx, p.user_id, "answer", new, request_id, answered=sorted(detail))
    return new


def explain_day(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    day: date,
    *,
    p: Principal,
    explanation: str,
    supporting_minor: int | None,
    request_id: str | None,
) -> RowMapping:
    """Its preparer explains one open day of a daily reconciliation while it is open (Stage 17d-3): a bank day with
    the statement's closing balance for it. The history keeps the day's balances as explained."""
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p, verb="explain a day of")
    before, now = recon_days.explain(
        tx, row, day, by=p.user_id, explanation=explanation.strip(), supporting_minor=supporting_minor
    )
    tx.execute(_TOUCH, _key(row))
    new = _reload(tx, row)
    gl, supporting = now["gl_minor"], now["supporting_minor"]
    detail = {
        "day": day.isoformat(),
        "gl_minor": gl,
        "supporting_minor": supporting,
        "difference_minor": None if gl is None or supporting is None else gl - supporting,
        "was": before["status"],
    }
    _event(tx, new, "explain_day", p.user_id, note=explanation.strip(), detail=detail)
    _audit(
        tx, p.user_id, "explain_day", new, request_id, day=day.isoformat(), difference_minor=detail["difference_minor"]
    )
    return new


def _affirmed(row: RowMapping, step: str, affirmed: str | None) -> dict[str, Any]:
    """Check the sign-off affirmed the reconciliation's statement for ``step``, if it has one (Stage 17c-2); what the
    history records of it."""
    statement = (row["statements"] or {}).get(step)
    if statement is None:
        return {}
    want = statement_sha256(str(statement))
    if affirmed is None:
        why = f"the {step} statement is affirmed by sending its SHA-256 as affirmed"
        raise _invalid("Affirm the statement first", why)
    if affirmed != want:
        raise _invalid("The statement affirmed isn't the reconciliation's", "read it again, and affirm it")
    return {"statement_sha256": want, "profiles_version": row["profiles_version"]}


# ---------------------------------------------------------------------------------------------- certification


def prepare(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    *,
    p: Principal,
    request_id: str | None,
    affirmed: str | None = None,
) -> RowMapping:
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p, verb="prepare")
    gaps = checklist_gaps(row["checklist"] or [], row["checklist_answers"] or {})
    if gaps:  # Stage 17c-2
        raise _conflict("The checklist isn't answered", f"answer {', '.join(gaps)}, and say why for every no")
    if row["gl_read_at"] is None:
        raise _conflict("Refresh the GL balance first")
    days, days_open = recon_days.counts(tx, row)
    if days_open:  # Stage 17d-3
        why = f"{days_open} of its {days} days are open: each is certified by its rule or explained"
        raise _conflict("The reconciliation's days aren't done", why)
    if row["supporting_minor"] is None and row["supporting_source"] != "entered":
        why = f"start a supporting-balances run for {entity_id}, then refresh"
        raise _conflict("No supporting-balances run has computed its balance", why)
    if row["supporting_minor"] is None:
        raise _conflict("Enter the supporting balance first")
    _current(tx, row)
    total, _ = _items_total(tx, row)
    left = unexplained(row["gl_minor"], row["supporting_minor"], [total])
    allows, allowed_from = allowed(row)
    if not within(left, allows):
        currency = row["currency"]
        of = "" if allowed_from == "amount" else f" ({row['tolerance_bps'] / 100:g}% of the GL balance)"
        why = f"{for_people(left, currency)} is unexplained; the tolerance is {for_people(allows, currency)}{of}"
        raise _conflict("The difference isn't explained", why)
    stated = _affirmed(row, "prepare", affirmed)
    tx.execute(_PREPARED, _key(row) | {"by": p.user_id})
    new = _reload(tx, row)
    detail = {
        "gl_minor": row["gl_minor"],
        "supporting_minor": row["supporting_minor"],
        "items_minor": total,
        "unexplained_minor": left,
        **({"checklist_answers": row["checklist_answers"]} if row["checklist"] else {}),
        **stated,
    }
    _event(tx, new, "prepare", p.user_id, detail=detail)
    _audit(tx, p.user_id, "prepare", new, request_id, unexplained_minor=left)
    return new


def review(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    *,
    p: Principal,
    request_id: str | None,
    affirmed: str | None = None,
) -> RowMapping:
    """Its reviewer signs it off: certified, or for high risk ready for its approver."""
    _turn(tx, entity_id, period)
    row = one(tx, entity_id, period, profile_id, lock=True)
    _assigned(row, "reviewer", p.user_id)
    if row["status"] != "prepared":
        raise _conflict(f"Cannot review a {row['status']} reconciliation", "review needs a prepared one")
    if row["prepared_by"] == p.user_id:
        raise _conflict("A reviewer can't review their own preparation", f"{p.user_id} prepared {profile_id}")
    _current(tx, row)
    stated = _affirmed(row, "review", affirmed)
    tx.execute(_REVIEWED if row["risk"] == "high" else _REVIEWED_CERTIFIED, _key(row) | {"by": p.user_id})
    new = _reload(tx, row)
    _event(tx, new, "review", p.user_id, detail=stated or None)
    _audit(tx, p.user_id, "review", new, request_id)
    return new


def approve(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    *,
    p: Principal,
    request_id: str | None,
    affirmed: str | None = None,
) -> RowMapping:
    """Its approver certifies a high-risk reconciliation its reviewer has reviewed."""
    _turn(tx, entity_id, period)
    row = one(tx, entity_id, period, profile_id, lock=True)
    if row["approver"] is None:
        raise _conflict("Only a high-risk reconciliation is approved", f"{profile_id} is {row['risk']} risk")
    _assigned(row, "approver", p.user_id)
    if row["status"] != "reviewed":
        raise _conflict(f"Cannot approve a {row['status']} reconciliation", "approval needs a reviewed one")
    if p.user_id in (row["prepared_by"], row["reviewed_by"]):
        raise _conflict("An approver can't approve their own preparation or review")
    _current(tx, row)
    stated = _affirmed(row, "approve", affirmed)
    tx.execute(_APPROVED, _key(row) | {"by": p.user_id})
    new = _reload(tx, row)
    _event(tx, new, "approve", p.user_id, detail=stated or None)
    _audit(tx, p.user_id, "approve", new, request_id)
    return new


def send_back(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    *,
    p: Principal,
    reason: str,
    request_id: str | None,
) -> RowMapping:
    """Its reviewer (a prepared one) or approver (a reviewed one) sends it back to open."""
    _turn(tx, entity_id, period)
    row = one(tx, entity_id, period, profile_id, lock=True)
    if row["status"] == "prepared":
        _assigned(row, "reviewer", p.user_id)
    elif row["status"] == "reviewed":
        _assigned(row, "approver", p.user_id)
    else:
        raise _conflict(f"Cannot send back a {row['status']} reconciliation", "it goes back from prepared or reviewed")
    tx.execute(_OPENED, _key(row))
    new = _reload(tx, row)
    _event(tx, new, "send_back", p.user_id, note=reason, detail={"from": row["status"], "auto_rule": row["auto_rule"]})
    _audit(tx, p.user_id, "send_back", new, request_id, reason=reason, previous=row["status"])
    return new


def reopen(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    *,
    p: Principal,
    reason: str,
    request_id: str | None,
) -> RowMapping:
    """The controller reopens a reconciliation that has moved on, a certified one included."""
    _turn(tx, entity_id, period)
    row = one(tx, entity_id, period, profile_id, lock=True)
    if row["status"] == "open":
        raise _conflict("The reconciliation is already open")
    tx.execute(_OPENED, _key(row))
    new = _reload(tx, row)
    _event(tx, new, "reopen", p.user_id, note=reason, detail={"from": row["status"], "auto_rule": row["auto_rule"]})
    _audit(tx, p.user_id, "reopen", new, request_id, reason=reason, previous=row["status"])
    return new


def reassign(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    *,
    p: Principal,
    preparer: str | None,
    reviewer: str | None,
    approver: str | None,
    request_id: str | None,
) -> RowMapping:
    """Give a reconciliation that isn't certified new people; each must hold the close's role in the entity."""
    _turn(tx, entity_id, period)
    row = one(tx, entity_id, period, profile_id, lock=True)
    if row["status"] == "certified":
        raise _conflict("A certified reconciliation can't be reassigned", "reopen it first")
    if approver is not None and row["risk"] != "high":
        raise _invalid("Only a high-risk reconciliation has an approver", f"{profile_id} is {row['risk']} risk")
    people = {
        "preparer": preparer or row["preparer"],
        "reviewer": reviewer or row["reviewer"],
        "approver": approver or row["approver"],
    }
    named = [u for u in people.values() if u is not None]
    if len(set(named)) != len(named):
        raise _conflict("The preparer, the reviewer and the approver must be different people")
    wanted = ((preparer, Action.CLOSE_PREPARE), (reviewer, Action.CLOSE_REVIEW), (approver, Action.CLOSE_REVIEW))
    for user, action in wanted:
        if user is not None and not close_configs.holds(tx, user, action, entity_id):
            raise _invalid("The user can't take the reconciliation", f"{user} lacks {action} in {entity_id}")
    names = {"prep": people["preparer"], "rev": people["reviewer"], "appr": people["approver"]}
    tx.execute(_REASSIGNED, _key(row) | names)
    new = _reload(tx, row)
    detail = {k: [row[k], people[k]] for k in people if row[k] != people[k]}
    _event(tx, new, "reassign", p.user_id, detail=detail)
    _audit(tx, p.user_id, "reassign", new, request_id, **detail)
    return new


# ---------------------------------------------------------------------------------------------- the close's check


def check(conn: Connection, entity_id: str, period: str) -> tuple[bool, dict[str, Any]]:
    """The ``reconciliations_certified`` check: every reconciliation the active profiles make due is generated, and
    every generated one is certified on a GL balance read after the ledger last changed. Postgres only."""
    found = close_configs.active_recon_profiles(conn)
    rows = list(conn.execute(_GENERATED, {"e": entity_id, "p": period}).mappings())
    changed = conn.execute(gate.LEDGER_CHANGED, {"e": entity_id}).scalar()
    due = [x.profile_id for x in found[0].due(entity_id, period)] if found else []
    missing = sorted(set(due) - {str(r["profile_id"]) for r in rows})
    reasons = gate.reconciliation_reasons(rows, changed)
    evidence: dict[str, Any] = {
        "due": len(due),
        "generated": len(rows),
        "certified": sum(1 for r in rows if r["status"] == "certified"),
        "not_generated": missing[:50],
        "reasons": reasons[:50],
    }
    if found is None and not rows:
        return False, evidence | {"reason": "no reconciliation profiles are active"}
    return not missing and not reasons, evidence
