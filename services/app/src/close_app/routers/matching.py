"""Transaction matching over HTTP (Stage 15a, ADR-0031).

    POST /matching/runs                             run a match set for an entity with the stand-in job
    GET  /matching/runs?entity_id=&match_set_id=    matching runs in the caller's entities, newest first, by page
    GET  /matching/runs/{run_id}                    one run and its outcome
    GET  /matching/catalog                          what the builders offer (Stage 15c)
    GET  /matching/sets                             the match set library: a card per match set, with its last runs
    GET  /matching/sets/{id}/items?entity_id=       a match set's items, filtered, by page, with totals (Stage 15b)
    GET  /matching/sets/{id}/groups?entity_id=      its groups, the latest changed first
    GET  /matching/sets/{id}/groups/{group_id}      a group and its members
    GET  /matching/sets/{id}/items/{item_id}/history  an item and every move the runs made it
    POST /matching/sets/{id}/to-reconciliation      picked items made one reconciling item (Stage 15e-3)
    POST /matching/sets/{id}/to-journal             picked items drafted as a journal from a template
    GET  /matching/sets/{id}/items/{item_id}/links?entity_id=   what an item was handed on to
    POST /matching/sets/{id}/commands               a person's command on the results, applied by the next run (15b-2)
    GET  /matching/commands?entity_id=&match_set_id=&status=&mine=   commands, newest first, by page
    GET  /matching/commands/{command_id}            one command and its outcome
    POST /matching/commands/{command_id}:approve    a second person approves it (``:decline``: declines it)
    POST /matching/commands/{command_id}:cancel     the person who asked withdraws it before a run takes it
    GET  /matching/sets/{id}/comments?entity_id=&item_id=|group_id=   an item's or a group's comments (15b-3)
    POST /matching/sets/{id}/comments               a comment on an item or a group
    GET  /matching/exceptions?entity_id=&match_set_id=&status=&owner=   items left open too long, the oldest first
    GET  /matching/exceptions/{exception_id}        one exception
    POST /matching/exceptions/{exception_id}:assign  (and :investigate, :resolve, :reopen)
    POST /matching/sets/{id}/commands:batch         up to 100 commands, made together or not at all (Stage 15d)
    GET  /matching/sets/{id}/members?entity_id=&group_id=   the items of up to 100 groups, for commands in bulk
    GET  /matching/sets/{id}/views?entity_id=       the workspace's saved views: one's own and the shared ones
    POST /matching/sets/{id}/views                  save a view
    PUT  /matching/views/{view_id}                  change one's view (If-Match)
    POST /matching/views/{view_id}:remove           remove one's view (If-Match)
    GET  /matching/tables                           the tables registered from the workspace (Stage 15e-2)
    POST /matching/tables                           register one: its columns read from the workspace
    GET  /matching/tables/{name}                    one, with its columns
    POST /matching/tables/{name}:refresh            read its columns again (``:remove``: unregister it)
    POST /matching/uploads?data_source_id=&entity_id=   a file for an upload data source (Stage 15e-1)
    GET  /matching/uploads?entity_id=&data_source_id=   uploads, the newest first, by page
    GET  /matching/uploads/{upload_id}              one upload, and its ingest
    GET  /matching/uploads/{upload_id}/rejects.csv  its rejected rows, each with why

Starting a run needs ``matching.run`` in the entity (a match preparer or a controller); it is idempotent and audited.
Reading runs and results needs ``matching.read``, and a list covers only the caller's entities. A command needs
``matching.command`` (a match preparer or a controller); approving or declining one needs ``matching.approve`` (a
match approver or a controller), never the person who asked. A comment needs either; working on exceptions needs
``matching.command``. A reader of matching saves views of their own; sharing one needs ``matching.command`` or
``matching.approve``. Uploading a file needs ``matching.upload`` (match preparers, controllers and integration clients).
"""

from __future__ import annotations

import csv
import hashlib
import io
from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Header, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import Connection, text

from close_app import idempotency, paging
from close_app.api_models import (
    Journal,
    MatchingCatalog,
    MatchingCommandBatch,
    MatchingCommandList,
    MatchingComment,
    MatchingCommentList,
    MatchingException,
    MatchingExceptionList,
    MatchingGroupDetail,
    MatchingGroupPage,
    MatchingItemHistory,
    MatchingItemLinks,
    MatchingItemPage,
    MatchingMembers,
    MatchingRun,
    MatchingRunList,
    MatchingTable,
    MatchingTableList,
    MatchingTableRemoved,
    MatchingToReconciliation,
    MatchingUpload,
    MatchingUploadList,
    MatchingView,
    MatchingViewList,
    MatchingViewRemoved,
    MatchSetLibrary,
    ViewSpec,
    described,
)
from close_app.api_models import MatchingCommand as MatchingCommandOut
from close_app.authz import Action, access, allowed
from close_app.close import reconciliations as recons
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.guard import Caller, not_found, require, require_anywhere
from close_app.journals import store as journal_store
from close_app.journals import workflow as journal_workflow
from close_app.journals import xlsx
from close_app.journals.evidence import spreadsheet_safe
from close_app.journals.setup import active as journal_setup
from close_app.logs import request_id_var
from close_app.matching import commands, handoff, results, review, runs, uploads, views
from close_app.matching import tables as registered_tables
from close_app.matching.catalog import catalog
from close_app.matching.library import library
from close_app.routers.journals import check_if_match, readable_entities
from close_contracts.config.data_source import REGISTERED_TABLE
from close_contracts.config.envelope import SLUG
from close_contracts.config.journal_workflow import PERIOD
from close_contracts.config.journaling import ACCOUNT_CODE, ENTITY
from close_contracts.matching_commands import RESULT_ID, CommandKind, ItemRef, MatchingCommand

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header()]
IfMatch = Annotated[str | None, Header()]
MatchSetId = Annotated[str, Path(pattern=SLUG)]
ResultId = Annotated[str, Path(pattern=RESULT_ID)]  # an item's or a group's id, as a run wrote it
EntityId = Annotated[str, Query(pattern=ENTITY)]
PageSize = Annotated[int, Query(ge=1, le=500)]
Cursor = Annotated[str | None, Query(max_length=4096)]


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
                tx,
                ctx.coordinator,
                body.match_set_id,
                body.entity_id,
                requested_by=p.user_id,
                request_id=request_id_var.get(),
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
    set: what the builders offer, for anyone who reads configuration. The tables registered from the workspace are
    listed apart (``/matching/tables``), and a builder reads one table's columns when it picks it (Stage 15e-2)."""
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


