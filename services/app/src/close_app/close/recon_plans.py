"""Action plans on required adjustments (Stage 17c-1, ADR-0046): who books a reconciliation's required adjustment,
by when, and what they will do.

- **Setting a plan.** The reconciliation's preparer sets a plan on an adjustment it lists and hasn't linked to its
  journal, while the reconciliation is open: an owner who holds ``close.prepare`` in the entity, a due date on or after
  the day the item arose, and what will be done. Setting another withdraws the open one, so an item has one open plan
  at a time (a unique index holds it). The owner is notified in the app, and by email once a service is chosen.
- **Done.** The plan's owner, or the reconciliation's preparer, marks an open plan done with a note, whatever the
  reconciliation's status (an adjustment is often booked after its reconciliation is certified), while the period
  takes entries.
- **Carried.** An adjustment carried to the next period's reconciliation carries its open plan: a new plan names the
  one it came from, which is marked carried (``reconciliations.generate`` does it, with the items).
- **Overdue:** an open plan past its due date, by the database's date.
- **Lists.** A reconciliation's plans come with its detail (:func:`of`); an entity's, by due date (:func:`page`).
- **The record.** Plans are insert-only for the app's role but for closing one. Each move is in the reconciliation's
  history and the audit trail.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Final

from sqlalchemy import Connection, RowMapping, text

from close_app import close_configs
from close_app.authz import Action
from close_app.close.reconciliations import (
    _audit,
    _conflict,
    _event,
    _invalid,
    _key,
    _listed_item,
    _open_for_preparer,
    _plain,
    _touched,
    _turn,
    one,
)
from close_app.errors import Problem
from close_app.identity import Principal
from close_app.journals import notices
from close_platform.outbox import Outbox, OutboxEvent

KIND: Final = "action_plan"  # the owner's notification
FIELDS: Final = (
    "plan_id", "item_id", "entity_id", "period", "profile_id", "owner", "due_on", "action", "status", "carried_from",
    "created_by", "created_at", "closed_by", "closed_at", "closed_note",
)  # fmt: skip
STATES: Final = ("open", "overdue", "done", "all")
_TODAY: Final = text("SELECT current_date")
_OF: Final = text(
    "SELECT * FROM reconciliation_action_plans WHERE entity_id = :e AND period = :p AND profile_id = :r "
    "ORDER BY created_at, plan_id"
)
_OPEN_ON_ITEM: Final = text(
    "SELECT * FROM reconciliation_action_plans WHERE item_id = :i AND status = 'open' FOR UPDATE"
)
_INSERT: Final = text(
    "INSERT INTO reconciliation_action_plans (plan_id, item_id, entity_id, period, profile_id, owner, due_on, action, "
    "created_by) VALUES (:id, :i, :e, :p, :r, :owner, :due, :action, :by)"
)
_CLOSE: Final = text(
    "UPDATE reconciliation_action_plans SET status = :st, closed_by = :by, closed_at = clock_timestamp(), "
    "closed_note = :note WHERE plan_id = :id"
)
_LOCKED: Final = text("SELECT * FROM reconciliation_action_plans WHERE plan_id = :id FOR UPDATE")
_PAGE: Final = text(
    "SELECT a.*, r.name, r.account, r.currency, i.description AS item_description, i.amount_minor AS item_minor "
    "FROM reconciliation_action_plans a "
    "JOIN reconciliations r ON (r.entity_id, r.period, r.profile_id) = (a.entity_id, a.period, a.profile_id) "
    "JOIN reconciliation_items i ON i.item_id = a.item_id "
    "WHERE a.entity_id = :e "
    "AND (CAST(:st AS text) = 'all' OR (CAST(:st AS text) = 'open' AND a.status = 'open') "
    "  OR (CAST(:st AS text) = 'overdue' AND a.status = 'open' AND a.due_on < current_date) "
    "  OR (CAST(:st AS text) = 'done' AND a.status = 'done')) "
    "AND (CAST(:owner AS text) IS NULL OR a.owner = :owner) "
    "AND (CAST(:cd AS date) IS NULL OR (a.due_on, a.plan_id) > (CAST(:cd AS date), CAST(:cp AS uuid))) "
    "ORDER BY a.due_on, a.plan_id LIMIT :limit"
)


def today(tx: Connection) -> date:
    found: date = tx.execute(_TODAY).scalar_one()
    return found


def plan_json(plan: RowMapping, on: date) -> dict[str, Any]:
    """A plan, and whether it is overdue on ``on``."""
    out = {k: _plain(plan[k]) for k in FIELDS}
    return out | {"overdue": plan["status"] == "open" and plan["due_on"] < on}


def of(tx: Connection, entity_id: str, period: str, profile_id: str) -> list[dict[str, Any]]:
    """A reconciliation's plans, closed ones too, as they were set."""
    on = today(tx)
    return [plan_json(x, on) for x in tx.execute(_OF, {"e": entity_id, "p": period, "r": profile_id}).mappings()]


