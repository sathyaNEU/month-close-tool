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

from close_app import audit, leavers
from close_app.authz import GLOBAL, POLICY, Action, Role, holds
from close_app.errors import Denied, Problem
from close_app.identity import Principal

MAX_REASON: Final = 2000
ITEMS_PAGE: Final = 100  # Stage 12a: a review lists every assignment in scope, so its items come a page at a time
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
_ITEM_LOCKED: Final = text("SELECT * FROM access_review_items WHERE review_id = :id AND assignment_id = :a FOR UPDATE")
_DECIDE: Final = text(
    "UPDATE access_review_items SET decision = :d, reason = :why, decided_by = :by, decided_at = clock_timestamp(), "
    "row_version = row_version + 1 WHERE review_id = :id AND assignment_id = :a RETURNING *"
)
_UNDECIDED: Final = text(
    "SELECT (SELECT count(*) FROM access_review_items WHERE review_id = :id AND decision IS NULL) "
    "+ (SELECT count(*) FROM access_review_group_items WHERE review_id = :id AND decision IS NULL)"
)
# Stage 13a: the grants to groups in the review's scopes, an item each (a group's grants are few, so they come whole)
_GROUP_ITEMS_FROM_GRANTS: Final = text(
    "INSERT INTO access_review_group_items (review_id, assignment_id, group_name, role, scope, granted_by, granted_at) "
    "SELECT :id, assignment_id, group_name, role, scope, granted_by, granted_at FROM group_role_assignments "
    "WHERE revoked_at IS NULL AND scope = ANY (:scopes)"
)
_GROUP_COUNT: Final = text("UPDATE access_reviews SET group_items = :n WHERE review_id = :id")
_GROUP_ITEMS: Final = text(
    "SELECT i.*, (SELECT count(*) FROM group_memberships m WHERE m.groups @> ARRAY[i.group_name] "
    "AND m.stands_until > clock_timestamp()) AS members_known "
    "FROM access_review_group_items i WHERE i.review_id = :id ORDER BY i.scope, i.group_name, i.role"
)
_GROUP_ITEM_LOCKED: Final = text(
    "SELECT * FROM access_review_group_items WHERE review_id = :id AND assignment_id = :a FOR UPDATE"
)
_GROUP_DECIDE: Final = text(
    "UPDATE access_review_group_items SET decision = :d, reason = :why, decided_by = :by, "
    "decided_at = clock_timestamp(), row_version = row_version + 1 WHERE review_id = :id AND assignment_id = :a "
    "RETURNING *"
)
_GROUP_TO_REVOKE: Final = text(
    "SELECT * FROM access_review_group_items WHERE review_id = :id AND decision = 'revoke' "
    "ORDER BY scope, group_name, role"
)
_GROUP_REVOKE: Final = text(
    "UPDATE group_role_assignments SET revoked_by = :by, revoked_at = clock_timestamp() "
    "WHERE assignment_id = :a AND revoked_at IS NULL RETURNING assignment_id"
)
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
    group_items = tx.execute(_GROUP_ITEMS_FROM_GRANTS, {"id": review_id, "scopes": ordered}).rowcount
    tx.execute(_GROUP_COUNT, {"id": review_id, "n": group_items})
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "access_review.open",
            entity_ids=_entities(ordered),
            target=f"access_review:{review_id}",
            payload={"scopes": ordered, "due_on": due_on.isoformat(), "items": items, "group_items": group_items},
        ),
        request_id,
    )
    return review_id


def may_decide(p: Principal, item: RowMapping) -> bool:
    """Whether the caller may decide this item: access.review in its scope, and not their own access."""
    return item["user_id"] != p.user_id and holds(p.assignments, Action.ACCESS_REVIEW, str(item["scope"]))


def may_decide_group(p: Principal, item: RowMapping) -> bool:
    """Stage 13a: access.review in the item's scope, the caller's own groups freshly read, and not one of them: a member
    deciding their group's grant would be deciding their own access."""
    return (
        p.groups_fresh
        and item["group_name"] not in p.groups
        and holds(p.assignments, Action.ACCESS_REVIEW, str(item["scope"]))
    )


def group_items(tx: Connection, review_id: uuid.UUID, p: Principal) -> list[RowMapping]:
    """The review's group items the caller sees (the same scopes as a person's items), with their known members."""
    scopes = visible_scopes(p)
    return [i for i in tx.execute(_GROUP_ITEMS, {"id": review_id}).mappings() if scopes is None or i["scope"] in scopes]


_LEAVER_COLUMNS: Final = frozenset({"last_seen_on", "gone_reason", "last_groups"})


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    return value.isoformat() if hasattr(value, "isoformat") else value


def summary_json(review: RowMapping) -> dict[str, Any]:
    out = {k: _plain(v) for k, v in review.items() if k not in ("items", "group_items")}
    counts = {"item_count": review["items"], "group_item_count": review["group_items"]}  # Stage 13a: group grants
    return out | {"scopes": list(review["scopes"])} | counts


def visible(p: Principal, item: RowMapping) -> bool:
    """Whether the caller sees an item: a platform admin sees all; others, the items in scopes they may read or
    review access in."""
    scope = str(item["scope"])
    return holds(p.assignments, Action.ACCESS_GRANT, GLOBAL) or any(
        holds(p.assignments, action, scope) for action in (Action.ACCESS_READ, Action.ACCESS_REVIEW)
    )


def visible_scopes(p: Principal) -> list[str] | None:
    """The scopes whose items the caller sees (as :func:`visible`); None for all of them, a platform admin's."""
    if holds(p.assignments, Action.ACCESS_GRANT, GLOBAL):
        return None
    return sorted({s for r, s in p.assignments if POLICY[Role(r)] & {Action.ACCESS_READ, Action.ACCESS_REVIEW}})