# ---------------------------------------------------------------------------------------------- results (Stage 15b)


@router.get(
    "/matching/sets/{match_set_id}/items",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_items",
    responses=described(MatchingItemPage),
)
def matching_items(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    entity_id: EntityId,
    *,
    status: Annotated[
        list[Literal["open", "matched", "suggested", "in_transit", "held", "voided"]] | None, Query()
    ] = None,
    role: Annotated[Literal["a", "b", "c"] | None, Query()] = None,
    currency: Annotated[str | None, Query(pattern=r"^[A-Z]{3}$")] = None,
    from_date: date | None = None,
    to_date: date | None = None,
    min_amount: Annotated[int | None, Query(ge=-(2**62), le=2**62)] = None,
    max_amount: Annotated[int | None, Query(ge=-(2**62), le=2**62)] = None,
    reference: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    sort: results.ItemSort = "transaction_date",
    descending: bool = False,
    page_size: PageSize = 100,
    cursor: Cursor = None,
) -> dict[str, Any]:
    """A match set's items in the entity, as the latest run left them, with each item's current fields: filtered by
    status, side, currency, transaction dates (inclusive), amounts in minor units (inclusive) and the start of the
    reference; sorted, and read a page at a time. The first page also gives what the filter finds in all, by
    currency."""
    readable_entities(p, Action.MATCHING_READ, entity_id)
    which = results.ItemFilter(
        statuses=status or (),
        role=role,
        currency=currency,
        from_date=from_date,
        to_date=to_date,
        min_amount=min_amount,
        max_amount=max_amount,
        reference=reference,
    )
    page, totals = results.items(
        _ctx(request),
        p,
        entity_id,
        match_set_id,
        which,
        sort=sort,
        descending=descending,
        page_size=page_size,
        cursor=cursor,
    )
    return {"items": page.rows, "totals": totals, "next_cursor": page.next_cursor, "version": page.version}


@router.get(
    "/matching/sets/{match_set_id}/groups",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_groups",
    responses=described(MatchingGroupPage),
)
def matching_groups(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    entity_id: EntityId,
    *,
    status: Annotated[
        list[Literal["active", "pending", "confirmed", "rejected", "superseded", "unmatched", "broken"]] | None,
        Query(),
    ] = None,
    page_size: PageSize = 100,
    cursor: Cursor = None,
) -> dict[str, Any]:
    """A match set's groups in the entity, the latest changed first: ``pending`` are the suggestions waiting for a
    person, ``active`` and ``confirmed`` the matches that hold, and the rest those that ended."""
    readable_entities(p, Action.MATCHING_READ, entity_id)
    page = results.groups(_ctx(request), p, entity_id, match_set_id, status or (), page_size=page_size, cursor=cursor)
    return {"items": page.rows, "next_cursor": page.next_cursor, "version": page.version}


@router.get(
    "/matching/sets/{match_set_id}/groups/{group_id}",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_group",
    responses=described(MatchingGroupDetail),
)
def matching_group(
    request: Request, p: Caller, match_set_id: MatchSetId, group_id: ResultId, entity_id: EntityId
) -> dict[str, Any]:
    """A group and its members, each as the group holds it (the version matched, its side and amount), with its item
    as it is now."""
    readable_entities(p, Action.MATCHING_READ, entity_id)
    return results.group(_ctx(request), p, entity_id, match_set_id, group_id)


@router.get(
    "/matching/sets/{match_set_id}/items/{item_id}/history",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_item_history",
    responses=described(MatchingItemHistory),
)
def matching_item_history(
    request: Request, p: Caller, match_set_id: MatchSetId, item_id: ResultId, entity_id: EntityId
) -> dict[str, Any]:
    """An item as it is, and every move the match set's runs made it: from and to which status, in which group, why,
    and when."""
    readable_entities(p, Action.MATCHING_READ, entity_id)
    return results.history(_ctx(request), p, entity_id, match_set_id, item_id)


# ---------------------------------------------------------------------------------------------- hand-offs (15e-3)


class PickedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str = Field(pattern=RESULT_ID)
    item_version: int = Field(ge=1)


class ToReconciliationBody(BaseModel):
    """Picked items made one reconciling item on a reconciliation of the period in the entity."""

    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    period: str = Field(pattern=PERIOD)
    profile_id: str = Field(min_length=1, max_length=64)
    kind: Literal["timing", "adjustment"]
    description: str = Field(min_length=1, max_length=2000)
    expected_clear_on: date | None = None  # a timing item's day it is expected to clear
    items: list[PickedItem] = Field(min_length=1, max_length=handoff.MAX_PICKS)


class ToJournalBody(BaseModel):
    """Picked items drafted as a journal from a template: a line each to ``account``, and one to ``offset_account``."""

    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    template_id: str = Field(pattern=SLUG)
    accounting_date: date
    description: str = Field(default="", max_length=1000)
    account: str = Field(pattern=ACCOUNT_CODE)
    offset_account: str = Field(pattern=ACCOUNT_CODE)
    dimensions: dict[str, str] = Field(default_factory=dict, max_length=20)  # on the picks' lines
    offset_dimensions: dict[str, str] = Field(default_factory=dict, max_length=20)  # on the balancing line
    items: list[PickedItem] = Field(min_length=1, max_length=handoff.MAX_PICKS)


