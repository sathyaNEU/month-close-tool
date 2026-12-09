"""Governance over HTTP: the audit log, the role catalog, role assignments and users (roadmap Backend API).

    GET  /audit-events                          events the caller may read, oldest first (``after`` = last seq)
    GET  /roles                                 the role catalog and each role's actions
    GET  /users                                 principals with their active assignments
    GET  /role-assignments                      active assignments (``user_id`` filter)
    POST /role-assignments                      grant (Idempotency-Key)
    POST /role-assignments/{id}:revoke          revoke (Idempotency-Key)

- **Audit events.** ``audit.read`` at ``GLOBAL`` shows every event, which a reviewer needs to check the hash chain
  end to end (you decided this at the Stage 4 sign-off). ``audit.read`` in an entity shows the events about that
  entity.
- **Access administration** is global. It needs ``access.read`` or ``access.grant`` at ``GLOBAL``, and nobody can
  grant a role to themselves.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, Final, Literal

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from close_app import access_reviews, audit, idempotency, leavers, paging
from close_app.api_models import (
    AccessReview,
    AccessReviewList,
    Assignment,
    AssignmentList,
    AuditEventList,
    ChainVerification,
    RevokedAssignment,
    RoleList,
    UserList,
    WorkspaceDirectory,
    described,
)
from close_app.authz import GLOBAL, POLICY, Action, Role, access, holds, holds_anywhere
from close_app.context import AppContext
from close_app.errors import Denied, Problem
from close_app.guard import Caller, deny, not_found, require
from close_app.logs import request_id_var

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header()]
SCOPE = r"^(GLOBAL|[A-Z0-9]{2,16})$"

_EVENTS = text(
    "SELECT seq, recorded_at, actor, action, outcome, entity_ids, target, request_id, payload FROM audit_events "
    "WHERE seq > :after AND (:everything OR entity_ids && CAST(:entities AS text[])) "
    "AND (CAST(:action AS text) IS NULL OR action = :action) AND (CAST(:actor AS text) IS NULL OR actor = :actor) "
    "ORDER BY seq LIMIT :limit"
)
_EVENTS_BACK = text(  # Stage 9c: newest first, the same filters
    "SELECT seq, recorded_at, actor, action, outcome, entity_ids, target, request_id, payload FROM audit_events "
    "WHERE seq < :before AND (:everything OR entity_ids && CAST(:entities AS text[])) "
    "AND (CAST(:action AS text) IS NULL OR action = :action) AND (CAST(:actor AS text) IS NULL OR actor = :actor) "
    "ORDER BY seq DESC LIMIT :limit"
)
VERIFY_SLICE: Final = 50_000  # events one verification request checks at most (Stage 9c)
_ASSIGNMENTS = (  # Stage 12a: paged and searched on the server; Stage 13c: with whether the grantee has left
    "SELECT a.assignment_id, a.user_id, a.role, a.scope, a.granted_by, a.granted_at, n.last_seen_on, n.gone_reason "
    "FROM role_assignments a LEFT JOIN people n ON n.user_id = a.user_id WHERE a.revoked_at IS NULL"
)
_FOUND = " AND (a.user_id ILIKE :q OR a.role ILIKE :q OR a.scope ILIKE :q OR n.display_name ILIKE :q)"
_ROLES_OF = text(
    "SELECT user_id, role, scope FROM role_assignments WHERE revoked_at IS NULL AND user_id = ANY (:ids) "
    "ORDER BY user_id, role, scope"
)
Search = Annotated[str | None, Query(min_length=1, max_length=paging.MAX_SEARCH, description="Text to find.")]
Limit = Annotated[int, Query(ge=1, le=500)]
Cursor = Annotated[str | None, Query(max_length=paging.MAX_CURSOR)]


class GrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=255, pattern=r"^[^\s,;]+$")
    role: Role
    scope: str = Field(pattern=SCOPE)


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


@router.get("/audit-events", openapi_extra=access(Action.AUDIT_READ), responses=described(AuditEventList))
def audit_events(
    request: Request,
    p: Caller,
    *,
    after: Annotated[int, Query(ge=0)] = 0,
    before: Annotated[int | None, Query(ge=1, description="Newest first, from the event before this one.")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    action: Annotated[str | None, Query(max_length=100)] = None,
    actor: Annotated[str | None, Query(max_length=255)] = None,
) -> dict[str, Any]:
    """Events the caller may read: oldest first after ``after``, or, with ``before`` (Stage 9c), newest first."""
    if not holds_anywhere(p.assignments, Action.AUDIT_READ):
        raise deny(p, Action.AUDIT_READ, "audit-events")
    if before is not None and after:
        raise Problem(422, "Give after or before, not both", kind="validation-failed")
    scopes = sorted({s for _, s in p.assignments if s != GLOBAL and holds(p.assignments, Action.AUDIT_READ, s)})
    params = {
        "after": after,
        "before": before,
        "limit": limit,
        "everything": holds(p.assignments, Action.AUDIT_READ, GLOBAL),
        "entities": scopes,
        "action": action,
        "actor": actor,
    }
    with _ctx(request).engine.connect() as conn:
        rows = conn.execute(_EVENTS if before is None else _EVENTS_BACK, params).mappings().all()
    items = [
        {
            **dict(r),
            "recorded_at": r["recorded_at"].isoformat(),
            "entity_ids": list(r["entity_ids"]),
        }
        for r in rows
    ]
    full = len(items) == limit
    return {
        "items": items,
        "next_after": items[-1]["seq"] if full and before is None else None,
        "next_before": items[-1]["seq"] if full and before is not None else None,
    }


@router.get(
    "/audit-chain/verification",
    openapi_extra=access(Action.AUDIT_READ),
    name="verify_audit_chain",
    responses=described(ChainVerification),
)
def verify_audit_chain(
    request: Request,
    p: Caller,
    *,
    after: Annotated[int, Query(ge=0)] = 0,
    prev: Annotated[str | None, Query(pattern=r"^[0-9a-f]{64}$")] = None,
    limit: Annotated[int, Query(ge=1, le=VERIFY_SLICE)] = VERIFY_SLICE,
) -> dict[str, Any]:
    """Check the audit chain from position ``after``, whose hash is ``prev`` (none at the start), for up to ``limit``
    events, recomputing every record and link (Stage 9c). The answer says where it stopped, so a client checks the
    whole chain a slice at a time. The whole chain needs ``audit.read`` at ``GLOBAL``."""
    _require_global(p, Action.AUDIT_READ, "audit-chain")
    if after > 0 and prev is None:
        raise Problem(
            422, "After the first slice, give prev: the hash where the last slice stopped", kind="validation-failed"
        )
    with _ctx(request).engine.connect() as conn:
        part = audit.verify_slice(conn, after=after, prev=bytes.fromhex(prev) if prev else audit.GENESIS, limit=limit)
    if after > part.head_seq:
        raise Problem(
            422, "The chain is shorter than that", f"its head is at {part.head_seq}", kind="validation-failed"
        )
    return {
        "head_seq": part.head_seq,
        "after": part.after,
        "checked_to": part.checked_to,
        "prev": part.prev.hex(),
        "events": part.events,
        "done": part.done,
        "ok": part.ok,
        "first_bad_seq": part.first_bad_seq,
        "reason": part.reason,
    }


@router.get("/roles", openapi_extra=access("authenticated"), responses=described(RoleList))
def roles(p: Caller) -> dict[str, Any]:  # noqa: ARG001 (signed-in principals only)
    return {"items": [{"role": r.value, "actions": sorted(a.value for a in POLICY[r])} for r in Role]}


def _require_global(p: Any, action: Action, target: str) -> None:
    require(p, action, None, target=target)


@router.get("/workspace-directory", openapi_extra=access(Action.ACCESS_READ), responses=described(WorkspaceDirectory))
def workspace_directory(request: Request, p: Caller) -> dict[str, Any]:
    """Stage 13c: whether the app could read the workspace's users at its last try. Without that, only dormant people
    are found among those with grants, not those the workspace says are gone. Why a read failed stays in the log."""
    _require_global(p, Action.ACCESS_READ, "workspace-directory")
    with _ctx(request).engine.connect() as conn:
        row = conn.execute(
            text("SELECT readable, users, refused, checked_at FROM workspace_directory WHERE id = 1")
        ).first()
    if row is None:
        return {"readable": None, "users": None, "refused": None, "checked_at": None}
    return {
        "readable": bool(row.readable),
        "users": row.users,
        "refused": row.refused,
        "checked_at": row.checked_at.isoformat(),
    }


@router.get("/users", openapi_extra=access(Action.ACCESS_READ), responses=described(UserList))
def users(request: Request, p: Caller, q: Search = None, limit: Limit = 100, cursor: Cursor = None) -> dict[str, Any]:
    """People who hold a role, by user id, a page at a time; ``q`` finds a part of an id or a name (Stage 12a)."""
    _require_global(p, Action.ACCESS_READ, "users")
    fp = paging.fingerprint(p.user_id, {"list": "users", "q": q})
    at = paging.position(cursor, fp, u=str)
    sql = (
        "SELECT DISTINCT a.user_id FROM role_assignments a LEFT JOIN people n ON n.user_id = a.user_id "
        "WHERE a.revoked_at IS NULL"
    )
    params: dict[str, Any] = {"n": limit + 1}
    if q is not None:
        sql, params["q"] = sql + " AND (a.user_id ILIKE :q OR n.display_name ILIKE :q)", paging.like(q)
    if at is not None:
        sql, params["cu"] = sql + " AND a.user_id > :cu", at["u"]
    with _ctx(request).engine.connect() as conn:
        ids = [str(u) for (u,) in conn.execute(text(sql + " ORDER BY a.user_id LIMIT :n"), params)]
        shown, next_cursor = paging.page(ids, limit, fp, lambda u: {"u": u})
        rows = conn.execute(_ROLES_OF, {"ids": shown}).mappings().all()
    by_user: dict[str, list[list[str]]] = {u: [] for u in shown}
    for r in rows:
        by_user[r["user_id"]].append([r["role"], r["scope"]])
    return {"items": [{"user_id": u, "roles": roles} for u, roles in by_user.items()], "next_cursor": next_cursor}


def _assignment_json(r: Any) -> dict[str, Any]:
    return {
        "assignment_id": str(r["assignment_id"]),
        "user_id": r["user_id"],
        "role": r["role"],
        "scope": r["scope"],
        "granted_by": r["granted_by"],
        "granted_at": r["granted_at"].isoformat(),
    }


@router.get("/role-assignments", openapi_extra=access(Action.ACCESS_READ), responses=described(AssignmentList))
def list_assignments(
    request: Request,
    p: Caller,
    *,
    user_id: Annotated[str | None, Query(max_length=255)] = None,
    q: Search = None,
    limit: Limit = 100,
    cursor: Cursor = None,
) -> dict[str, Any]:
    """Active assignments by user, role and scope, a page at a time; ``q`` finds a part of a user's id or name, a
    role or a scope (Stage 12a)."""
    _require_global(p, Action.ACCESS_READ, "role-assignments")
    fp = paging.fingerprint(p.user_id, {"list": "role-assignments", "user_id": user_id, "q": q})
    at = paging.position(cursor, fp, u=str, r=str, s=str)
    sql, params = _ASSIGNMENTS, dict[str, Any]({"n": limit + 1})
    if user_id is not None:
        sql, params["u"] = sql + " AND a.user_id = :u", user_id
    if q is not None:
        sql, params["q"] = sql + _FOUND, paging.like(q)
    if at is not None:
        sql += " AND (a.user_id, a.role, a.scope) > (:cu, :cr, :cs)"
        params |= {"cu": at["u"], "cr": at["r"], "cs": at["s"]}
    ctx = _ctx(request)
    with ctx.engine.connect() as conn:
        rows = conn.execute(text(sql + " ORDER BY a.user_id, a.role, a.scope LIMIT :n"), params).mappings().all()
    shown, next_cursor = paging.page(rows, limit, fp, lambda r: {"u": r["user_id"], "r": r["role"], "s": r["scope"]})
    days = ctx.settings.leavers_dormant_days
    return {
        "items": [_assignment_json(r) | leavers.marks(r, dormant_days=days) for r in shown],
        "next_cursor": next_cursor,
    }


def _entities(scope: str) -> tuple[str, ...]:
    return () if scope == GLOBAL else (scope,)


@router.post(
    "/role-assignments",
    status_code=201,
    openapi_extra=access(Action.ACCESS_GRANT),
    responses=described(Assignment, status=201),
)
def grant(request: Request, p: Caller, body: GrantBody, idempotency_key: IdempotencyKey = None) -> Any:  # noqa: ARG001
    _require_global(p, Action.ACCESS_GRANT, "role-assignments")
    target = f"access:{body.user_id}:{body.role.value}:{body.scope}"
    if body.user_id == p.user_id:
        raise Denied(p.user_id, Action.ACCESS_GRANT.value, target=target, sod="nobody can grant a role to themselves")

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        inserted = (
            tx.execute(
                text(
                    "INSERT INTO role_assignments (assignment_id, user_id, role, scope, granted_by) "
                    "VALUES (:id, :u, :r, :s, :by) ON CONFLICT (user_id, role, scope) WHERE revoked_at IS NULL "
                    "DO NOTHING RETURNING assignment_id, user_id, role, scope, granted_by, granted_at"
                ),
                {"id": uuid.uuid4(), "u": body.user_id, "r": body.role.value, "s": body.scope, "by": p.user_id},
            )
            .mappings()
            .first()
        )
        if inserted is None:
            raise Problem(409, "The role is already granted", target, kind="conflict")
        event = audit.Event(p.user_id, "access.grant", entity_ids=_entities(body.scope), target=target)
        audit.append(tx, event, request_id_var.get())
        return 201, _assignment_json(inserted), f"assignment:{inserted['assignment_id']}"

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.post(
    "/role-assignments/{assignment_id}:revoke",
    openapi_extra=access(Action.ACCESS_GRANT),
    responses=described(RevokedAssignment),
)
def revoke(request: Request, p: Caller, assignment_id: uuid.UUID, idempotency_key: IdempotencyKey = None) -> Any:  # noqa: ARG001
    _require_global(p, Action.ACCESS_GRANT, "role-assignments")

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = (
            tx.execute(
                text(
                    "UPDATE role_assignments SET revoked_by = :by, revoked_at = now() "
                    "WHERE assignment_id = :id AND revoked_at IS NULL "
                    "RETURNING assignment_id, user_id, role, scope, granted_by, granted_at"
                ),
                {"id": assignment_id, "by": p.user_id},
            )
            .mappings()
            .first()
        )
        if row is None:
            raise not_found(f"active assignment {assignment_id}")
        target = f"access:{row['user_id']}:{row['role']}:{row['scope']}"
        event = audit.Event(p.user_id, "access.revoke", entity_ids=_entities(row["scope"]), target=target)
        audit.append(tx, event, request_id_var.get())
        return 200, {**_assignment_json(row), "revoked_by": p.user_id}, f"assignment:{assignment_id}"

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, {"assignment_id": str(assignment_id)}, effect)


# ---------------------------------------------------------------------------------------------- access reviews (11a)


class OpenReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scopes: list[Annotated[str, Field(pattern=SCOPE)]] = Field(min_length=1, max_length=500)
    due_on: date


class DecideBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["keep", "revoke"]
    reason: str | None = Field(default=None, max_length=access_reviews.MAX_REASON)


@router.post(
    "/access-reviews",
    status_code=201,
    openapi_extra=access(Action.ACCESS_GRANT),
    name="open_access_review",
    responses=described(AccessReview, status=201),
)
def open_access_review(
    request: Request,
    p: Caller,
    body: OpenReviewBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        review_id = access_reviews.open_review(tx, body.scopes, body.due_on, p=p, request_id=request_id_var.get())
        return 201, _review_page(tx, p, review_id, days=_days(request)), f"access_review:{review_id}"

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/access-reviews",
    openapi_extra=access(Action.ACCESS_READ),
    name="list_access_reviews",
    responses=described(AccessReviewList),
)
def list_access_reviews(request: Request, p: Caller) -> dict[str, Any]:
    if not holds_anywhere(p.assignments, Action.ACCESS_READ):
        raise deny(p, Action.ACCESS_READ, "access-reviews")
    with _ctx(request).engine.connect() as conn:
        return {"items": [access_reviews.summary_json(r) for r in access_reviews.reviews(conn)]}


@router.get(
    "/access-reviews/{review_id}",
    openapi_extra=access(Action.ACCESS_READ),
    name="get_access_review",
    responses=described(AccessReview),
)
def get_access_review(
    request: Request,
    p: Caller,
    review_id: uuid.UUID,
    *,
    undecided: Annotated[bool, Query(description="Only the items still to decide.")] = False,
    limit: Limit = access_reviews.ITEMS_PAGE,
    cursor: Cursor = None,
) -> dict[str, Any]:
    """The review, with a page of the items the caller sees (Stage 12a): ``next_cursor``, sent back as ``cursor`` with
    the same ``undecided``, gives the next one."""
    if not holds_anywhere(p.assignments, Action.ACCESS_READ):
        raise deny(p, Action.ACCESS_READ, f"access_review:{review_id}")
    with _ctx(request).engine.connect() as conn:
        return _review_page(conn, p, review_id, undecided=undecided, limit=limit, cursor=cursor, days=_days(request))


def _days(request: Request) -> int:
    """Stage 13c: after how many days without a request a grantee is dormant."""
    return _ctx(request).settings.leavers_dormant_days


def _review_page(
    conn: Connection,
    p: Any,
    review_id: uuid.UUID,
    *,
    undecided: bool = False,
    limit: int = access_reviews.ITEMS_PAGE,
    cursor: str | None = None,
    days: int = leavers.DORMANT_DAYS,
) -> dict[str, Any]:
    fp = paging.fingerprint(p.user_id, {"list": "access-review", "id": str(review_id), "undecided": undecided})
    at = paging.position(cursor, fp, s=str, u=str, r=str)
    after = None if at is None else (at["s"], at["u"], at["r"])
    review, items, open_items = access_reviews.get(
        conn, review_id, p, undecided_only=undecided, limit=limit, after=after
    )
    shown, next_cursor = paging.page(items, limit, fp, lambda i: {"s": i["scope"], "u": i["user_id"], "r": i["role"]})
    groups = access_reviews.group_items(conn, review_id, p)
    if undecided:
        groups = [g for g in groups if g["decision"] is None]
    return access_reviews.review_json(
        review, shown, p, open_items, next_cursor=next_cursor, groups=groups, dormant_days=days
    )


@router.post(
    "/access-reviews/{review_id}/items/{assignment_id}:decide",
    openapi_extra=access(Action.ACCESS_REVIEW),
    name="decide_access_review_item",
    responses=described(AccessReview),
)
def decide_access_review_item(
    request: Request,
    p: Caller,
    *,
    review_id: uuid.UUID,
    assignment_id: uuid.UUID,
    body: DecideBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        access_reviews.decide(
            tx, review_id, assignment_id, body.decision, body.reason, p=p, request_id=request_id_var.get()
        )
        return 200, _review_page(tx, p, review_id, days=_days(request)), f"access_review:{review_id}"

    payload = {"review_id": str(review_id), "assignment_id": str(assignment_id), **body.model_dump(mode="json")}
    return idempotency.run_once(_ctx(request).engine, request, p.user_id, payload, effect)


@router.post(
    "/access-reviews/{review_id}/group-items/{assignment_id}:decide",
    openapi_extra=access(Action.ACCESS_REVIEW),
    name="decide_access_review_group_item",
    responses=described(AccessReview),
)
def decide_access_review_group_item(
    request: Request,
    p: Caller,
    *,
    review_id: uuid.UUID,
    assignment_id: uuid.UUID,
    body: DecideBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Stage 13a: keep a group's grant, or mark it for revocation with a reason."""

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        access_reviews.decide_group(
            tx, review_id, assignment_id, body.decision, body.reason, p=p, request_id=request_id_var.get()
        )
        return 200, _review_page(tx, p, review_id, days=_days(request)), f"access_review:{review_id}"

    payload = {"review_id": str(review_id), "group_item": str(assignment_id), **body.model_dump(mode="json")}
    return idempotency.run_once(_ctx(request).engine, request, p.user_id, payload, effect)


@router.post(
    "/access-reviews/{review_id}:close",
    openapi_extra=access(Action.ACCESS_GRANT),
    name="close_access_review",
    responses=described(AccessReview),
)
def close_access_review(
    request: Request,
    p: Caller,
    review_id: uuid.UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        access_reviews.close_review(tx, review_id, p=p, request_id=request_id_var.get())
        return 200, _review_page(tx, p, review_id, days=_days(request)), f"access_review:{review_id}"

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, {"review_id": str(review_id)}, effect)
