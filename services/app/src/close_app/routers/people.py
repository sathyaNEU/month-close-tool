"""The people directory over HTTP (Stage 9a).

    GET /people?ids=1001,1004    names for user ids, for showing who prepared or approved something

The directory holds the latest email and display name the proxy sent for each user id (``identity.remember``). A
caller sees themself, and anyone who holds or held a role in one of the caller's entities or at ``GLOBAL``: the
colleagues whose names appear on what the caller can see. Ids nobody can see are left out, not refused, so a page
showing an unknown id still renders.
"""

from __future__ import annotations

from typing import Annotated, Any, Final

from fastapi import APIRouter, Query, Request
from sqlalchemy import text

from close_app.api_models import PersonList, described
from close_app.authz import GLOBAL, access
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.guard import Caller

router = APIRouter(prefix="/api/v1")
MAX_IDS: Final = 200
_PEOPLE: Final = text(
    "SELECT p.user_id, p.email, p.display_name FROM people p WHERE p.user_id = ANY (:ids) AND (p.user_id = :me "
    "OR EXISTS (SELECT 1 FROM role_assignments r WHERE r.user_id = p.user_id AND r.scope = ANY (:scopes))) "
    "ORDER BY p.user_id"
)


@router.get("/people", openapi_extra=access("authenticated"), name="list_people", responses=described(PersonList))
def list_people(
    request: Request, p: Caller, ids: Annotated[str, Query(min_length=1, max_length=MAX_IDS * 256)]
) -> dict[str, Any]:
    """Names for up to 200 comma-separated user ids."""
    wanted = sorted({i.strip() for i in ids.split(",") if i.strip()})
    if not wanted or len(wanted) > MAX_IDS:
        raise Problem(422, "Ask for 1 to 200 user ids", kind="validation-failed")
    ctx: AppContext = request.app.state.ctx
    with ctx.engine.connect() as conn:
        rows = conn.execute(_PEOPLE, {"ids": wanted, "me": p.user_id, "scopes": [*sorted(p.entities), GLOBAL]})
        return {"items": [dict(r._mapping) for r in rows]}
