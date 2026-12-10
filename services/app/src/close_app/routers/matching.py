"""Transaction matching over HTTP (Stage 15a, ADR-0031).

    POST /matching/runs                             run a match set for an entity with the stand-in job
    GET  /matching/runs?entity_id=&match_set_id=    matching runs in the caller's entities, newest first, by page
    GET  /matching/runs/{run_id}                    one run and its outcome
    GET  /matching/catalog                          what the builders offer (Stage 15c)
    GET  /matching/sets                             the match set library: a card per match set, with its last runs

Starting a run needs ``matching.run`` in the entity (a match preparer or a controller); it is idempotent and audited.
Reading runs needs ``matching.read``, and a list covers only the caller's entities.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from close_app import idempotency, paging
from close_app.api_models import MatchingCatalog, MatchingRun, MatchingRunList, MatchSetLibrary, described
from close_app.authz import Action, access
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.guard import Caller, not_found, require, require_anywhere
from close_app.logs import request_id_var
from close_app.matching import runs
from close_app.matching.catalog import catalog
from close_app.matching.library import library
from close_app.routers.journals import readable_entities
from close_contracts.config.envelope import SLUG
from close_contracts.config.journaling import ENTITY

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header()]


class MatchingRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    match_set_id: str = Field(pattern=SLUG)
    entity_id: str = Field(pattern=ENTITY)


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


@router.post(
    "/matching/runs",
    status_code=202,
    openapi_extra=access(Action.MATCHING_RUN),
    name="start_matching",
    responses=described(MatchingRun, status=202),
)
def start_matching(
    request: Request,
    p: Caller,
    body: MatchingRunBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Run the match set's active version for the entity: new items, open ones, those in transit and pending
    suggestions go through its pass rules; matched items stay as they are."""
    require(p, Action.MATCHING_RUN, [body.entity_id], target=f"matching:{body.match_set_id}.{body.entity_id}")
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        try:
            run = runs.start(
                tx, ctx.coordinator, body.match_set_id, body.entity_id, p=p, request_id=request_id_var.get()
            )
        except KeyError:
            raise Problem(503, "Matching isn't configured", "the match_ref job id is not set") from None
        return 202, runs.run_json(run), f"matching_run:{run['run_id']}"

    return idempotency.run_once(ctx.engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/matching/runs",
    openapi_extra=access(Action.MATCHING_READ),
    name="list_matching_runs",
    responses=described(MatchingRunList),
)
def list_matching_runs(
    request: Request,
    p: Caller,
    *,
    entity_id: Annotated[str | None, Query(pattern=ENTITY)] = None,
    match_set_id: Annotated[str | None, Query(pattern=SLUG)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Matching runs, newest first, a page at a time."""
    entities = readable_entities(p, Action.MATCHING_READ, entity_id)
    fp = paging.fingerprint(p.user_id, {"list": "matching-runs", "entity_id": entity_id, "match_set_id": match_set_id})
    with _ctx(request).engine.connect() as conn:
        rows, next_cursor = paging.recent(
            conn, "matching_runs", {"e": entities, "ms": match_set_id}, fp=fp, limit=limit, cursor=cursor
        )
        return {"items": [runs.run_json(r) for r in rows], "next_cursor": next_cursor}


@router.get(
    "/matching/runs/{run_id:uuid}",
    openapi_extra=access(Action.MATCHING_READ),
    name="get_matching_run",
    responses=described(MatchingRun),
)
def get_matching_run(request: Request, p: Caller, run_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM matching_runs WHERE run_id = :id"), {"id": run_id}).mappings().first()
    if row is None:
        raise not_found(f"matching run {run_id}")
    require(p, Action.MATCHING_READ, [row["entity_id"]], target=f"matching_run:{run_id}")
    return runs.run_json(row)


@router.get(
    "/matching/catalog",
    openapi_extra=access(Action.CONFIG_READ),
    name="matching_catalog",
    responses=described(MatchingCatalog),
)
def matching_catalog(p: Caller) -> dict[str, Any]:
    """What a data source can read and map to, the rule language's functions, and the choices of every part of a match
    set: what the builders offer, for anyone who reads configuration."""
    require_anywhere(p, Action.CONFIG_READ, target="matching:catalog")
    return catalog()


@router.get(
    "/matching/sets",
    openapi_extra=access(Action.CONFIG_READ),
    name="match_set_library",
    responses=described(MatchSetLibrary),
)
def match_set_library(request: Request, p: Caller) -> dict[str, Any]:
    """Every match set the caller may see, as a card: what its running version matches, the latest version's status,
    and its latest run in each of the caller's entities."""
    require_anywhere(p, Action.CONFIG_READ, target="matching:sets")
    with _ctx(request).engine.connect() as conn:
        return {"items": library(conn, p)}
