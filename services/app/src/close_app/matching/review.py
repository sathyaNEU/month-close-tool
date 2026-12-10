"""Comments and exceptions on a match set's results (Stage 15b-3, ADR-0035).

- **Comments** on an item or a group, in an entity: who wrote what, and when, shown beside it. Anyone who commands or
  approves matching there may write one (``matching.command`` or ``matching.approve``); a reader of matching reads
  them. A comment names an item or a group the results have, and is never edited or deleted. Audited as
  ``matching.comment``.
- **Exceptions:** the items a match set left open past its threshold (``exception_after_days`` after their
  transaction date), as each run reports them (the oldest first). Settling a run (:func:`settle`) keeps one per item:
  new ones are ``open``; one the run had cleared, or whose item changed since a person resolved it, opens again; one
  a person resolved on the same item stays resolved. The items the run matched or voided resolve theirs.
  - A person with ``matching.command`` in the entity assigns an exception to someone who holds it there too, marks
    it ``investigating``, resolves it with a resolution, or opens it again. Each step is an audit event.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID

from sqlalchemy import Connection, RowMapping, text

from close_app import audit, paging
from close_app.authz import POLICY, Action
from close_app.errors import Problem
from close_app.guard import not_found
from close_app.identity import Principal
from close_contracts.matching_commands import RESULT_ID

if TYPE_CHECKING:  # the context starts the runs, which settle exceptions: imported where used
    from close_app.context import AppContext

log = logging.getLogger(__name__)
SETTLER: Final = "system:matching"
EXCEPTION_STATUSES: Final = ("open", "investigating", "resolved")
COMMENTS_SHOWN: Final = 500  # a target's comments, the oldest first
OWNER_ROLES: Final = sorted(r.value for r, actions in POLICY.items() if Action.MATCHING_COMMAND in actions)
_RESULT: Final = re.compile(RESULT_ID)
_CURRENCY: Final = re.compile(r"^[A-Z]{3}$")

# ---------------------------------------------------------------------------------------------- comments

_COMMENT: Final = text(
    "INSERT INTO matching_comments (comment_id, match_set_id, entity_id, item_id, group_id, body, author) "
    "VALUES (:id, :ms, :e, :item, :group, :body, :by) RETURNING *"
)
_ON_ITEM: Final = text(
    "SELECT * FROM matching_comments WHERE match_set_id = :ms AND entity_id = :e AND item_id = :t "
    "ORDER BY created_at, comment_id LIMIT :n"
)
_ON_GROUP: Final = text(
    "SELECT * FROM matching_comments WHERE match_set_id = :ms AND entity_id = :e AND group_id = :t "
    "ORDER BY created_at, comment_id LIMIT :n"
)


def plain(row: RowMapping) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, datetime | date):
            out[k] = v.isoformat()
        elif isinstance(v, UUID):
            out[k] = str(v)
        else:
            out[k] = v
    return out


def comment_target(match_set_id: str, item_id: str | None, group_id: str | None) -> str:
    return f"matching_item:{match_set_id}.{item_id}" if item_id else f"matching_group:{match_set_id}.{group_id}"


def check_target(
    ctx: AppContext, p: Principal, match_set_id: str, entity_id: str, *, item_id: str | None, group_id: str | None
) -> None:
    """The item or group the comment is on is one of the match set's results in the entity: a 404 otherwise."""
    from close_app.matching import results

    if item_id is not None:
        found = item_id in results.items_by_id(ctx, p, entity_id, match_set_id, [item_id])
    else:
        try:
            results.group(ctx, p, entity_id, match_set_id, str(group_id))
            found = True
        except Problem:
            found = False
    if not found:
        raise not_found(comment_target(match_set_id, item_id, group_id))


def add_comment(
    tx: Connection,
    *,
    p: Principal,
    match_set_id: str,
    entity_id: str,
    item_id: str | None,
    group_id: str | None,
    body: str,
    request_id: str | None,
) -> RowMapping:
    row = (
        tx.execute(
            _COMMENT,
            {
                "id": uuid.uuid4(),
                "ms": match_set_id,
                "e": entity_id,
                "item": item_id,
                "group": group_id,
                "body": body,
                "by": p.user_id,
            },
        )
        .mappings()
        .one()
    )
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "matching.comment",
            entity_ids=(entity_id,),
            target=comment_target(match_set_id, item_id, group_id),
            payload={"comment_id": str(row["comment_id"]), "length": len(body)},
        ),
        request_id,
    )
    return row


def comments(conn: Connection, match_set_id: str, entity_id: str, item_id: str | None, group_id: str | None) -> list[
    RowMapping
]:  # fmt: skip
    query, target = (_ON_ITEM, item_id) if item_id is not None else (_ON_GROUP, group_id)
    bound = {"ms": match_set_id, "e": entity_id, "t": target, "n": COMMENTS_SHOWN}
    return list(conn.execute(query, bound).mappings())


# ---------------------------------------------------------------------------------------------- exceptions

