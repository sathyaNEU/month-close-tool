"""The people directory over HTTP (Stage 9a).

    GET /people?ids=1001,1004    names for user ids, for showing who prepared or approved something
    GET /people?q=ali             up to 20 people found by name, email or id (Stage 9c: picking a colleague)

The directory holds the latest email and display name the proxy sent for each user id (``identity.remember``). A
caller sees themself, and anyone who holds or held a role in one of the caller's entities or at ``GLOBAL``: the
colleagues whose names appear on what the caller can see. Ids nobody can see are left out, not refused, so a page
showing an unknown id still renders. An access administrator (``access.read`` at ``GLOBAL``) sees everyone who has
signed in, so a new colleague with no role yet can be found and given one.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from fastapi import APIRouter, Query, Request
from sqlalchemy import text

from close_app.api_models import PersonList, described
from close_app.authz import GLOBAL, Action, access, holds
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.guard import Caller

router = APIRouter(prefix="/api/v1")
MAX_IDS: Final = 200
MAX_FOUND: Final = 20
_PEOPLE: Final = text(
    "SELECT p.user_id, p.email, p.display_name FROM people p WHERE p.user_id = ANY (:ids) AND (:everyone "
    "OR p.user_id = :me OR EXISTS (SELECT 1 FROM role_assignments r WHERE r.user_id = p.user_id "
    "AND r.scope = ANY (:scopes)) OR EXISTS (SELECT 1 FROM effective_roles e WHERE e.user_id = p.user_id "
    "AND e.scope = ANY (:scopes))) ORDER BY p.user_id"
)
_FOUND: Final = text(  # the same visibility as _PEOPLE
    "SELECT p.user_id, p.email, p.display_name FROM people p WHERE (lower(p.display_name) LIKE :q ESCAPE '\\' "
    "OR lower(p.email) LIKE :q ESCAPE '\\' OR lower(p.user_id) LIKE :q ESCAPE '\\') AND (:everyone "
    "OR p.user_id = :me OR EXISTS (SELECT 1 FROM role_assignments r WHERE r.user_id = p.user_id "
    "AND r.scope = ANY (:scopes)) OR EXISTS (SELECT 1 FROM effective_roles e WHERE e.user_id = p.user_id "
    "AND e.scope = ANY (:scopes))) ORDER BY lower(p.display_name), p.user_id LIMIT :n"
)


def _like(text_: str) -> str:
    """A LIKE pattern matching ``text_`` anywhere, case aside, its wildcards taken literally."""
    escaped = text_.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@router.get("/people", openapi_extra=access("authenticated"), name="list_people", responses=described(PersonList))
def list_people(
    request: Request,
    p: Caller,
    ids: Annotated[str | None, Query(min_length=1, max_length=MAX_IDS * 256)] = None,
    q: Annotated[str | None, Query(min_length=2, max_length=100)] = None,
) -> dict[str, Any]:
    """Names for up to 200 comma-separated user ids, or up to 20 people whose name, email or id holds ``q``."""
    if (ids is None) == (q is None):
        raise Problem(422, "Give ids or q", kind="validation-failed")
    visible = {
        "me": p.user_id,
        "scopes": [*sorted(p.entities), GLOBAL],
        "everyone": holds(p.assignments, Action.ACCESS_READ, GLOBAL),
    }
    ctx: AppContext = request.app.state.ctx
    if q is not None:
        with ctx.engine.connect() as conn:
            rows = conn.execute(_FOUND, visible | {"q": _like(q.strip()), "n": MAX_FOUND})
            return {"items": [dict(r._mapping) for r in rows]}
    wanted = sorted({i.strip() for i in (ids or "").split(",") if i.strip()})
    if not wanted or len(wanted) > MAX_IDS:
        raise Problem(422, "Ask for 1 to 200 user ids", kind="validation-failed")
    with ctx.engine.connect() as conn:
        rows = conn.execute(_PEOPLE, visible | {"ids": wanted})
        return {"items": [dict(r._mapping) for r in rows]}
