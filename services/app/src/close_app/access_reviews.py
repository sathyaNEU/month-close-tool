"""Access reviews (Stage 11a, ADR-0024): every role assignment in scope, kept or revoked by someone accountable.

- **Opening** (``access.grant`` at GLOBAL, a platform admin): the review lists every role assignment active in its
  scopes (entities, or ``GLOBAL``) at that moment, one item each. One review is open at a time.
- **Deciding** (``access.review`` in the item's scope: an entity's controller, or a platform admin for ``GLOBAL``):
  keep, or revoke with a reason. Nobody decides their own access. A decision can change while the review is open.
- **Closing** (``access.grant`` at GLOBAL): only when every item is decided. It revokes the assignments marked for
  revocation in the same transaction, each recorded as ``access.revoke`` by the reviewer who decided it, and the
  review's record (who decided what, when, why) is part of the next evidence pack.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from typing import Any, Final

from sqlalchemy import Connection, RowMapping, text

from close_app import audit
from close_app.authz import GLOBAL, Action, holds
from close_app.errors import Denied, Problem
from close_app.identity import Principal

MAX_REASON: Final = 2000
_OPEN: Final = text("SELECT review_id FROM access_reviews WHERE status = 'open'")
_INSERT: Final = text(
    "INSERT INTO access_reviews (review_id, scopes, due_on, status, opened_by, items) "
    "VALUES (:id, :scopes, :due, 'open', :by, 0)"
)
_ITEMS_FROM_ASSIGNMENTS: Final = text(
    "INSERT INTO access_review_items (review_id, assignment_id, user_id, role, scope, granted_by, granted_at) "
    "SELECT :id, assignment_id, user_id, role, scope, granted_by, granted_at FROM role_assignments "
    "WHERE revoked_at IS NULL AND scope = ANY (:scopes)"
)
_COUNT: Final = text("UPDATE access_reviews SET items = :n WHERE review_id = :id")
_REVIEW: Final = text("SELECT * FROM access_reviews WHERE review_id = :id")
_REVIEW_LOCKED: Final = text("SELECT * FROM access_reviews WHERE review_id = :id FOR UPDATE")
_REVIEWS: Final = text("SELECT * FROM access_reviews ORDER BY opened_at DESC LIMIT 100")
_ITEMS: Final = text("SELECT * FROM access_review_items WHERE review_id = :id ORDER BY scope, user_id, role")
_ITEM_LOCKED: Final = text("SELECT * FROM access_review_items WHERE review_id = :id AND assignment_id = :a FOR UPDATE")
_DECIDE: Final = text(
    "UPDATE access_review_items SET decision = :d, reason = :why, decided_by = :by, decided_at = clock_timestamp(), "
    "row_version = row_version + 1 WHERE review_id = :id AND assignment_id = :a RETURNING *"
)
_UNDECIDED: Final = text("SELECT count(*) FROM access_review_items WHERE review_id = :id AND decision IS NULL")
_TO_REVOKE: Final = text(
    "SELECT * FROM access_review_items WHERE review_id = :id AND decision = 'revoke' ORDER BY scope, user_id, role"
)
_REVOKE: Final = text(
    "UPDATE role_assignments SET revoked_by = :by, revoked_at = clock_timestamp() "
    "WHERE assignment_id = :a AND revoked_at IS NULL RETURNING assignment_id"
)
_CLOSE: Final = text(
    "UPDATE access_reviews SET status = 'closed', closed_by = :by, closed_at = clock_timestamp(), revoked = :n, "
    "row_version = row_version + 1 WHERE review_id = :id RETURNING *"
)


def _entities(scopes: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted(s for s in scopes if s != GLOBAL))


def _require_admin(p: Principal, target: str) -> None:
    if not holds(p.assignments, Action.ACCESS_GRANT, GLOBAL):
        raise Denied(p.user_id, Action.ACCESS_GRANT.value, target=target)


def open_review(
    tx: Connection, scopes: Sequence[str], due_on: date, *, p: Principal, request_id: str | None
) -> uuid.UUID:
    """Open a review over ``scopes``: an item for every assignment active in them now. A 409 while one is open."""
    _require_admin(p, "access-reviews")
    if tx.execute(_OPEN).first() is not None:
        raise Problem(409, "An access review is already open", "close it before opening another", kind="conflict")
    review_id = uuid.uuid4()
    ordered = sorted(set(scopes))
    tx.execute(_INSERT, {"id": review_id, "scopes": ordered, "due": due_on, "by": p.user_id})
    items = tx.execute(_ITEMS_FROM_ASSIGNMENTS, {"id": review_id, "scopes": ordered}).rowcount
    tx.execute(_COUNT, {"id": review_id, "n": items})
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "access_review.open",
            entity_ids=_entities(ordered),
            target=f"access_review:{review_id}",
            payload={"scopes": ordered, "due_on": due_on.isoformat(), "items": items},
        ),
        request_id,
    )
    return review_id


def may_decide(p: Principal, item: RowMapping) -> bool:
    """Whether the caller may decide this item: access.review in its scope, and not their own access."""
    return item["user_id"] != p.user_id and holds(p.assignments, Action.ACCESS_REVIEW, str(item["scope"]))


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    return value.isoformat() if hasattr(value, "isoformat") else value


def summary_json(review: RowMapping) -> dict[str, Any]:
    out = {k: _plain(v) for k, v in review.items() if k != "items"}
    return out | {"scopes": list(review["scopes"]), "item_count": review["items"]}


def visible(p: Principal, item: RowMapping) -> bool:
    """Whether the caller sees an item: a platform admin sees all; others, the items in scopes they may read or
    review access in."""
    scope = str(item["scope"])
    return holds(p.assignments, Action.ACCESS_GRANT, GLOBAL) or any(
        holds(p.assignments, action, scope) for action in (Action.ACCESS_READ, Action.ACCESS_REVIEW)
    )


def review_json(review: RowMapping, items: Sequence[RowMapping], p: Principal) -> dict[str, Any]:
    return summary_json(review) | {
        "undecided": sum(1 for i in items if i["decision"] is None),
        "items": [
            {**{k: _plain(v) for k, v in i.items()}, "may_decide": review["status"] == "open" and may_decide(p, i)}
            for i in items
            if visible(p, i)
        ],
    }


def get(tx: Connection, review_id: uuid.UUID) -> tuple[RowMapping, list[RowMapping]]:
    review = tx.execute(_REVIEW, {"id": review_id}).mappings().first()
    if review is None:
        raise Problem(404, "No such access review", str(review_id))
    return review, list(tx.execute(_ITEMS, {"id": review_id}).mappings())


def reviews(tx: Connection) -> list[RowMapping]:
    return list(tx.execute(_REVIEWS).mappings())


def decide(
    tx: Connection,
    review_id: uuid.UUID,
    assignment_id: uuid.UUID,
    decision: str,
    reason: str | None,
    *,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Keep an assignment, or mark it for revocation with a reason, while the review is open."""
    review = tx.execute(_REVIEW_LOCKED, {"id": review_id}).mappings().first()
    if review is None:
        raise Problem(404, "No such access review", str(review_id))
    item = tx.execute(_ITEM_LOCKED, {"id": review_id, "a": assignment_id}).mappings().first()
    if item is None:
        raise Problem(404, "No such item in the review", str(assignment_id))
    target = f"access:{item['user_id']}:{item['role']}:{item['scope']}"
    if not holds(p.assignments, Action.ACCESS_REVIEW, str(item["scope"])):
        raise Denied(p.user_id, Action.ACCESS_REVIEW.value, target=target)
    if item["user_id"] == p.user_id:
        raise Denied(p.user_id, Action.ACCESS_REVIEW.value, target=target, sod="nobody reviews their own access")
    if review["status"] != "open":
        raise Problem(409, "The access review is closed", str(review_id), kind="conflict")
    why = (reason or "").strip() or None
    if decision == "revoke" and why is None:
        raise Problem(422, "A revocation needs a reason", "say why the access should go")
    if why is not None and len(why) > MAX_REASON:
        raise Problem(422, "The reason is too long", f"at most {MAX_REASON} characters")
    row = (
        tx.execute(_DECIDE, {"id": review_id, "a": assignment_id, "d": decision, "why": why, "by": p.user_id})
        .mappings()
        .one()
    )
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            f"access_review.{decision}",
            entity_ids=_entities([str(item["scope"])]),
            target=target,
            payload={"review_id": str(review_id), "reason": why},
        ),
        request_id,
    )
    return row