@router.post(
    "/matching/sets/{match_set_id}/to-reconciliation",
    status_code=201,
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="matching_to_reconciliation",
    responses=described(MatchingToReconciliation, status=201),
)
def matching_to_reconciliation(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    body: ToReconciliationBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Make the picked items one reconciling item of their total on a reconciliation of the period, linked to them:
    its preparer does it, who must also read matching in the entity. Each item is handed on once."""
    where = f"matching:{match_set_id}:{body.entity_id}"
    require(p, Action.CLOSE_PREPARE, [body.entity_id], target=where)
    readable_entities(p, Action.MATCHING_READ, body.entity_id)
    ctx = _ctx(request)
    payload = {"match_set_id": match_set_id} | body.model_dump(mode="json")
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored
    picked = handoff.read(ctx, p, body.entity_id, match_set_id, handoff.picks(i.model_dump() for i in body.items))

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row, item_id = handoff.to_reconciliation(
            tx,
            picked,
            period=body.period,
            profile_id=body.profile_id,
            kind=body.kind,
            description=body.description,
            expected_clear_on=body.expected_clear_on,
            p=p,
            request_id=request_id_var.get(),
        )
        out = {
            "reconciliation": recons.answer(tx, row, p),
            "recon_item_id": str(item_id),
            "items": len(picked.rows),
            "amount_minor": picked.total,
        }
        return 201, out, where

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


@router.post(
    "/matching/sets/{match_set_id}/to-journal",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="matching_to_journal",
    responses=described(Journal, status=201),
)
def matching_to_journal(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    body: ToJournalBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Draft a journal of the picked items from a journal template, linked to them: a journal preparer in the entity
    does it, who must also read matching there. The draft is validated, routed and approved as any other; each item
    is handed on once."""
    where = f"matching:{match_set_id}:{body.entity_id}"
    require(p, Action.JOURNAL_PREPARE, [body.entity_id], target=where)
    readable_entities(p, Action.MATCHING_READ, body.entity_id)
    ctx = _ctx(request)
    payload = {"match_set_id": match_set_id} | body.model_dump(mode="json")
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored
    picked = handoff.read(ctx, p, body.entity_id, match_set_id, handoff.picks(i.model_dump() for i in body.items))

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = handoff.to_journal(
            tx,
            journal_setup(tx),
            picked,
            template_id=body.template_id,
            accounting_date=body.accounting_date,
            description=body.description,
            account=body.account,
            offset_account=body.offset_account,
            dimensions=body.dimensions,
            offset_dimensions=body.offset_dimensions,
            p=p,
            request_id=request_id_var.get(),
        )
        out = journal_store.as_json(tx, row) | {"allowed_actions": journal_workflow.allowed_actions(tx, p, row)}
        return 201, out, journal_store.target(row)

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


@router.get(
    "/matching/sets/{match_set_id}/items/{item_id}/links",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_item_links",
    responses=described(MatchingItemLinks),
)
def matching_item_links(
    request: Request, p: Caller, match_set_id: MatchSetId, item_id: ResultId, entity_id: EntityId
) -> dict[str, Any]:
    """What an item was handed on to: reconciling items and journals, each with whether it still holds the item."""
    readable_entities(p, Action.MATCHING_READ, entity_id)
    with _ctx(request).engine.connect() as conn:
        found = [link for link in handoff.links(conn, match_set_id, item_id) if link["entity_id"] == entity_id]
    return {"items": found}


# ---------------------------------------------------------------------------------------------- commands (Stage 15b-2)


class CommandBody(BaseModel):
    """A command on the match set's results in one entity, naming the items as the person saw them."""

    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    kind: CommandKind
    group_id: str | None = Field(default=None, pattern=RESULT_ID)  # confirm, reject and unmatch name their group
    items: list[ItemRef] = Field(min_length=1, max_length=200)
    reason_code: str | None = Field(default=None, pattern=SLUG)
    comment: str = Field(default="", max_length=2000)


class DecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comment: str = Field(default="", max_length=2000)


def _command(match_set_id: str, body: CommandBody) -> MatchingCommand:
    try:
        return MatchingCommand.model_validate({**body.model_dump(mode="json"), "match_set_id": match_set_id})
    except ValidationError as exc:
        issues = [
            {"code": e["type"], "path": "/" + "/".join(map(str, e["loc"])), "message": e["msg"]} for e in exc.errors()
        ]
        raise Problem(422, "The command is invalid", kind="validation-failed", issues=issues) from None


@router.post(
    "/matching/sets/{match_set_id}/commands",
    status_code=201,
    openapi_extra=access(Action.MATCHING_COMMAND),
    name="create_matching_command",
    responses=described(MatchingCommandOut, status=201),
)
def create_matching_command(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    body: CommandBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Confirm or reject a suggestion, match items by hand, unmatch a live group, or hold or release items. The
    command names the items as the person saw them (each with its version), and is checked against the results as
    they are now: a 409 when something changed since. A match by hand is held to the match set's limits (a 422
    beyond them). A command that needs a second person waits for one; one ready to apply starts a run of the match
    set and entity, or waits for the run in progress. The run applies it, or refuses it when what it names changed."""
    require(p, Action.MATCHING_COMMAND, [body.entity_id], target=f"matching:{match_set_id}.{body.entity_id}")
    command = _command(match_set_id, body)
    ctx = _ctx(request)
    payload = body.model_dump(mode="json")
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored
    try:
        with ctx.engine.connect() as conn:
            match_set = commands.active_match_set(conn, match_set_id, body.entity_id)
        seen = commands.check(ctx, p, command, match_set)
    except Problem:  # the first of two duplicates may have committed since: answer as its replay
        if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
            return stored
        raise

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = commands.create(tx, ctx.coordinator, command, seen, p=p, request_id=request_id_var.get())
        return 201, commands.plain(row), commands.target(row["command_id"])

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


@router.get(
    "/matching/commands",
    openapi_extra=access(Action.MATCHING_READ),
    name="list_matching_commands",
    responses=described(MatchingCommandList),
)
def list_matching_commands(
    request: Request,
    p: Caller,
    *,
    entity_id: Annotated[str | None, Query(pattern=ENTITY)] = None,
    match_set_id: Annotated[str | None, Query(pattern=SLUG)] = None,
    status: Annotated[list[Literal[*commands.STATUSES]] | None, Query()] = None,  # type: ignore[valid-type]
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Commands in the caller's entities, newest first, a page at a time: of one match set, in some statuses (say
    ``awaiting_approval``, for an approver's queue), or only the caller's own."""
    entities = readable_entities(p, Action.MATCHING_READ, entity_id)
    fp = paging.fingerprint(
        p.user_id,
        {
            "list": "matching-commands",
            "entity_id": entity_id,
            "match_set_id": match_set_id,
            "status": status,
            "mine": mine,
        },
    )
    with _ctx(request).engine.connect() as conn:
        rows, next_cursor = commands.page(
            conn,
            entities,
            match_set_id=match_set_id,
            statuses=status,
            requested_by=p.user_id if mine else None,
            fp=fp,
            limit=limit,
            cursor=cursor,
        )
    return {"items": [commands.plain(r) for r in rows], "next_cursor": next_cursor}


def _visible(conn: Connection, p: Caller, command_id: UUID, action: Action, *, lock: bool = False) -> Any:
    row = commands.one(conn, command_id, lock=lock)
    require(p, action, [row["entity_id"]], target=commands.target(command_id))
    return row


@router.get(
    "/matching/commands/{command_id:uuid}",
    openapi_extra=access(Action.MATCHING_READ),
    name="get_matching_command",
    responses=described(MatchingCommandOut),
)
def get_matching_command(request: Request, p: Caller, command_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        return commands.plain(_visible(conn, p, command_id, Action.MATCHING_READ))


def _register_decision(verb: str) -> None:
    @router.post(
        f"/matching/commands/{{command_id:uuid}}:{verb}",
        openapi_extra=access(Action.MATCHING_APPROVE),
        name=f"{verb}_matching_command",
        responses=described(MatchingCommandOut),
    )
    def decide(
        request: Request,
        p: Caller,
        command_id: UUID,
        *,
        body: DecisionBody | None = None,
        idempotency_key: IdempotencyKey = None,  # noqa: ARG001
    ) -> Any:
        payload = (body or DecisionBody()).model_dump(mode="json")
        ctx = _ctx(request)

        def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
            row = _visible(tx, p, command_id, Action.MATCHING_APPROVE, lock=True)
            new = commands.decide(
                tx, ctx.coordinator, row, verb, p=p, comment=payload["comment"], request_id=request_id_var.get()
            )
            return 200, commands.plain(new), commands.target(command_id)

        return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)

    decide.__doc__ = (
        "A second person approves the command, which then waits for a run (and starts one when none is in progress)."
        if verb == "approve"
        else "A second person declines the command, with a comment saying why: it ends there."
    )


for _verb in ("approve", "decline"):
    _register_decision(_verb)


@router.post(
    "/matching/commands/{command_id:uuid}:cancel",
    openapi_extra=access(Action.MATCHING_COMMAND),
    name="cancel_matching_command",
    responses=described(MatchingCommandOut),
)
def cancel_matching_command(
    request: Request,
    p: Caller,
    command_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """The person who asked withdraws the command, while it waits for approval or for a run."""
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _visible(tx, p, command_id, Action.MATCHING_COMMAND, lock=True)
        cancelled = commands.cancel(tx, row, p=p, request_id=request_id_var.get())
        return 200, commands.plain(cancelled), commands.target(command_id)

    return idempotency.run_once(ctx.engine, request, p.user_id, {}, effect)


# ---------------------------------------------------------------------------------------------- comments (Stage 15b-3)


class CommentBody(BaseModel):
    """A comment on one item or one group of the match set's results in the entity."""

    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    item_id: str | None = Field(default=None, pattern=RESULT_ID)
    group_id: str | None = Field(default=None, pattern=RESULT_ID)
    body: str = Field(min_length=1, max_length=4000)

    @model_validator(mode="after")
    def _one(self) -> CommentBody:
        if (self.item_id is None) == (self.group_id is None):
            raise ValueError("a comment is on an item or on a group")
        return self


@router.get(
    "/matching/sets/{match_set_id}/comments",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_comments",
    responses=described(MatchingCommentList),
)
def matching_comments(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    entity_id: EntityId,
    *,
    item_id: Annotated[str | None, Query(pattern=RESULT_ID)] = None,
    group_id: Annotated[str | None, Query(pattern=RESULT_ID)] = None,
) -> dict[str, Any]:
    """An item's or a group's comments, the oldest first."""
    readable_entities(p, Action.MATCHING_READ, entity_id)
    if (item_id is None) == (group_id is None):
        raise Problem(422, "Name an item or a group", "item_id or group_id, one of them", kind="validation-failed")
    with _ctx(request).engine.connect() as conn:
        rows = review.comments(conn, match_set_id, entity_id, item_id, group_id)
    return {"items": [review.plain(r) for r in rows]}


@router.post(
    "/matching/sets/{match_set_id}/comments",
    status_code=201,
    openapi_extra=access(Action.MATCHING_COMMAND),
    name="add_matching_comment",
    responses=described(MatchingComment, status=201),
)
def add_matching_comment(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    body: CommentBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Comment on an item or a group of the match set's results: anyone who commands or approves matching in the
    entity. A comment is never edited or deleted."""
    target = review.comment_target(match_set_id, body.item_id, body.group_id)
    if body.entity_id not in p.entities:
        raise not_found(target)
    if not (
        allowed(p.assignments, Action.MATCHING_COMMAND, [body.entity_id])
        or allowed(p.assignments, Action.MATCHING_APPROVE, [body.entity_id])
    ):
        require(p, Action.MATCHING_COMMAND, [body.entity_id], target=target)  # refused, and audited as such
    ctx = _ctx(request)
    payload = body.model_dump(mode="json")
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored
    review.check_target(ctx, p, match_set_id, body.entity_id, item_id=body.item_id, group_id=body.group_id)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = review.add_comment(
            tx,
            p=p,
            match_set_id=match_set_id,
            entity_id=body.entity_id,
            item_id=body.item_id,
            group_id=body.group_id,
            body=body.body,
            request_id=request_id_var.get(),
        )
        return 201, review.plain(row), target

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


# ---------------------------------------------------------------------------------------------- exceptions (15b-3)


class AssignBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: str = Field(min_length=1, max_length=320)


class ResolveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    resolution: str = Field(min_length=1, max_length=2000)


@router.get(
    "/matching/exceptions",
    openapi_extra=access(Action.MATCHING_READ),
    name="list_matching_exceptions",
    responses=described(MatchingExceptionList),
)
def list_matching_exceptions(
    request: Request,
    p: Caller,
    *,
    entity_id: Annotated[str | None, Query(pattern=ENTITY)] = None,
    match_set_id: Annotated[str | None, Query(pattern=SLUG)] = None,
    status: Annotated[list[Literal["open", "investigating", "resolved"]] | None, Query()] = None,
    owner: Annotated[str | None, Query(min_length=1, max_length=320, description="a person, or me")] = None,
    unassigned: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Items left open past their match set's threshold, in the caller's entities, the oldest first: of one match
    set, in some statuses, someone's (``owner=me`` for the caller's own) or nobody's yet."""
    entities = readable_entities(p, Action.MATCHING_READ, entity_id)
    whose = p.user_id if owner == "me" else owner
    fp = paging.fingerprint(
        p.user_id,
        {"list": "matching-exceptions", "entity_id": entity_id, "match_set_id": match_set_id, "status": status,
         "owner": whose, "unassigned": unassigned},
    )  # fmt: skip
    with _ctx(request).engine.connect() as conn:
        rows, next_cursor = review.page(
            conn,
            entities,
            match_set_id=match_set_id,
            statuses=status,
            owner=whose,
            unassigned=unassigned,
            fp=fp,
            limit=limit,
            cursor=cursor,
        )
    return {"items": [review.plain(r) for r in rows], "next_cursor": next_cursor}


@router.get(
    "/matching/exceptions/{exception_id:uuid}",
    openapi_extra=access(Action.MATCHING_READ),
    name="get_matching_exception",
    responses=described(MatchingException),
)
def get_matching_exception(request: Request, p: Caller, exception_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        row = review.one_exception(conn, exception_id)
    require(p, Action.MATCHING_READ, [row["entity_id"]], target=review.exception_target(exception_id))
    return review.plain(row)


def _exception_step(request: Request, p: Caller, exception_id: UUID, payload: dict[str, Any], verb: str) -> Any:
    """Move an exception, in the transaction that keeps the request's idempotency key."""
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = review.one_exception(tx, exception_id, lock=True)
        target = review.exception_target(exception_id)
        require(p, Action.MATCHING_COMMAND, [row["entity_id"]], target=target)
        rid = request_id_var.get()
        if verb == "assign":
            owner = p.user_id if payload["owner"] == "me" else str(payload["owner"])
            new = review.assign(tx, row, owner, p=p, request_id=rid)
        elif verb == "investigate":
            new = review.investigate(tx, row, p=p, request_id=rid)
        elif verb == "resolve":
            new = review.resolve(tx, row, str(payload["resolution"]), p=p, request_id=rid)
        else:
            new = review.reopen(tx, row, p=p, request_id=rid)
        return 200, review.plain(new), target

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


@router.post(
    "/matching/exceptions/{exception_id:uuid}:assign",
    openapi_extra=access(Action.MATCHING_COMMAND),
    name="assign_matching_exception",
    responses=described(MatchingException),
)
def assign_matching_exception(
    request: Request,
    p: Caller,
    exception_id: UUID,
    body: AssignBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Give the exception to someone who commands matching in its entity (``me`` for oneself)."""
    return _exception_step(request, p, exception_id, body.model_dump(mode="json"), "assign")


@router.post(
    "/matching/exceptions/{exception_id:uuid}:investigate",
    openapi_extra=access(Action.MATCHING_COMMAND),
    name="investigate_matching_exception",
    responses=described(MatchingException),
)
def investigate_matching_exception(
    request: Request,
    p: Caller,
    exception_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Mark the exception as being looked into."""
    return _exception_step(request, p, exception_id, {}, "investigate")


@router.post(
    "/matching/exceptions/{exception_id:uuid}:resolve",
    openapi_extra=access(Action.MATCHING_COMMAND),
    name="resolve_matching_exception",
    responses=described(MatchingException),
)
def resolve_matching_exception(
    request: Request,
    p: Caller,
    exception_id: UUID,
    body: ResolveBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Resolve the exception, saying how."""
    return _exception_step(request, p, exception_id, body.model_dump(mode="json"), "resolve")


@router.post(
    "/matching/exceptions/{exception_id:uuid}:reopen",
    openapi_extra=access(Action.MATCHING_COMMAND),
    name="reopen_matching_exception",
    responses=described(MatchingException),
)
def reopen_matching_exception(
    request: Request,
    p: Caller,
    exception_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Open a resolved exception again."""
    return _exception_step(request, p, exception_id, {}, "reopen")


# ---------------------------------------------------------------------------------------------- the workspace (15d)


class BatchedCommand(BaseModel):
    """One command of a batch: a command's body, in the batch's entity."""

    model_config = ConfigDict(extra="forbid")
    kind: CommandKind
    group_id: str | None = Field(default=None, pattern=RESULT_ID)
    items: list[ItemRef] = Field(min_length=1, max_length=200)
    reason_code: str | None = Field(default=None, pattern=SLUG)
    comment: str = Field(default="", max_length=2000)


class CommandBatchBody(BaseModel):
    """Commands on the match set's results in one entity, made together or not at all."""

    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    commands: list[BatchedCommand] = Field(min_length=1, max_length=commands.BATCH)


def _batched(match_set_id: str, body: CommandBatchBody) -> list[MatchingCommand]:
    made, issues = [], []
    for i, one in enumerate(body.commands):
        try:
            made.append(
                MatchingCommand.model_validate(
                    {**one.model_dump(mode="json"), "entity_id": body.entity_id, "match_set_id": match_set_id}
                )
            )
        except ValidationError as exc:
            issues += [
                {"code": e["type"], "path": f"/commands/{i}/" + "/".join(map(str, e["loc"])), "message": e["msg"]}
                for e in exc.errors()
            ]
    if issues:
        raise Problem(422, "A command is invalid", kind="validation-failed", issues=issues)
    return made


@router.post(
    "/matching/sets/{match_set_id}/commands:batch",
    status_code=201,
    openapi_extra=access(Action.MATCHING_COMMAND),
    name="create_matching_commands",
    responses=described(MatchingCommandBatch, status=201),
)
def create_matching_commands(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    body: CommandBatchBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Up to 100 commands in one entity, checked together against the results as they are now, and made together: if
    one doesn't hold, none is made, and the answer names each that doesn't and why (``refusals``). Each is then what a
    single command is: approved first where it must be, and applied by the next run, which the batch starts once."""
    where = f"matching:{match_set_id}.{body.entity_id}"
    require(p, Action.MATCHING_COMMAND, [body.entity_id], target=where)
    batch = _batched(match_set_id, body)
    ctx = _ctx(request)
    payload = body.model_dump(mode="json")
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored
    try:
        with ctx.engine.connect() as conn:
            match_set = commands.active_match_set(conn, match_set_id, body.entity_id)
        seen = commands.check_batch(ctx, p, batch, match_set)
    except Problem:  # the first of two duplicates may have committed since: answer as its replay
        if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
            return stored
        raise

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        rows = commands.create_batch(tx, ctx.coordinator, batch, seen, p=p, request_id=request_id_var.get())
        return 201, {"items": [commands.plain(r) for r in rows]}, where

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


@router.get(
    "/matching/sets/{match_set_id}/members",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_members",
    responses=described(MatchingMembers),
)
def matching_members(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    entity_id: EntityId,
    group_id: Annotated[list[Annotated[str, Field(pattern=RESULT_ID)]], Query(min_length=1, max_length=100)],
) -> dict[str, Any]:
    """The items of up to 100 of the match set's groups in the entity, each with its version now: what commands on
    those groups name, made in bulk."""
    readable_entities(p, Action.MATCHING_READ, entity_id)
    return {"items": results.members_of(_ctx(request), p, entity_id, match_set_id, group_id)}


class ViewBody(BaseModel):
    """A view of the workspace: its name, whether everyone who reads the match set's results sees it, and what it
    keeps."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    shared: bool = False
    spec: ViewSpec


class NewViewBody(ViewBody):
    entity_id: str = Field(pattern=ENTITY)


def _may_share(p: Caller, entity_id: str, target: str) -> None:
    """Sharing a view needs ``matching.command`` or ``matching.approve`` in its entity."""
    if not (
        allowed(p.assignments, Action.MATCHING_COMMAND, [entity_id])
        or allowed(p.assignments, Action.MATCHING_APPROVE, [entity_id])
    ):
        require(p, Action.MATCHING_COMMAND, [entity_id], target=target)  # refused, and audited as such


@router.get(
    "/matching/sets/{match_set_id}/views",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_views",
    responses=described(MatchingViewList),
)
def matching_views(request: Request, p: Caller, match_set_id: MatchSetId, entity_id: EntityId) -> dict[str, Any]:
    """The caller's own views of the match set's workspace in the entity, and the shared ones, by name."""
    readable_entities(p, Action.MATCHING_READ, entity_id)
    with _ctx(request).engine.connect() as conn:
        rows = views.listed(conn, match_set_id, entity_id, p)
    return {"items": [views.plain(r) for r in rows]}


@router.post(
    "/matching/sets/{match_set_id}/views",
    status_code=201,
    openapi_extra=access(Action.MATCHING_READ),
    name="save_matching_view",
    responses=described(MatchingView, status=201),
)
def save_matching_view(
    request: Request,
    p: Caller,
    match_set_id: MatchSetId,
    body: NewViewBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Save a view of the workspace: the caller's own, which they may share with everyone who reads the match set's
    results in the entity. A person keeps 50 at most, each with a name of its own."""
    where = f"matching_views:{match_set_id}.{body.entity_id}"
    require(p, Action.MATCHING_READ, [body.entity_id], target=where)
    if body.shared:
        _may_share(p, body.entity_id, where)
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = views.save(
            tx,
            p=p,
            match_set_id=match_set_id,
            entity_id=body.entity_id,
            name=body.name,
            shared=body.shared,
            spec=body.spec,
            request_id=request_id_var.get(),
        )
        return 201, views.plain(row), views.target(row["view_id"])

    return idempotency.run_once(ctx.engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.put(
    "/matching/views/{view_id:uuid}",
    openapi_extra=access(Action.MATCHING_READ),
    name="change_matching_view",
    responses=described(MatchingView),
)
def change_matching_view(
    request: Request,
    p: Caller,
    view_id: UUID,
    body: ViewBody,
    if_match: Annotated[str | None, Header()] = None,  # noqa: ARG001 (read by check_if_match)
) -> JSONResponse:
    """Change one of the caller's views: its name, whether it is shared, and what it keeps."""
    with _ctx(request).engine.begin() as tx:
        row = views.one(tx, view_id, p, lock=True)
        require(p, Action.MATCHING_READ, [row["entity_id"]], target=views.target(view_id))
        views.owned(row, p)
        if body.shared and not row["shared"]:
            _may_share(p, row["entity_id"], views.target(view_id))
        check_if_match(request, views.etag(row))
        new = views.change(
            tx, row, p=p, name=body.name, shared=body.shared, spec=body.spec, request_id=request_id_var.get()
        )
        out = views.plain(new)
    return JSONResponse(out, headers={"ETag": views.etag(new)})


@router.post(
    "/matching/views/{view_id:uuid}:remove",
    openapi_extra=access(Action.MATCHING_READ),
    name="remove_matching_view",
    responses=described(MatchingViewRemoved),
)
def remove_matching_view(
    request: Request,
    p: Caller,
    view_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
    if_match: Annotated[str | None, Header()] = None,  # noqa: ARG001 (read by check_if_match)
) -> Any:
    """Remove one of the caller's views."""
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = views.one(tx, view_id, p, lock=True)
        require(p, Action.MATCHING_READ, [row["entity_id"]], target=views.target(view_id))
        views.owned(row, p)
        check_if_match(request, views.etag(row))
        return 200, views.remove(tx, row, p=p, request_id=request_id_var.get()), views.target(view_id)

    return idempotency.run_once(ctx.engine, request, p.user_id, {}, effect)


# ---------------------------------------------------------------------------------------------- tables (15e-2)


class TableBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    table_name: str = Field(pattern=REGISTERED_TABLE)  # catalog.schema.table


TableName = Annotated[str, Path(pattern=REGISTERED_TABLE)]


@router.get(
    "/matching/tables",
    openapi_extra=access(Action.CONFIG_READ),
    name="list_matching_tables",
    responses=described(MatchingTableList),
)
def list_matching_tables(request: Request, p: Caller) -> dict[str, Any]:
    """The tables registered from the workspace, by name, each with its column count: 200 at most, as administrators
    keep them."""
    require_anywhere(p, Action.CONFIG_READ, target="matching:tables")
    with _ctx(request).engine.connect() as conn:
        return {"items": [registered_tables.summary(r) for r in registered_tables.listed(conn)]}


@router.get(
    "/matching/tables/{table_name}",
    openapi_extra=access(Action.CONFIG_READ),
    name="get_matching_table",
    responses=described(MatchingTable),
)
def get_matching_table(request: Request, response: Response, p: Caller, table_name: TableName) -> dict[str, Any]:
    """A registered table with its columns as the workspace gave them, each with the rule language's type where the
    rules read it, and its ETag."""
    require_anywhere(p, Action.CONFIG_READ, target=registered_tables.target(table_name))
    with _ctx(request).engine.connect() as conn:
        row = registered_tables.one(conn, table_name)
    response.headers["ETag"] = registered_tables.etag(row)
    return registered_tables.plain(row)


@router.post(
    "/matching/tables",
    status_code=201,
    openapi_extra=access(Action.MATCHING_TABLES),
    name="register_matching_table",
    responses=described(MatchingTable, status=201),
)
def register_matching_table(
    request: Request,
    p: Caller,
    body: TableBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Register a table already in Databricks, so data sources may read it: its columns are read from the workspace
    first, and only a Delta table the app may read, outside the install's own catalog, is taken."""
    name = body.table_name
    require(p, Action.MATCHING_TABLES, None, target=registered_tables.target(name))
    ctx = _ctx(request)
    payload = {"table_name": name}
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored  # a replay never reads the workspace again
    columns = registered_tables.read_columns(ctx.tables, name)  # before the transaction: no connection held meanwhile

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = registered_tables.register(tx, name, columns, by=p.user_id, request_id=request_id_var.get())
        return 201, registered_tables.plain(row), registered_tables.target(name)

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


@router.post(
    "/matching/tables/{table_name}:refresh",
    openapi_extra=access(Action.MATCHING_TABLES),
    name="refresh_matching_table",
    responses=described(MatchingTable),
)
def refresh_matching_table(
    request: Request,
    p: Caller,
    table_name: TableName,
    if_match: IfMatch = None,  # noqa: ARG001 (read by check_if_match; declared for the API)
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Read a registered table's columns again, with its ETag."""
    require(p, Action.MATCHING_TABLES, None, target=registered_tables.target(table_name))
    ctx = _ctx(request)
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, {})) is not None:
        return stored
    with ctx.engine.connect() as conn:
        check_if_match(request, registered_tables.etag(registered_tables.one(conn, table_name)))
    columns = registered_tables.read_columns(ctx.tables, table_name)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = registered_tables.one(tx, table_name, lock=True)
        check_if_match(request, registered_tables.etag(row))
        new = registered_tables.refresh(tx, row, columns, by=p.user_id, request_id=request_id_var.get())
        return 200, registered_tables.plain(new), registered_tables.target(table_name)

    return idempotency.run_once(ctx.engine, request, p.user_id, {}, effect)


@router.post(
    "/matching/tables/{table_name}:remove",
    openapi_extra=access(Action.MATCHING_TABLES),
    name="remove_matching_table",
    responses=described(MatchingTableRemoved),
)
def remove_matching_table(
    request: Request,
    p: Caller,
    table_name: TableName,
    if_match: IfMatch = None,  # noqa: ARG001 (read by check_if_match; declared for the API)
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Unregister a table that no data source version still names (a 409 naming those that do), with its ETag."""
    require(p, Action.MATCHING_TABLES, None, target=registered_tables.target(table_name))
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = registered_tables.one(tx, table_name, lock=True)
        check_if_match(request, registered_tables.etag(row))
        removed = registered_tables.remove(tx, row, by=p.user_id, request_id=request_id_var.get())
        return 200, removed, registered_tables.target(table_name)

    return idempotency.run_once(ctx.engine, request, p.user_id, {}, effect)


# ---------------------------------------------------------------------------------------------- uploads (15e-1)


@router.post(
    "/matching/uploads",
    status_code=201,
    openapi_extra=access(Action.MATCHING_UPLOAD),
    name="upload_to_data_source",
    responses=described(MatchingUpload, status=201),
)
def upload_to_data_source(
    request: Request,
    p: Caller,
    *,
    data_source_id: Annotated[str, Query(pattern=SLUG)],
    entity_id: Annotated[str, Query(pattern=ENTITY)],
    body: Annotated[bytes, Body(media_type="text/csv")],
    file_name: Annotated[str | None, Query(max_length=255)] = None,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """A file of rows for an upload data source in an entity: CSV, or an XLSX workbook's first sheet, 10 MB and
    50,000 rows at most. Each row is checked against the source's file layout; the rejects are kept with why, and a
    file with no row accepted is refused (422). The accepted rows land in the lake by the upload_ref job, and each
    active match set that reads the source in the entity runs when they have."""
    where = f"matching_upload:{data_source_id}.{entity_id}"
    require(p, Action.MATCHING_UPLOAD, [entity_id], target=where)
    digest = hashlib.sha256(body).hexdigest()
    name = uploads.file_name(file_name)
    payload = {"data_source_id": data_source_id, "entity_id": entity_id, "sha256": digest, "file_name": name}
    ctx = _ctx(request)
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored  # a replay never reads the file again
    with ctx.engine.connect() as conn:
        source, version = uploads.active_source(conn, data_source_id)
    if entity_id not in p.entities:
        raise not_found(where)
    csv_body = body
    if request.headers.get("content-type", "").split(";")[0].strip().lower() == xlsx.CONTENT_TYPE:
        csv_body = xlsx.to_csv(body)  # before the transaction: no connection is held while it is parsed
    found = uploads.read(source, csv_body)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = uploads.record(
            tx,
            ctx.coordinator,
            source=source,
            version=version,
            entity_id=entity_id,
            name=name,
            sha256=digest,
            size=len(body),
            found=found,
            uploaded_by=p.user_id,
            request_id=request_id_var.get(),
        )
        return 201, uploads.plain(row), uploads.target(row["upload_id"])

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


@router.get(
    "/matching/uploads",
    openapi_extra=access(Action.MATCHING_READ),
    name="list_matching_uploads",
    responses=described(MatchingUploadList),
)
def list_matching_uploads(
    request: Request,
    p: Caller,
    *,
    entity_id: Annotated[str | None, Query(pattern=ENTITY)] = None,
    data_source_id: Annotated[str | None, Query(pattern=SLUG)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Uploads in the caller's entities, the newest first, a page at a time: of one data source, or of every one."""
    entities = readable_entities(p, Action.MATCHING_READ, entity_id)
    fp = paging.fingerprint(p.user_id, {"list": "matching-uploads", "entity_id": entity_id, "source": data_source_id})
    with _ctx(request).engine.connect() as conn:
        rows, next_cursor = uploads.page(conn, entities, source_id=data_source_id, fp=fp, limit=limit, cursor=cursor)
    return {"items": [uploads.plain(r) for r in rows], "next_cursor": next_cursor}


def _upload(conn: Connection, p: Caller, upload_id: UUID) -> Any:
    """An upload, for a reader of matching in its entity; or for whoever uploaded it, while they may still upload
    there: a feed that sends files (the integration client) reads how each landed, and its rejects."""
    row = uploads.one(conn, upload_id)
    if row["uploaded_by"] == p.user_id and allowed(p.assignments, Action.MATCHING_UPLOAD, [row["entity_id"]]):
        return row
    require(p, Action.MATCHING_READ, [row["entity_id"]], target=uploads.target(upload_id))
    return row


@router.get(
    "/matching/uploads/{upload_id:uuid}",
    openapi_extra=access(Action.MATCHING_READ),
    name="get_matching_upload",
    responses=described(MatchingUpload),
)
def get_matching_upload(request: Request, p: Caller, upload_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        return uploads.plain(_upload(conn, p, upload_id))


@router.get(
    "/matching/uploads/{upload_id:uuid}/rejects.csv",
    openapi_extra=access(Action.MATCHING_READ),
    name="matching_upload_rejects",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "the rejected rows, each with its line and why"}},
)
def matching_upload_rejects(request: Request, p: Caller, upload_id: UUID) -> Response:
    """The upload's rejected rows as CSV: each one's line in the file, and why it was rejected. A reason quotes the
    file, so one that starts like a spreadsheet formula gets a leading apostrophe (CWE-1236)."""
    with _ctx(request).engine.connect() as conn:
        _upload(conn, p, upload_id)
        found = uploads.rejects(conn, upload_id)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["line", "reason"])
    writer.writerows((line, spreadsheet_safe(reason)) for line, reason in found)
    headers = {"Content-Disposition": f'attachment; filename="rejects-{upload_id}.csv"'}
    return Response(out.getvalue(), media_type="text/csv", headers=headers)
