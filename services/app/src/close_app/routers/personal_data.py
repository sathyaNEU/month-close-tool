"""Personal data over HTTP (Stage 11d, ADR-0027).

    POST /personal-data/reveal              the values of tokens seen in one scope (pii.read there)
    POST /personal-data/search              the tokens whose values contain a text, in one scope (pii.read there)
    POST /personal-data/erasures            erase people's tokens from the vault (pii.erase at GLOBAL; Idempotency-Key)
    GET  /personal-data/erasures            the erasures, newest first (pii.erase at GLOBAL)
    GET  /personal-data/erasures/{run_id}   one erasure and how it ended

A reveal or a search is committed to the audit log, with tokens only, before its answer leaves, and no answer is
cached (every response is ``no-store``). A reveal or a search changes nothing, so it takes no Idempotency-Key: a
repeated one is another disclosure, recorded again.
"""

from __future__ import annotations

from typing import Annotated, Any, Final
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from close_app import idempotency, paging, pii
from close_app.api_models import Found, PiiErasure, PiiErasureList, Revealed, described
from close_app.authz import Action, access
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.guard import Caller, not_found, require
from close_app.logs import request_id_var
from close_platform.query.vault import MAX_FOUND, MAX_SEARCH, MAX_TOKENS, MIN_SEARCH

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header()]
SCOPE: Final = r"^(GLOBAL|[A-Z0-9]{2,16})$"
TOKEN_PATTERN: Final = r"^pii_[0-9a-f]{32}$"  # noqa: S105 (a token's format, close_contracts.personal.TOKEN_RE)
Token = Annotated[str, Field(pattern=TOKEN_PATTERN)]
CASE_HELP: Final = "the case or ticket this is for: never a person's name or details"


class RevealBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: str = Field(pattern=SCOPE)
    tokens: list[Token] = Field(min_length=1, max_length=MAX_TOKENS)
    case: str = Field(pattern=pii.CASE, description=CASE_HELP)


class SearchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: str = Field(pattern=SCOPE)
    value: str = Field(min_length=MIN_SEARCH, max_length=MAX_SEARCH)
    case: str = Field(pattern=pii.CASE, description=CASE_HELP)


class ErasureBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tokens: list[Token] = Field(min_length=1, max_length=MAX_TOKENS)
    case: str = Field(pattern=pii.CASE, description=CASE_HELP)


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


def _item(r: Any) -> dict[str, str]:
    return {"token": r.token, "source_column": r.source_column, "value": r.value}


@router.post(
    "/personal-data/reveal",
    openapi_extra=access(Action.PII_READ),
    name="reveal_personal_data",
    responses=described(Revealed),
)
def reveal(request: Request, p: Caller, body: RevealBody) -> dict[str, Any]:
    ctx = _ctx(request)
    found = pii.reveal(
        ctx.engine,
        ctx.vault,
        p,
        scope=body.scope,
        tokens=body.tokens,
        case=body.case,
        request_id=request_id_var.get(),
    )
    seen = {r.token for r in found}
    missing = [t for t in dict.fromkeys(body.tokens) if t not in seen]
    return {"scope": body.scope, "items": [_item(r) for r in found], "missing": missing}


@router.post(
    "/personal-data/search",
    openapi_extra=access(Action.PII_READ),
    name="search_personal_data",
    responses=described(Found),
)
def search(request: Request, p: Caller, body: SearchBody) -> dict[str, Any]:
    ctx = _ctx(request)
    found = pii.search(
        ctx.engine, ctx.vault, p, scope=body.scope, value=body.value, case=body.case, request_id=request_id_var.get()
    )
    return {"scope": body.scope, "items": [_item(r) for r in found], "limited": len(found) >= MAX_FOUND}


@router.post(
    "/personal-data/erasures",
    status_code=202,
    openapi_extra=access(Action.PII_ERASE),
    name="erase_personal_data",
    responses=described(PiiErasure, status=202),
)
def erase(
    request: Request,
    p: Caller,
    body: ErasureBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    require(p, Action.PII_ERASE, None, target="pii:erasures")
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        try:
            row = pii.request_erasure(
                tx, ctx.coordinator, p, tokens=body.tokens, case=body.case, request_id=request_id_var.get()
            )
        except KeyError:
            raise Problem(503, "Erasure isn't configured", "the pii_erase job id is not set") from None
        return 202, pii.erasure_json(row), f"pii_erasure:{row['run_id']}"

    return idempotency.run_once(ctx.engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/personal-data/erasures",
    openapi_extra=access(Action.PII_ERASE),
    name="list_erasures",
    responses=described(PiiErasureList),
)
def list_erasures(
    request: Request,
    p: Caller,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Erasures, newest first, a page at a time (Stage 12a)."""
    require(p, Action.PII_ERASE, None, target="pii:erasures")
    fp = paging.fingerprint(p.user_id, {"list": "erasures"})
    with _ctx(request).engine.connect() as conn:
        rows, next_cursor = paging.recent(conn, "pii_erasures", {}, fp=fp, limit=limit, cursor=cursor)
        return {"items": [pii.erasure_json(r) for r in rows], "next_cursor": next_cursor}


@router.get(
    "/personal-data/erasures/{run_id:uuid}",
    openapi_extra=access(Action.PII_ERASE),
    name="get_erasure",
    responses=described(PiiErasure),
)
def get_erasure(request: Request, p: Caller, run_id: UUID) -> dict[str, Any]:
    require(p, Action.PII_ERASE, None, target="pii:erasures")
    with _ctx(request).engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM pii_erasures WHERE run_id = :id"), {"id": run_id}).mappings().first()
    if row is None:
        raise not_found(f"erasure {run_id}")
    return pii.erasure_json(row)
