"""Roles granted to groups over HTTP (Stage 13a, ADR-0028).

GET  /group-role-assignments                       active group grants, a page at a time, found by group, role or scope
POST /group-role-assignments                       grant a role to a group, in a scope
POST /group-role-assignments/{id}:revoke           revoke one

Access administration is global, as for a person's grants. Nobody grants a role to a group they are in: that would
be granting it to themselves. So a grant needs the granter's own groups known (user authorization's token); an
administrator whose groups the app couldn't read is refused rather than trusted.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Final

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, RowMapping, text

from close_app import audit, idempotency, paging
from close_app.api_models import GroupAssignment, GroupAssignmentList, RevokedGroupAssignment, described
from close_app.authz import GLOBAL, Action, Role, access
from close_app.context import AppContext
from close_app.errors import Denied, Problem
from close_app.guard import Caller, not_found, require
from close_app.logs import request_id_var
from close_app.routers.governance import SCOPE

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]
GROUP: Final = r"^[^\s,;][^,;]{0,254}$"  # a group's name as the workspace shows it: no separators, one line

_LIST: Final = (
    "SELECT g.*, (SELECT count(*) FROM group_memberships m WHERE m.groups @> ARRAY[g.group_name] "
    "AND m.stands_until > clock_timestamp()) AS members_known "
    "FROM group_role_assignments g WHERE g.revoked_at IS NULL"
)
_INSERT: Final = text(
    "INSERT INTO group_role_assignments (assignment_id, group_name, role, scope, granted_by) "
    "VALUES (:id, :g, :r, :s, :by) ON CONFLICT (group_name, role, scope) WHERE revoked_at IS NULL "
    "DO NOTHING RETURNING *, 0 AS members_known"
)
_REVOKE: Final = text(
    "UPDATE group_role_assignments SET revoked_by = :by, revoked_at = clock_timestamp() "
    "WHERE assignment_id = :id AND revoked_at IS NULL RETURNING *, 0 AS members_known"
)


class GroupGrantBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group: str = Field(min_length=1, max_length=255, pattern=GROUP)
    role: Role
    scope: str = Field(pattern=SCOPE)


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


def _json(r: RowMapping) -> dict[str, Any]:
    return {
        "assignment_id": str(r["assignment_id"]),
        "group": r["group_name"],
        "role": r["role"],
        "scope": r["scope"],
        "granted_by": r["granted_by"],
        "granted_at": r["granted_at"].isoformat(),
        "members_known": int(r["members_known"]),
    }


def _entities(scope: str) -> tuple[str, ...]:
    return () if scope == GLOBAL else (scope,)


@router.get(
    "/group-role-assignments",
    openapi_extra=access(Action.ACCESS_READ),
    name="list_group_assignments",
    responses=described(GroupAssignmentList),
)
def list_group_assignments(
    request: Request,
    p: Caller,
    *,
    q: Annotated[str | None, Query(min_length=1, max_length=paging.MAX_SEARCH)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Active group grants by group, role and scope, a page at a time; ``q`` finds a part of a group's name, a role or
    a scope. Each says how many of the group's members the app counts now (their last read still stands)."""
    require(p, Action.ACCESS_READ, None, target="group-role-assignments")
    fp = paging.fingerprint(p.user_id, {"list": "group-role-assignments", "q": q})
    at = paging.position(cursor, fp, g=str, r=str, s=str)
    sql, params = _LIST, dict[str, Any]({"n": limit + 1})
    if q is not None:
        sql += " AND (g.group_name ILIKE :q OR g.role ILIKE :q OR g.scope ILIKE :q)"
        params["q"] = paging.like(q)
    if at is not None:
        sql += " AND (g.group_name, g.role, g.scope) > (:cg, :cr, :cs)"
        params |= {"cg": at["g"], "cr": at["r"], "cs": at["s"]}
    with _ctx(request).engine.connect() as conn:
        rows = conn.execute(text(sql + " ORDER BY g.group_name, g.role, g.scope LIMIT :n"), params).mappings().all()
    shown, next_cursor = paging.page(rows, limit, fp, lambda r: {"g": r["group_name"], "r": r["role"], "s": r["scope"]})
    return {"items": [_json(r) for r in shown], "next_cursor": next_cursor}


@router.post(
    "/group-role-assignments",
    status_code=201,
    openapi_extra=access(Action.ACCESS_GRANT),
    name="grant_group",
    responses=described(GroupAssignment, status=201),
)
def grant_group(request: Request, p: Caller, body: GroupGrantBody, idempotency_key: IdempotencyKey = None) -> Any:  # noqa: ARG001
    require(p, Action.ACCESS_GRANT, None, target="group-role-assignments")
    target = f"access:group:{body.group}:{body.role.value}:{body.scope}"
    if not p.groups_known:
        raise Problem(
            409,
            "Your groups aren't known",
            "a group can be granted a role only by someone whose own groups the app has read (user authorization)",
            kind="conflict",
        )
    if not p.groups_fresh:  # standing groups may be a day old: you may have joined the group since
        raise Problem(409, "Your groups couldn't be read just now", "try again in a minute", kind="conflict")
    if body.group in p.groups:
        raise Denied(p.user_id, Action.ACCESS_GRANT.value, target=target, sod="nobody grants a role to their own group")

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        params = {"id": uuid.uuid4(), "g": body.group, "r": body.role.value, "s": body.scope, "by": p.user_id}
        row = tx.execute(_INSERT, params).mappings().first()
        if row is None:
            raise Problem(409, "The role is already granted to the group", target, kind="conflict")
        event = audit.Event(p.user_id, "access.grant_group", entity_ids=_entities(body.scope), target=target)
        audit.append(tx, event, request_id_var.get())
        return 201, _json(row), f"group_assignment:{row['assignment_id']}"

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.post(
    "/group-role-assignments/{assignment_id}:revoke",
    openapi_extra=access(Action.ACCESS_GRANT),
    name="revoke_group",
    responses=described(RevokedGroupAssignment),
)
def revoke_group(request: Request, p: Caller, assignment_id: uuid.UUID, idempotency_key: IdempotencyKey = None) -> Any:  # noqa: ARG001
    require(p, Action.ACCESS_GRANT, None, target="group-role-assignments")

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = tx.execute(_REVOKE, {"id": assignment_id, "by": p.user_id}).mappings().first()
        if row is None:
            raise not_found(f"active group grant {assignment_id}")
        target = f"access:group:{row['group_name']}:{row['role']}:{row['scope']}"
        event = audit.Event(p.user_id, "access.revoke_group", entity_ids=_entities(row["scope"]), target=target)
        audit.append(tx, event, request_id_var.get())
        return 200, {**_json(row), "revoked_by": p.user_id}, f"group_assignment:{assignment_id}"

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, {"assignment_id": str(assignment_id)}, effect)