_FOUND: Final = text(
    """
    INSERT INTO matching_exceptions (exception_id, match_set_id, entity_id, item_id, item_version, role, currency,
                                     amount_minor, transaction_date, reference, found_run_id, last_run_id, status)
    VALUES (:id, :ms, :e, :item, :v, :role, :currency, :amount, :on, :ref, :run, :run, 'open')
    ON CONFLICT (match_set_id, entity_id, item_id) DO UPDATE SET
      status = CASE WHEN matching_exceptions.status = 'resolved' THEN 'open'
                    ELSE matching_exceptions.status END,
      resolution = CASE WHEN matching_exceptions.status = 'resolved' THEN NULL
                        ELSE matching_exceptions.resolution END,
      resolved_by = CASE WHEN matching_exceptions.status = 'resolved' THEN NULL
                         ELSE matching_exceptions.resolved_by END,
      resolved_at = CASE WHEN matching_exceptions.status = 'resolved' THEN NULL
                         ELSE matching_exceptions.resolved_at END,
      item_version = EXCLUDED.item_version, role = EXCLUDED.role, currency = EXCLUDED.currency,
      amount_minor = EXCLUDED.amount_minor, transaction_date = EXCLUDED.transaction_date,
      reference = EXCLUDED.reference,
      last_run_id = EXCLUDED.last_run_id, row_version = matching_exceptions.row_version + 1
    WHERE matching_exceptions.status <> 'resolved'
       OR matching_exceptions.resolved_by = :settler
       OR matching_exceptions.item_version <> EXCLUDED.item_version
    """
)
_CLEARED: Final = text(
    "UPDATE matching_exceptions SET status = 'resolved', resolution = :why, resolved_by = :settler, "
    "resolved_at = clock_timestamp(), last_run_id = :run, row_version = row_version + 1 "
    "WHERE match_set_id = :ms AND entity_id = :e AND item_id = ANY (:ids) AND status <> 'resolved'"
)
_ONE: Final = text("SELECT * FROM matching_exceptions WHERE exception_id = :id")
_ONE_LOCKED: Final = text("SELECT * FROM matching_exceptions WHERE exception_id = :id FOR UPDATE")
_OWNS: Final = text(
    "SELECT EXISTS (SELECT 1 FROM effective_roles WHERE user_id = :u AND scope = :e AND role = ANY (:r))"
)
_LIST: Final = (
    "SELECT * FROM matching_exceptions WHERE entity_id = ANY (:e) "
    "AND (CAST(:ms AS text) IS NULL OR match_set_id = :ms) "
    "AND (CAST(:st AS text[]) IS NULL OR status = ANY (CAST(:st AS text[]))) "
    "AND (CAST(:owner AS text) IS NULL OR owner = :owner) AND (NOT :unassigned OR owner IS NULL)"
)
_AFTER: Final = (
    " AND (transaction_date > CAST(:cd AS date) "
    "OR (transaction_date = CAST(:cd AS date) AND exception_id > CAST(:ci AS uuid)))"
)


def _found(entry: Any) -> dict[str, Any] | None:
    """An exception as the job's result line reports it, or None when it isn't well formed."""
    if not isinstance(entry, Mapping):
        return None
    item, version, role = entry.get("item_id"), entry.get("item_version"), entry.get("role")
    currency, amount, on = entry.get("currency"), entry.get("amount_minor"), entry.get("transaction_date")
    reference = entry.get("reference")
    try:
        day = date.fromisoformat(str(on))
    except ValueError:
        return None
    well_formed = (
        isinstance(item, str) and _RESULT.fullmatch(item) is not None
        and isinstance(version, int) and not isinstance(version, bool) and version >= 1
        and isinstance(role, str) and 0 < len(role) <= 8
        and isinstance(currency, str) and _CURRENCY.fullmatch(currency) is not None
        and isinstance(amount, int) and not isinstance(amount, bool) and abs(amount) < 2**63
        and (reference is None or (isinstance(reference, str) and len(reference) <= 200))
    )  # fmt: skip
    if not well_formed:
        return None
    return {
        "item": item,
        "v": version,
        "role": role,
        "currency": currency,
        "amount": amount,
        "on": day,
        "ref": reference,
    }


def settle(tx: Connection, run: RowMapping, result: Mapping[str, Any]) -> dict[str, int]:
    """Keep the exceptions a succeeded run reports, and resolve those of the items it matched or voided. Returns how
    many it found and resolved."""
    ms, entity, run_id = str(run["match_set_id"]), str(run["entity_id"]), run["run_id"]
    reported = result.get("exception_items") or []
    found = [f for f in (_found(e) for e in reported if isinstance(reported, list)) if f is not None]
    if isinstance(reported, list) and len(found) != len(reported):
        log.warning("run %s: %d malformed exceptions left out", run_id, len(reported) - len(found))
    for f in found:
        tx.execute(_FOUND, {"id": uuid.uuid4(), "ms": ms, "e": entity, "run": run_id, "settler": SETTLER, **f})
    cleared = [i for i in (result.get("cleared_items") or []) if isinstance(i, str) and _RESULT.fullmatch(i)]
    resolved = 0
    if cleared:
        why = f"the run {run_id} matched or voided the item"
        bound = {"why": why, "settler": SETTLER, "run": run_id, "ms": ms, "e": entity, "ids": cleared}
        resolved = int(tx.execute(_CLEARED, bound).rowcount)
    if found or resolved:
        audit.append(
            tx,
            audit.Event(
                SETTLER,
                "matching.exceptions",
                entity_ids=(entity,),
                target=f"matching_run:{run_id}",
                payload={"match_set_id": ms, "found": len(found), "resolved": resolved},
            ),
            None,
        )
    return {"found": len(found), "resolved": resolved}


