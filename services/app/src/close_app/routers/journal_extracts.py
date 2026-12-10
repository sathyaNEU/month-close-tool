"""Journal file extracts over HTTP (Stage 16c-2, ADR-0042): the posted journals an ERP without a connector takes as
files.

    POST /journal-extracts                                make one of a period's waiting journals (journal.post)
    GET  /journal-extracts?entity_id=&period=             extracts, newest first, a page at a time
    GET  /journal-extracts/waiting?entity_id=&period=     what the next extract of the period would take
    GET  /journal-extracts/{extract_id}                   one extract, with the journals it holds
    GET  /journal-extracts/{extract_id}/download          its files made again, checked against its manifest, as a ZIP

Reading and downloading need ``journal.export``, as the journal population does (controllers and auditors). A
machine client takes posted journals from the ERP feed (``GET /gl/postings``, ``ledger.feed``). Making an extract and
each download are audited (``journal.extract``, ``journal.extract_download``), the download with its ZIP's SHA-256.
"""

from __future__ import annotations

import hashlib
from typing import Annotated, Any, Final
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from close_app import audit, erp, idempotency, paging
from close_app.api_models import (
    JournalExtract,
    JournalExtractDetail,
    JournalExtractList,
    JournalExtractWaiting,
    described,
)
from close_app.authz import Action, access
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.guard import Caller, not_found, require
from close_app.journals import extracts
from close_app.logs import request_id_var
from close_app.routers.journals import readable_entities
from close_contracts.config.journal_workflow import PERIOD
from close_contracts.config.journaling import ENTITY

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header()]
_LIST: Final = "SELECT * FROM journal_extracts WHERE entity_id = ANY (:e) AND (CAST(:p AS text) IS NULL OR period = :p)"
_AFTER: Final = (
    " AND (created_at < CAST(:ct AS timestamptz) "
    "OR (created_at = CAST(:ct AS timestamptz) AND extract_id > CAST(:ci AS uuid)))"
)


class ExtractBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    period: str = Field(pattern=PERIOD)


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


def _connector(ctx: AppContext, entity_id: str) -> bool:
    return ctx.erp is not None and erp.covers(ctx.settings, ctx.erp, entity_id)


def _no_period(entity_id: str, period: str) -> Problem:
    return Problem(404, "No such period", f"{entity_id} has no period {period}", kind="not-found")