def set_plan(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    item_id: uuid.UUID,
    *,
    owner: str,
    due_on: date,
    action: str,
    p: Principal,
    request_id: str | None,
) -> tuple[RowMapping, uuid.UUID]:
    """Its preparer sets a plan on a required adjustment the open reconciliation lists, withdrawing the one it had."""
    row = _open_for_preparer(tx, entity_id, period, profile_id, p=p)
    item = _listed_item(tx, row, item_id)
    if item["kind"] != "adjustment":
        raise _conflict("Only a required adjustment has an action plan", f"the item is {item['kind']}")
    if item["journal_id"] is not None:
        why = f"journal {item['journal_id']} is linked to it: that journal is its plan"
        raise _conflict("The adjustment is linked to its journal", why)
    if due_on < item["arose_on"]:
        raise _invalid("A plan can't be due before its item arose", f"{due_on} is before {item['arose_on']}")
    if not close_configs.holds(tx, owner, Action.CLOSE_PREPARE, entity_id):
        raise _invalid("The owner can't take the plan", f"{owner} lacks {Action.CLOSE_PREPARE} in {entity_id}")
    replaced = tx.execute(_OPEN_ON_ITEM, {"i": item_id}).mappings().first()
    if replaced is not None:
        tx.execute(
            _CLOSE, {"st": "withdrawn", "by": p.user_id, "note": "replaced by a new plan", "id": replaced["plan_id"]}
        )
    plan_id = uuid.uuid4()
    tx.execute(
        _INSERT,
        _key(row) | {"id": plan_id, "i": item_id, "owner": owner, "due": due_on, "action": action, "by": p.user_id},
    )
    _notify(tx, row, plan_id, owner=owner, due_on=due_on, description=str(item["description"]))
    new = _touched(tx, row)
    detail = {
        "plan_id": str(plan_id),
        "item_id": str(item_id),
        "owner": owner,
        "due_on": due_on.isoformat(),
        "withdrew": None if replaced is None else str(replaced["plan_id"]),
    }
    _event(tx, new, "set_plan", p.user_id, note=action, detail=detail)
    _audit(tx, p.user_id, "set_plan", new, request_id, **detail)
    return new, plan_id


def _notify(tx: Connection, row: RowMapping, plan_id: uuid.UUID, *, owner: str, due_on: date, description: str) -> None:
    """Tell the owner, in the app and on the outbox for email (ADR-0043: nothing is sent until a service is chosen)."""
    message = f"{row['entity_id']} {row['account']} {row['name']}: an adjustment is yours to book by {due_on}"
    message = f"{message} ({description})"[:500]
    ref = f"{row['entity_id']}/{row['period']}/{row['profile_id']}"
    notice = notices.Notice(owner, KIND, f"{KIND}:{plan_id}", row["entity_id"], message, task_ref=ref)
    for notification_id, user_id in notices.notify_written(tx, [notice]):
        payload = {
            "notification_id": str(notification_id),
            "user_id": user_id,
            "kind": KIND,
            "entity_id": row["entity_id"],
            "reconciliation": ref,
            "message": message,
        }
        Outbox().publish(tx, OutboxEvent(uuid.uuid4(), notices.TOPIC, f"person:{user_id}", payload))


def done(
    tx: Connection,
    entity_id: str,
    period: str,
    profile_id: str,
    plan_id: uuid.UUID,
    *,
    note: str,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Its owner, or the reconciliation's preparer, marks an open plan of the reconciliation done."""
    _turn(tx, entity_id, period)
    row = one(tx, entity_id, period, profile_id, lock=True)
    plan = tx.execute(_LOCKED, {"id": plan_id}).mappings().first()
    if plan is None or (plan["entity_id"], plan["period"], plan["profile_id"]) != (entity_id, period, profile_id):
        raise Problem(404, "Not found", f"action plan {plan_id} of {profile_id}", kind="not-found")
    if plan["status"] != "open":
        raise _conflict(f"The plan is {plan['status']}", f"by {plan['closed_by']}: {plan['closed_note']}")
    if p.user_id not in (plan["owner"], row["preparer"]):
        why = f"its owner is {plan['owner']} and the reconciliation's preparer {row['preparer']}"
        raise _conflict("Only the plan's owner or the reconciliation's preparer marks it done", why)
    tx.execute(_CLOSE, {"st": "done", "by": p.user_id, "note": note, "id": plan_id})
    new = _touched(tx, row)
    detail = {"plan_id": str(plan_id), "item_id": str(plan["item_id"]), "owner": plan["owner"]}
    _event(tx, new, "plan_done", p.user_id, note=note, detail=detail)
    _audit(tx, p.user_id, "plan_done", new, request_id, **detail)
    return new


def page(
    tx: Connection,
    entity_id: str,
    *,
    state: str,
    owner: str | None,
    after: tuple[date, uuid.UUID] | None,
    limit: int,
) -> tuple[list[dict[str, Any]], tuple[date, uuid.UUID] | None]:
    """A page of an entity's plans by due date, and where the next page starts (None at the end)."""
    rows = (
        tx.execute(
            _PAGE,
            {
                "e": entity_id,
                "st": state,
                "owner": owner,
                "cd": None if after is None else after[0],
                "cp": None if after is None else after[1],
                "limit": limit + 1,
            },
        )
        .mappings()
        .all()
    )
    on = today(tx)
    items = [
        plan_json(r, on)
        | {
            "name": r["name"],
            "account": r["account"],
            "currency": r["currency"],
            "item_description": r["item_description"],
            "item_minor": int(r["item_minor"]),
        }
        for r in rows[:limit]
    ]
    last = rows[limit - 1] if len(rows) > limit else None
    return items, (None if last is None else (last["due_on"], last["plan_id"]))