def exception_target(exception_id: UUID | str) -> str:
    return f"matching_exception:{exception_id}"


def one_exception(conn: Connection, exception_id: UUID, *, lock: bool = False) -> RowMapping:
    row = conn.execute(_ONE_LOCKED if lock else _ONE, {"id": exception_id}).mappings().first()
    if row is None:
        raise not_found(exception_target(exception_id))
    return row


def page(
    conn: Connection,
    entities: Sequence[str],
    *,
    match_set_id: str | None,
    statuses: Sequence[str] | None,
    owner: str | None,
    unassigned: bool,
    fp: str,
    limit: int,
    cursor: str | None,
) -> tuple[list[RowMapping], str | None]:
    """A page of exceptions, the oldest item first, and the cursor after it when more follow."""
    at = paging.position(cursor, fp, d=str, i=str)
    sql = _LIST
    bound: dict[str, Any] = {
        "e": list(entities),
        "ms": match_set_id,
        "st": list(statuses) if statuses else None,
        "owner": owner,
        "unassigned": unassigned,
        "n": limit + 1,
    }
    if at is not None:
        sql, bound = sql + _AFTER, bound | {"cd": at["d"], "ci": at["i"]}
    rows = conn.execute(text(sql + " ORDER BY transaction_date, exception_id LIMIT :n"), bound).mappings().all()
    return paging.page(rows, limit, fp, lambda r: {"d": r["transaction_date"].isoformat(), "i": str(r["exception_id"])})


def _need(row: RowMapping, *statuses: str, verb: str) -> None:
    if row["status"] not in statuses:
        raise Problem(409, f"The exception can't be {verb}", f"it is {row['status']}", kind="conflict")


def _moved(
    tx: Connection, row: RowMapping, action: str, *, p: Principal, payload: dict[str, Any], request_id: str | None
) -> RowMapping:
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            f"matching.exception.{action}",
            entity_ids=(row["entity_id"],),
            target=exception_target(row["exception_id"]),
            payload={"match_set_id": row["match_set_id"], "item_id": row["item_id"], **payload},
        ),
        request_id,
    )
    return one_exception(tx, row["exception_id"])


def assign(tx: Connection, row: RowMapping, owner: str, *, p: Principal, request_id: str | None) -> RowMapping:
    """Give the exception to someone who commands matching in its entity."""
    _need(row, "open", "investigating", verb="assigned")
    if not tx.execute(_OWNS, {"u": owner, "e": row["entity_id"], "r": OWNER_ROLES}).scalar():
        raise Problem(
            422,
            "Not someone who works on matching here",
            f"{owner} doesn't hold matching.command in {row['entity_id']}",
            kind="validation-failed",
        )
    tx.execute(
        text(
            "UPDATE matching_exceptions SET owner = :o, assigned_by = :by, assigned_at = clock_timestamp(), "
            "row_version = row_version + 1 WHERE exception_id = :id"
        ),
        {"o": owner, "by": p.user_id, "id": row["exception_id"]},
    )
    return _moved(tx, row, "assign", p=p, payload={"owner": owner}, request_id=request_id)


def investigate(tx: Connection, row: RowMapping, *, p: Principal, request_id: str | None) -> RowMapping:
    _need(row, "open", verb="investigated")
    tx.execute(
        text(
            "UPDATE matching_exceptions SET status = 'investigating', row_version = row_version + 1 "
            "WHERE exception_id = :id"
        ),
        {"id": row["exception_id"]},
    )
    return _moved(tx, row, "investigate", p=p, payload={}, request_id=request_id)


def resolve(tx: Connection, row: RowMapping, resolution: str, *, p: Principal, request_id: str | None) -> RowMapping:
    _need(row, "open", "investigating", verb="resolved")
    tx.execute(
        text(
            "UPDATE matching_exceptions SET status = 'resolved', resolution = :why, resolved_by = :by, "
            "resolved_at = clock_timestamp(), row_version = row_version + 1 WHERE exception_id = :id"
        ),
        {"why": resolution, "by": p.user_id, "id": row["exception_id"]},
    )
    return _moved(tx, row, "resolve", p=p, payload={"resolution": resolution}, request_id=request_id)


def reopen(tx: Connection, row: RowMapping, *, p: Principal, request_id: str | None) -> RowMapping:
    _need(row, "resolved", verb="opened again")
    tx.execute(
        text(
            "UPDATE matching_exceptions SET status = 'open', resolution = NULL, resolved_by = NULL, "
            "resolved_at = NULL, row_version = row_version + 1 WHERE exception_id = :id"
        ),
        {"id": row["exception_id"]},
    )
    return _moved(tx, row, "reopen", p=p, payload={}, request_id=request_id)