@router.post(
    "/journal-extracts",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_POST),
    name="create_journal_extract",
    responses=described(JournalExtract, status=201),
)
def create_journal_extract(
    request: Request,
    p: Caller,
    body: ExtractBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """An extract of the period's posted journals the ERP hasn't answered for and no extract holds, in number order (at
    most 2,000 journals and 50,000 ledger lines: the next extract takes the rest)."""
    require(p, Action.JOURNAL_POST, [body.entity_id], target=f"journal_extracts:{body.entity_id}:{body.period}")
    ctx = _ctx(request)
    if _connector(ctx, body.entity_id):
        raise Problem(
            409,
            "This entity's journals go to the ERP through its connector",
            f"the ERP's connector sends {body.entity_id}'s posted journals: an extract would send them twice",
            kind="conflict",
        )

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        if not extracts.period_exists(tx, body.entity_id, body.period):
            raise _no_period(body.entity_id, body.period)
        made = extracts.create(tx, body.entity_id, body.period, actor=p.user_id)
        if made is None:
            raise Problem(
                409,
                "Nothing to extract",
                f"no posted journal of {body.entity_id} in {body.period} waits for the ERP outside an extract",
                kind="conflict",
            )
        extract, left = made
        audit.append(
            tx,
            audit.Event(
                p.user_id,
                "journal.extract",
                entity_ids=(body.entity_id,),
                target=f"journal_extract:{extract['extract_id']}",
                payload={
                    "period": body.period,
                    "journals": extract["journal_count"],
                    "lines": extract["line_count"],
                    "manifest_sha256": extract["manifest_sha256"],
                    "still_waiting": left.journals,
                },
            ),
            request_id_var.get(),
        )  # the chain's head is the transaction's last lock
        return 201, extract, f"journal_extract:{extract['extract_id']}"

    return idempotency.run_once(ctx.engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/journal-extracts",
    openapi_extra=access(Action.JOURNAL_EXPORT),
    name="list_journal_extracts",
    responses=described(JournalExtractList),
)
def list_journal_extracts(
    request: Request,
    p: Caller,
    *,
    entity_id: Annotated[str | None, Query(pattern=ENTITY)] = None,
    period: Annotated[str | None, Query(pattern=PERIOD)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Extracts in the caller's entities, newest first, a page at a time."""
    entities = readable_entities(p, Action.JOURNAL_EXPORT, entity_id)
    fp = paging.fingerprint(p.user_id, {"list": "journal-extracts", "entity_id": entity_id, "period": period})
    at = paging.position(cursor, fp, t=str, i=str)
    sql, params = _LIST, {"e": entities, "p": period, "n": limit + 1}
    if at is not None:
        sql, params = sql + _AFTER, params | {"ct": at["t"], "ci": at["i"]}
    with _ctx(request).engine.connect() as conn:
        rows = conn.execute(text(sql + " ORDER BY created_at DESC, extract_id LIMIT :n"), params).mappings().all()
    shown, next_cursor = paging.page(
        rows, limit, fp, lambda r: {"t": r["created_at"].isoformat(), "i": str(r["extract_id"])}
    )
    return {"items": [extracts.as_json(r) for r in shown], "next_cursor": next_cursor}


@router.get(
    "/journal-extracts/waiting",
    openapi_extra=access(Action.JOURNAL_EXPORT),
    name="journal_extract_waiting",
    responses=described(JournalExtractWaiting),
)
def journal_extract_waiting(
    request: Request,
    p: Caller,
    entity_id: Annotated[str, Query(pattern=ENTITY)],
    period: Annotated[str, Query(pattern=PERIOD)],
) -> dict[str, Any]:
    """What the next extract of the period would take, all of it however many extracts that needs."""
    require(p, Action.JOURNAL_EXPORT, [entity_id], target=f"journal_extracts:{entity_id}:{period}")
    ctx = _ctx(request)
    with ctx.engine.connect() as conn:
        if not extracts.period_exists(conn, entity_id, period):
            raise _no_period(entity_id, period)
        found = extracts.waiting(conn, entity_id, period)
    return {
        "entity_id": entity_id,
        "period": period,
        "journals": found.journals,
        "lines": found.lines,
        "connector": _connector(ctx, entity_id),
    }


@router.get(
    "/journal-extracts/{extract_id:uuid}",
    openapi_extra=access(Action.JOURNAL_EXPORT),
    name="get_journal_extract",
    responses=described(JournalExtractDetail),
)
def get_journal_extract(request: Request, p: Caller, extract_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        row = extracts.load(conn, extract_id)
        if row is None:
            raise not_found(f"journal extract {extract_id}")
        require(p, Action.JOURNAL_EXPORT, [row["entity_id"]], target=f"journal_extract:{extract_id}")
        held = extracts.held(conn, extract_id)
    return extracts.as_json(row) | {
        "journals": [
            {
                "journal_id": str(j["journal_id"]),
                "number": int(j["number"]),
                "revision": int(j["revision"]),
                "content_hash": j["content_hash"],
            }
            for j in held
        ]
    }


@router.get(
    "/journal-extracts/{extract_id:uuid}/download",
    openapi_extra=access(Action.JOURNAL_EXPORT),
    name="download_journal_extract",
    response_class=Response,
    responses={
        200: {"content": {"application/zip": {}}, "description": "The extract's files and manifest (a ZIP)"},
    },
)
def download_journal_extract(request: Request, p: Caller, extract_id: UUID) -> Response:
    """The extract's files, made again from its record in one snapshot and checked against its manifest; a journal or
    file that differs refuses it (409). The ZIP's SHA-256 is in ``X-Content-SHA256`` and in the audit event."""
    ctx = _ctx(request)
    with ctx.engine.connect() as conn:
        conn.execution_options(isolation_level="REPEATABLE READ")  # every file from one snapshot
        with conn.begin():
            row = extracts.load(conn, extract_id)
            if row is None:
                raise not_found(f"journal extract {extract_id}")
            require(p, Action.JOURNAL_EXPORT, [row["entity_id"]], target=f"journal_extract:{extract_id}")
            made = extracts.remake(conn, row)
    content = made.zip()
    digest = hashlib.sha256(content).hexdigest()
    with ctx.engine.begin() as tx:
        audit.append(
            tx,
            audit.Event(
                p.user_id,
                "journal.extract_download",
                entity_ids=(row["entity_id"],),
                target=f"journal_extract:{extract_id}",
                payload={"sha256": digest, "manifest_sha256": row["manifest_sha256"], "period": row["period"]},
            ),
            request_id_var.get(),
        )
    return Response(
        content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{extracts.filename(row)}"',
            "Cache-Control": "no-store",
            "X-Content-SHA256": digest,
        },
    )