def review_json(
    review: RowMapping,
    items: Sequence[RowMapping],
    p: Principal,
    undecided: int,
    *,
    next_cursor: str | None = None,
    groups: Sequence[RowMapping] = (),
    dormant_days: int = leavers.DORMANT_DAYS,
) -> dict[str, Any]:
    """A review with a page of the items the caller sees, and its group items; ``undecided`` counts all of the
    review's items, a person's and a group's. Each person's item says whether they have left (Stage 13c), with the
    groups the app last read for them."""
    is_open = review["status"] == "open"
    return summary_json(review) | {
        "undecided": undecided,
        "items": [
            {
                **{k: _plain(v) for k, v in i.items() if k not in _LEAVER_COLUMNS},
                **leavers.marks(i, dormant_days=dormant_days),
                "last_groups": sorted(i.get("last_groups") or []),
                "may_decide": is_open and may_decide(p, i),
            }
            for i in items
            if visible(p, i)
        ],
        "next_cursor": next_cursor,
        "group_items": [
            {
                **{k: _plain(v) for k, v in i.items() if k not in ("group_name", "members_known")},
                "group": i["group_name"],
                "members_known": int(i["members_known"]),
                "may_decide": is_open and may_decide_group(p, i),
            }
            for i in groups
        ],
    }


def get(
    tx: Connection,
    review_id: uuid.UUID,
    p: Principal,
    *,
    undecided_only: bool = False,
    limit: int = ITEMS_PAGE,
    after: tuple[str, str, str] | None = None,
) -> tuple[RowMapping, list[RowMapping], int]:
    """The review, up to ``limit + 1`` of the items the caller sees by scope, user and role (after ``after``), and
    how many of all its items are undecided."""
    review = tx.execute(_REVIEW, {"id": review_id}).mappings().first()
    if review is None:
        raise Problem(404, "No such access review", str(review_id))
    sql = (  # Stage 13c: with whether each grantee has left, and the groups the app last read for them
        "SELECT i.*, n.last_seen_on, n.gone_reason, m.groups AS last_groups "
        "FROM access_review_items i "
        "LEFT JOIN people n ON n.user_id = i.user_id LEFT JOIN group_memberships m ON m.user_id = i.user_id "
        "WHERE i.review_id = :id"
    )
    params: dict[str, Any] = {"id": review_id, "n": limit + 1}
    if (scopes := visible_scopes(p)) is not None:
        sql, params["scopes"] = sql + " AND i.scope = ANY (:scopes)", scopes
    if undecided_only:
        sql += " AND i.decision IS NULL"
    if after is not None:
        sql += " AND (i.scope, i.user_id, i.role) > (:cs, :cu, :cr)"
        params |= {"cs": after[0], "cu": after[1], "cr": after[2]}
    items = list(tx.execute(text(sql + " ORDER BY i.scope, i.user_id, i.role LIMIT :n"), params).mappings())
    return review, items, int(tx.execute(_UNDECIDED, {"id": review_id}).scalar_one())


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


def decide_group(
    tx: Connection,
    review_id: uuid.UUID,
    assignment_id: uuid.UUID,
    decision: str,
    reason: str | None,
    *,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """Stage 13a: keep a group's grant, or mark it for revocation with a reason, while the review is open."""
    review = tx.execute(_REVIEW_LOCKED, {"id": review_id}).mappings().first()
    if review is None:
        raise Problem(404, "No such access review", str(review_id))
    item = tx.execute(_GROUP_ITEM_LOCKED, {"id": review_id, "a": assignment_id}).mappings().first()
    if item is None:
        raise Problem(404, "No such group item in the review", str(assignment_id))
    target = f"access:group:{item['group_name']}:{item['role']}:{item['scope']}"
    if not holds(p.assignments, Action.ACCESS_REVIEW, str(item["scope"])):
        raise Denied(p.user_id, Action.ACCESS_REVIEW.value, target=target)
    if not p.groups_known:
        raise Problem(
            409,
            "Your groups aren't known",
            "a group's grant can be decided only by someone whose own groups the app has read (user authorization)",
            kind="conflict",
        )
    if not p.groups_fresh:  # standing groups may be a day old: they may have joined the group since
        raise Problem(409, "Your groups couldn't be read just now", "try again in a minute", kind="conflict")
    if item["group_name"] in p.groups:
        raise Denied(
            p.user_id, Action.ACCESS_REVIEW.value, target=target, sod="nobody reviews their own group's access"
        )
    if review["status"] != "open":
        raise Problem(409, "The access review is closed", str(review_id), kind="conflict")
    why = (reason or "").strip() or None
    if decision == "revoke" and why is None:
        raise Problem(422, "A revocation needs a reason", "say why the access should go")
    if why is not None and len(why) > MAX_REASON:
        raise Problem(422, "The reason is too long", f"at most {MAX_REASON} characters")
    params = {"id": review_id, "a": assignment_id, "d": decision, "why": why, "by": p.user_id}
    row = tx.execute(_GROUP_DECIDE, params).mappings().one()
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
    for item in tx.execute(_GROUP_TO_REVOKE, {"id": review_id}).mappings().all():  # Stage 13a
        if tx.execute(_GROUP_REVOKE, {"a": item["assignment_id"], "by": item["decided_by"]}).first() is None:
            continue  # revoked since the review opened
        revoked += 1
        audit.append(
            tx,
            audit.Event(
                str(item["decided_by"]),
                "access.revoke_group",
                entity_ids=_entities([str(item["scope"])]),
                target=f"access:group:{item['group_name']}:{item['role']}:{item['scope']}",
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
            payload={"items": review["items"], "group_items": review["group_items"], "revoked": revoked},
        ),
        request_id,
    )
    return closed