def close_review(tx: Connection, review_id: uuid.UUID, *, p: Principal, request_id: str | None) -> RowMapping:
    """Close a fully decided review, revoking what its reviewers marked, each as decided."""
    _require_admin(p, f"access_review:{review_id}")
    review = tx.execute(_REVIEW_LOCKED, {"id": review_id}).mappings().first()
    if review is None:
        raise Problem(404, "No such access review", str(review_id))
    if review["status"] != "open":
        raise Problem(409, "The access review is closed", str(review_id), kind="conflict")
    undecided = int(tx.execute(_UNDECIDED, {"id": review_id}).scalar_one())
    if undecided:
        raise Problem(
            409, "The access review isn't decided yet", f"{undecided} items have no decision", kind="conflict"
        )
    revoked = 0
    for item in tx.execute(_TO_REVOKE, {"id": review_id}).mappings().all():
        if tx.execute(_REVOKE, {"a": item["assignment_id"], "by": item["decided_by"]}).first() is None:
            continue  # revoked since the review opened
        revoked += 1
        audit.append(
            tx,
            audit.Event(
                str(item["decided_by"]),
                "access.revoke",
                entity_ids=_entities([str(item["scope"])]),
                target=f"access:{item['user_id']}:{item['role']}:{item['scope']}",
                payload={"review_id": str(review_id), "reason": item["reason"]},
            ),
            request_id,
        )
    closed = tx.execute(_CLOSE, {"id": review_id, "by": p.user_id, "n": revoked}).mappings().one()
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "access_review.close",
            entity_ids=_entities(list(review["scopes"])),
            target=f"access_review:{review_id}",
            payload={"items": review["items"], "revoked": revoked},
        ),
        request_id,
    )
    return closed
