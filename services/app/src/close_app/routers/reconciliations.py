"""Account reconciliations over HTTP (Stage 8c, ADR-0023).

    GET  /reconciliations?entity_id=&period=                    a page of the period's reconciliations, by account
    GET  /reconciliations/summary?entity_id=&period=            counted by status and risk, and what isn't generated
    GET  /reconciliations/action-plans?entity_id=&state=        an entity's action plans by due date (Stage 17c-1)
    POST /reconciliations                                       generate the period's from the active profiles
    POST /reconciliations:refresh                               read every one's GL balance again (auto-certifying)
    POST /supporting/runs                                       start the supporting-balances job for an entity (8c-2)
    GET  /supporting/runs?entity_id=                            an entity's latest runs
    GET  /supporting/runs/{run_id}?period=                      one run, with its balances (a period's, if named)
    GET  /reconciliations/{entity_id}/{period}/{profile_id}     one, with its items, their ages and its history
    GET  .../{profile_id}/matching-items?section=               the match set's items its supporting balance counted
    POST .../{profile_id}:refresh                               its preparer reads its GL balance
    POST .../{profile_id}:support                               its preparer enters the supporting balance
    POST .../{profile_id}/items                                 its preparer lists a reconciling item
    POST .../{profile_id}/items/{item_id}:remove                and removes one
    POST .../{profile_id}/items/{item_id}:link                  and links one to its journal
    POST .../{profile_id}/schedule                              its preparer adds a schedule line (Stage 17b)
    POST .../{profile_id}/schedule/{line_id}:remove             and removes one
    POST .../{profile_id}/schedule/{line_id}:settle             and settles an accrual in a month up to the period
    POST .../{profile_id}/items/{item_id}/plan                  its preparer sets an adjustment's action plan (17c-1)
    POST .../{profile_id}/plans/{plan_id}:done                  its owner or the preparer marks one done
    POST .../{profile_id}:answer                                its preparer answers its checklist (Stage 17c-2)
    POST .../{profile_id}:prepare                               its preparer prepares it
    POST .../{profile_id}:review                                its reviewer reviews it (certifying, below high risk)
    POST .../{profile_id}:approve                               its approver certifies a high-risk one
    POST .../{profile_id}:send-back                             its reviewer or approver sends it back (a reason)
    POST .../{profile_id}:reopen                                the controller reopens it (a reason)
    POST .../{profile_id}:reassign                              the controller reassigns it

Reads need ``journal.read`` in the entity. Generating, refreshing the period's, starting a supporting-balances run,
reopening and reassigning need ``period.manage``; a reconciliation's own refresh, its supporting balance, its items,
its schedule, its action plans and preparing it ``close.prepare``; reviewing, approving and sending back
``close.review``. Acting on a reconciliation assigned to someone else is a 409. A refresh reads the GL before its
transaction, after the idempotent replay check, like 8b's checks.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, RowMapping
from starlette.convertors import Convertor, register_url_convertor

from close_app import idempotency, paging
from close_app.api_models import (
    GeneratedReconciliations,
    ItemAdded,
    LineAdded,
    PlanSet,
    ReconActionPlanPage,
    Reconciliation,
    ReconciliationDetail,
    ReconciliationPage,
    ReconciliationSummary,
    ReconMatchingItemPage,
    RefreshedReconciliations,
    SupportingRun,
    SupportingRunDetail,
    SupportingRunList,
    described,
)
from close_app.authz import Action, access
from close_app.close import matching_support, recon_days, recon_plans, reconciliations, supporting
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.guard import Caller, require
from close_app.identity import Principal
from close_app.logs import request_id_var
from close_app.routers import periods as _periods  # noqa: F401 (registers the period convertor first)
from close_app.routers.journals import readable_entities
from close_contracts.config.envelope import PRINCIPAL
from close_contracts.config.journal_workflow import PERIOD
from close_contracts.config.journaling import ENTITY, NAME
from close_contracts.config.reconciliation import MAX_MINOR, MAX_QUESTIONS, MAX_TERM_MONTHS, Answer, ItemKind


class ProfileConvertor(Convertor[str]):
    """A profile id, so ``.../cash_operating:prepare`` splits into the profile and the verb."""

    regex = r"[a-z][a-z0-9_]{0,40}"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("profile", ProfileConvertor())
router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header()]
Entity = Annotated[str, Query(pattern=ENTITY)]
Period = Annotated[str, Query(pattern=PERIOD)]
ONE = "/reconciliations/{entity_id}/{period:period}/{profile_id:profile}"
ITEM = ONE + "/items/{item_id:uuid}"
LINE = ONE + "/schedule/{line_id:uuid}"
PLAN = ONE + "/plans/{plan_id:uuid}"


class PeriodBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    period: str = Field(pattern=PERIOD)


class SupportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supporting_minor: int = Field(ge=-MAX_MINOR, le=MAX_MINOR)
    note: str = Field(min_length=1, max_length=4000, description="Where the balance comes from, and its document.")


class ItemBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: ItemKind
    description: str = Field(min_length=1, max_length=2000)
    reference: str = Field(default="", max_length=200)
    amount_minor: int = Field(ge=-MAX_MINOR, le=MAX_MINOR, description="Signed; never zero.")
    arose_on: date
    expected_clear_on: date | None = None
    journal_id: UUID | None = None


class LinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journal_id: UUID


class LineBody(BaseModel):
    """A schedule line (Stage 17b): a prepaid line names its term in ``months``; an accrual names ``expected_by``."""

    model_config = ConfigDict(extra="forbid")
    description: str = Field(min_length=1, max_length=2000)
    reference: str = Field(default="", max_length=200)
    amount_minor: int = Field(ge=1, le=MAX_MINOR, description="Positive: the schedule's sign comes from its kind.")
    starts: str = Field(pattern=PERIOD, description="A prepaid line's first month amortized; an accrual's month.")
    months: int | None = Field(default=None, ge=1, le=MAX_TERM_MONTHS, description="A prepaid line's term.")
    expected_by: str | None = Field(default=None, pattern=PERIOD, description="When an accrual is expected to settle.")


class PlanBody(BaseModel):
    """A required adjustment's action plan (Stage 17c-1)."""

    model_config = ConfigDict(extra="forbid")
    owner: str = Field(pattern=PRINCIPAL, description="Who will book it: someone with close.prepare in the entity.")
    due_on: date
    action: str = Field(min_length=1, max_length=2000, description="What will be done.")


class NoteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=1, max_length=2000)


class AnswerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: str = Field(pattern=NAME)
    answer: Answer
    comment: str = Field(default="", max_length=2000, description="Why, for a no; it is needed then.")


class AnswersBody(BaseModel):
    """Answers to a reconciliation's checklist (Stage 17c-2); a later answer replaces an earlier one."""

    model_config = ConfigDict(extra="forbid")
    answers: list[AnswerBody] = Field(min_length=1, max_length=MAX_QUESTIONS)


class SignOffBody(BaseModel):
    """Stage 17c-2: the SHA-256 of the statement the person affirmed, when the reconciliation has one for the step."""

    model_config = ConfigDict(extra="forbid")
    affirmed: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ExplainDayBody(BaseModel):
    """A daily reconciliation's day explained by its preparer (Stage 17d-3)."""

    model_config = ConfigDict(extra="forbid")
    explanation: str = Field(min_length=1, max_length=2000, description="Why the day stands as it does.")
    supporting_minor: int | None = Field(
        default=None,
        ge=-MAX_MINOR,
        le=MAX_MINOR,
        description="A bank day's statement closing balance, in minor units; a match set gives its own.",
    )


class SettleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settled_in: str = Field(pattern=PERIOD, description="The month it settled: from its month accrued to the period.")
    note: str = Field(default="", max_length=2000, description="How it settled: the invoice or payment, say.")


class ReasonBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)


class ReconReassignBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preparer: str | None = Field(default=None, pattern=PRINCIPAL)
    reviewer: str | None = Field(default=None, pattern=PRINCIPAL)
    approver: str | None = Field(default=None, pattern=PRINCIPAL)


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


# ---------------------------------------------------------------------------------------------- the period's


@router.get(
    "/reconciliations",
    openapi_extra=access(Action.JOURNAL_READ),
    name="list_reconciliations",
    responses=described(ReconciliationPage),
)
def list_reconciliations(
    request: Request,
    p: Caller,
    *,
    entity_id: Entity,
    period: Period,
    status: Annotated[Literal["open", "prepared", "reviewed", "certified"] | None, Query()] = None,
    risk: Annotated[Literal["low", "medium", "high"] | None, Query()] = None,
    waiting: Annotated[
        Literal["me"] | None, Query(description="Only the ones waiting for the caller to prepare, review or approve.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """The period's reconciliations by account. A page holds ``limit``; ``next_cursor``, sent back as ``cursor`` with
    the same filters, gives the next one."""
    readable_entities(p, Action.JOURNAL_READ, entity_id)
    fp = paging.fingerprint(
        p.user_id,
        {"entity_id": entity_id, "period": period, "status": status, "risk": risk, "waiting": waiting, "r": 1},
    )
    after = None
    if cursor is not None:
        at = paging.decode(cursor, fp)
        if not (isinstance(at.get("a"), str) and isinstance(at.get("r"), str)):
            raise paging.invalid("it can't be read")  # pragma: no cover - only an edited cursor gets here
        after = (at["a"], at["r"])
    with _ctx(request).engine.connect() as conn:
        items, last = reconciliations.page(
            conn,
            p,
            entity_id,
            period,
            status=status,
            risk=risk,
            waiting_on_me=waiting == "me",
            after=after,
            limit=limit,
        )
    return {"items": items, "next_cursor": None if last is None else paging.encode({"a": last[0], "r": last[1]}, fp)}


@router.get(
    "/reconciliations/action-plans",
    openapi_extra=access(Action.JOURNAL_READ),
    name="list_reconciliation_action_plans",
    responses=described(ReconActionPlanPage),
)
def list_reconciliation_action_plans(
    request: Request,
    p: Caller,
    *,
    entity_id: Entity,
    state: Annotated[Literal["open", "overdue", "done", "all"], Query()] = "open",
    mine: Annotated[bool, Query(description="Only the plans the caller owns.")] = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """An entity's action plans by due date (Stage 17c-1), of every period: open ones by default, or the overdue,
    the done, or all. A page holds ``limit``; ``next_cursor``, sent back as ``cursor`` with the same filters, gives the
    next one."""
    readable_entities(p, Action.JOURNAL_READ, entity_id)
    fp = paging.fingerprint(p.user_id, {"entity_id": entity_id, "state": state, "mine": mine, "r": 1})
    after = None
    if cursor is not None:
        at = paging.decode(cursor, fp)
        if not (isinstance(at.get("d"), str) and isinstance(at.get("id"), str)):
            raise paging.invalid("it can't be read")  # pragma: no cover - only an edited cursor gets here
        after = (date.fromisoformat(at["d"]), UUID(at["id"]))
    with _ctx(request).engine.connect() as conn:
        items, last = recon_plans.page(
            conn, entity_id, state=state, owner=p.user_id if mine else None, after=after, limit=limit
        )
    next_cursor = None if last is None else paging.encode({"d": last[0].isoformat(), "id": str(last[1])}, fp)
    return {"items": items, "next_cursor": next_cursor}


@router.get(
    "/reconciliations/summary",
    openapi_extra=access(Action.JOURNAL_READ),
    name="summarize_reconciliations",
    responses=described(ReconciliationSummary),
)
def summarize_reconciliations(request: Request, p: Caller, entity_id: Entity, period: Period) -> dict[str, Any]:
    readable_entities(p, Action.JOURNAL_READ, entity_id)
    with _ctx(request).engine.connect() as conn:
        return reconciliations.summary(conn, entity_id, period)


@router.post(
    "/reconciliations",
    status_code=201,
    openapi_extra=access(Action.PERIOD_MANAGE),
    name="generate_reconciliations",
    responses=described(GeneratedReconciliations, status=201),
)
def generate_reconciliations(
    request: Request,
    p: Caller,
    body: PeriodBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    where = reconciliations.target(body.entity_id, body.period)
    require(p, Action.PERIOD_MANAGE, [body.entity_id], target=where)
    ctx = _ctx(request)
    payload = body.model_dump(mode="json")
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored
    with ctx.engine.connect() as conn:  # Stage 17d-3: a daily profile's days come from the entity's calendar
        daily = reconciliations.needs_calendar(conn, body.entity_id, body.period)
    calendar = recon_days.calendar_for(ctx, body.entity_id, body.period) if daily else None  # outside the transaction

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        out = reconciliations.generate(
            tx, body.entity_id, body.period, p=p, request_id=request_id_var.get(), calendar=calendar
        )
        return 201, out, where

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


@router.post(
    "/reconciliations:refresh",
    openapi_extra=access(Action.PERIOD_MANAGE),
    name="refresh_reconciliations",
    responses=described(RefreshedReconciliations),
)
def refresh_reconciliations(
    request: Request,
    p: Caller,
    body: PeriodBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    where = reconciliations.target(body.entity_id, body.period)
    require(p, Action.PERIOD_MANAGE, [body.entity_id], target=where)
    ctx = _ctx(request)
    payload = body.model_dump(mode="json")
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored
    with ctx.engine.connect() as conn:
        reconciliations.refreshable(conn, body.entity_id, body.period, None, p=p)
    read = reconciliations.read_gl(ctx, p, body.entity_id, body.period)  # outside the transaction

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        done = reconciliations.refresh(
            tx, body.entity_id, body.period, None, read, p=p, request_id=request_id_var.get()
        )
        outcomes = dict.fromkeys(("kept", "read", "reset", "auto_certified"), 0)
        for _, outcome in done:
            outcomes[outcome] += 1
        out = {
            "entity_id": body.entity_id,
            "period": body.period,
            "read_at": read.started.isoformat(),
            "refreshed": len(done),
            "outcomes": outcomes,
            "reset": [str(r["profile_id"]) for r, o in done if o == "reset"][:200],
            "auto_certified": [str(r["profile_id"]) for r, o in done if o == "auto_certified"][:200],
        }
        return 200, out, where

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


# ---------------------------------------------------------------------------------------------- supporting balances


class SupportingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)


@router.post(
    "/supporting/runs",
    status_code=202,
    openapi_extra=access(Action.PERIOD_MANAGE),
    name="start_supporting_run",
    responses=described(SupportingRun, status=202),
)
def start_supporting_run(
    request: Request,
    p: Caller,
    body: SupportingBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    require(p, Action.PERIOD_MANAGE, [body.entity_id], target=f"supporting:{body.entity_id}")
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        try:
            run = supporting.start(tx, ctx.coordinator, body.entity_id, p=p, request_id=request_id_var.get())
        except KeyError:
            raise Problem(
                503, "Supporting balances aren't configured", "the supporting_ref job id is not set"
            ) from None
        return 202, supporting.run_json(run), supporting.target(run["run_id"])

    return idempotency.run_once(ctx.engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/supporting/runs",
    openapi_extra=access(Action.JOURNAL_READ),
    name="list_supporting_runs",
    responses=described(SupportingRunList),
)
def list_supporting_runs(
    request: Request,
    p: Caller,
    entity_id: Entity,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """An entity's supporting-balances runs, newest first, a page at a time (Stage 12a)."""
    readable_entities(p, Action.JOURNAL_READ, entity_id)
    fp = paging.fingerprint(p.user_id, {"list": "supporting-runs", "entity_id": entity_id})
    with _ctx(request).engine.connect() as conn:
        rows, next_cursor = paging.recent(
            conn, "supporting_runs", {"e": [entity_id]}, fp=fp, limit=limit, cursor=cursor
        )
        return {"items": [supporting.run_json(r) for r in rows], "next_cursor": next_cursor}


@router.get(
    "/supporting/runs/{run_id:uuid}",
    openapi_extra=access(Action.JOURNAL_READ),
    name="get_supporting_run",
    responses=described(SupportingRunDetail),
)
def get_supporting_run(
    request: Request, p: Caller, run_id: UUID, period: Annotated[str | None, Query(pattern=PERIOD)] = None
) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        row = supporting.one(conn, run_id)
        require(p, Action.JOURNAL_READ, [row["entity_id"]], target=supporting.target(run_id))
        return supporting.run_json(row) | {"items": supporting.balances_of(conn, run_id, period)}


# ---------------------------------------------------------------------------------------------- one


@router.get(
    ONE, openapi_extra=access(Action.JOURNAL_READ), name="get_reconciliation", responses=described(ReconciliationDetail)
)
def get_reconciliation(request: Request, p: Caller, entity_id: str, period: str, profile_id: str) -> dict[str, Any]:
    require(p, Action.JOURNAL_READ, [entity_id], target=reconciliations.target(entity_id, period, profile_id))
    with _ctx(request).engine.connect() as conn:
        out = reconciliations.detail(conn, p, entity_id, period, profile_id)
        return out | {"plans": recon_plans.of(conn, entity_id, period, profile_id)}  # Stage 17c-1


@router.get(
    ONE + "/matching-items",
    openapi_extra=access(Action.JOURNAL_READ),
    name="list_reconciliation_matching_items",
    responses=described(ReconMatchingItemPage),
)
def list_reconciliation_matching_items(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    section: Annotated[matching_support.Section, Query()] = "open",
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """The items a reconciliation supported by a match set counted at its latest refresh (Stage 15e-3), in its currency,
    read again at the version that refresh read, a page at a time, the oldest first: those still unmatched then
    (``open``), or matched by a match that cleared after the period's end (``cleared``)."""
    require(p, Action.JOURNAL_READ, [entity_id], target=reconciliations.target(entity_id, period, profile_id))
    ctx = _ctx(request)
    with ctx.engine.connect() as conn:
        row = reconciliations.one(conn, entity_id, period, profile_id)
    support, read = row["matching_support"], row["matching_read"]
    if support is None or read is None:  # not supported by a match set, or not read yet: nothing counted
        return {"items": [], "next_cursor": None, "version": None}
    end = date.fromisoformat(read["period_end"])
    page = matching_support.items(
        ctx,
        p,
        entity_id,
        end,
        support=support,
        section=section,
        currency=row["currency"],
        version=int(read["version"]),
        cursor=cursor,
    )
    items = [
        {k: r.get(k) for k in matching_support.LISTED}
        | {"age_days": (end - date.fromisoformat(str(r["transaction_date"]))).days}
        for r in page.rows
    ]
    return {"items": items, "next_cursor": page.next_cursor, "version": read["version"]}


def _move(
    request: Request,
    p: Principal,
    *,
    where: tuple[str, str, str],
    action: Action,
    payload: dict[str, Any],
    step: Any,
    status: int = 200,
    added: str = "item_id",
) -> Any:
    """A move in one transaction, idempotent, answering with the reconciliation as it now is (and, for a move that
    adds something, its id under ``added``)."""
    target = reconciliations.target(*where)
    require(p, action, [where[0]], target=target)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        found = step(tx)
        row: RowMapping = found[0] if isinstance(found, tuple) else found
        out = reconciliations.answer(tx, row, p)
        if isinstance(found, tuple):
            out[added] = str(found[1])
        return status, out, target

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, payload, effect)


@router.post(
    f"{ONE}:refresh",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="refresh_reconciliation",
    responses=described(Reconciliation),
)
def refresh_reconciliation(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    require(p, Action.CLOSE_PREPARE, [entity_id], target=reconciliations.target(entity_id, period, profile_id))
    ctx = _ctx(request)
    payload: dict[str, Any] = {}
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored
    with ctx.engine.connect() as conn:
        reconciliations.refreshable(conn, entity_id, period, profile_id, p=p)
    read = reconciliations.read_gl(ctx, p, entity_id, period, profile_id)  # outside the transaction
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload=payload,
        step=lambda tx: reconciliations.refresh(
            tx, entity_id, period, profile_id, read, p=p, request_id=request_id_var.get()
        )[0][0],
    )


@router.post(
    f"{ONE}:support",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="support_reconciliation",
    responses=described(Reconciliation),
)
def support_reconciliation(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: SupportBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload=body.model_dump(mode="json"),
        step=lambda tx: reconciliations.support(
            tx,
            entity_id,
            period,
            profile_id,
            p=p,
            supporting_minor=body.supporting_minor,
            note=body.note,
            request_id=request_id_var.get(),
        ),
    )


@router.post(
    f"{ONE}/items",
    status_code=201,
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="add_reconciliation_item",
    responses=described(ItemAdded, status=201),
)
def add_reconciliation_item(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: ItemBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    if body.amount_minor == 0:
        issue = {"code": "zero_amount", "path": "/amount_minor", "message": "an item's amount is never zero"}
        raise Problem(422, "An item needs an amount", kind="validation-failed", issues=[issue])
    item = reconciliations.NewItem(
        kind=body.kind,
        description=body.description,
        reference=body.reference,
        amount_minor=body.amount_minor,
        arose_on=body.arose_on,
        expected_clear_on=body.expected_clear_on,
        journal_id=body.journal_id,
    )
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload=body.model_dump(mode="json"),
        status=201,
        step=lambda tx: reconciliations.add_item(
            tx, entity_id, period, profile_id, item, p=p, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{ITEM}:remove",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="remove_reconciliation_item",
    responses=described(Reconciliation),
)
def remove_reconciliation_item(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    item_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload={"item_id": str(item_id)},
        step=lambda tx: reconciliations.remove_item(
            tx, entity_id, period, profile_id, item_id, p=p, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{ITEM}:link",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="link_reconciliation_item",
    responses=described(Reconciliation),
)
def link_reconciliation_item(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    item_id: UUID,
    body: LinkBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload={"item_id": str(item_id)} | body.model_dump(mode="json"),
        step=lambda tx: reconciliations.link_item(
            tx, entity_id, period, profile_id, item_id, journal_id=body.journal_id, p=p, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{ONE}/schedule",
    status_code=201,
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="add_reconciliation_schedule_line",
    responses=described(LineAdded, status=201),
)
def add_reconciliation_schedule_line(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: LineBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Add a line to a prepaid or accrual reconciliation's schedule (Stage 17b); its supporting balance is computed
    again from the schedule."""
    line = reconciliations.NewLine(
        description=body.description,
        reference=body.reference,
        amount_minor=body.amount_minor,
        starts=body.starts,
        months=body.months,
        expected_by=body.expected_by,
    )
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload=body.model_dump(mode="json"),
        status=201,
        added="line_id",
        step=lambda tx: reconciliations.add_line(
            tx, entity_id, period, profile_id, line, p=p, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{LINE}:remove",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="remove_reconciliation_schedule_line",
    responses=described(Reconciliation),
)
def remove_reconciliation_schedule_line(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    line_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload={"line_id": str(line_id)},
        step=lambda tx: reconciliations.remove_line(
            tx, entity_id, period, profile_id, line_id, p=p, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{LINE}:settle",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="settle_reconciliation_schedule_line",
    responses=described(Reconciliation),
)
def settle_reconciliation_schedule_line(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    line_id: UUID,
    body: SettleBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload={"line_id": str(line_id)} | body.model_dump(mode="json"),
        step=lambda tx: reconciliations.settle_line(
            tx,
            entity_id,
            period,
            profile_id,
            line_id,
            settled_in=body.settled_in,
            note=body.note,
            p=p,
            request_id=request_id_var.get(),
        ),
    )


@router.post(
    f"{ITEM}/plan",
    status_code=201,
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="set_reconciliation_action_plan",
    responses=described(PlanSet, status=201),
)
def set_reconciliation_action_plan(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    item_id: UUID,
    body: PlanBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Its preparer sets a required adjustment's action plan (Stage 17c-1), withdrawing the one it had; the owner is
    told."""
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload={"item_id": str(item_id)} | body.model_dump(mode="json"),
        status=201,
        added="plan_id",
        step=lambda tx: recon_plans.set_plan(
            tx,
            entity_id,
            period,
            profile_id,
            item_id,
            owner=body.owner,
            due_on=body.due_on,
            action=body.action,
            p=p,
            request_id=request_id_var.get(),
        ),
    )


@router.post(
    f"{PLAN}:done",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="complete_reconciliation_action_plan",
    responses=described(Reconciliation),
)
def complete_reconciliation_action_plan(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    plan_id: UUID,
    body: NoteBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Its owner, or the reconciliation's preparer, marks an action plan done, with what was done."""
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload={"plan_id": str(plan_id)} | body.model_dump(mode="json"),
        step=lambda tx: recon_plans.done(
            tx, entity_id, period, profile_id, plan_id, note=body.note, p=p, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{ONE}:answer",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="answer_reconciliation_checklist",
    responses=described(Reconciliation),
)
def answer_reconciliation_checklist(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: AnswersBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Its preparer answers questions of its checklist (Stage 17c-2): yes, no or not applicable, a comment for no."""
    answers = [reconciliations.NewAnswer(a.question_id, a.answer, a.comment) for a in body.answers]
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload=body.model_dump(mode="json"),
        step=lambda tx: reconciliations.answer_checklist(
            tx, entity_id, period, profile_id, answers, p=p, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{ONE}/days/{{day}}:explain",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="explain_reconciliation_day",
    responses=described(Reconciliation),
)
def explain_reconciliation_day(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    day: date,
    body: ExplainDayBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Its preparer explains one open day of a daily reconciliation (Stage 17d-3): a bank day with the statement's
    closing balance for it. Only a day whose balances were read after it ended, while the reconciliation is open."""
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload={"day": day.isoformat(), **body.model_dump(mode="json")},
        step=lambda tx: reconciliations.explain_day(
            tx,
            entity_id,
            period,
            profile_id,
            day,
            p=p,
            explanation=body.explanation,
            supporting_minor=body.supporting_minor,
            request_id=request_id_var.get(),
        ),
    )


@router.post(
    f"{ONE}:prepare",
    openapi_extra=access(Action.CLOSE_PREPARE),
    name="prepare_reconciliation",
    responses=described(Reconciliation),
)
def prepare_reconciliation(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: Annotated[SignOffBody | None, Body()] = None,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Its preparer prepares it: its checklist answered, the difference within the allowance, and its statement
    affirmed if it has one (Stage 17c-2)."""
    signed = body or SignOffBody()
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_PREPARE,
        payload=signed.model_dump(mode="json"),
        step=lambda tx: reconciliations.prepare(
            tx, entity_id, period, profile_id, p=p, request_id=request_id_var.get(), affirmed=signed.affirmed
        ),
    )


@router.post(
    f"{ONE}:review",
    openapi_extra=access(Action.CLOSE_REVIEW),
    name="review_reconciliation",
    responses=described(Reconciliation),
)
def review_reconciliation(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: Annotated[SignOffBody | None, Body()] = None,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    signed = body or SignOffBody()
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_REVIEW,
        payload=signed.model_dump(mode="json"),
        step=lambda tx: reconciliations.review(
            tx, entity_id, period, profile_id, p=p, request_id=request_id_var.get(), affirmed=signed.affirmed
        ),
    )


@router.post(
    f"{ONE}:approve",
    openapi_extra=access(Action.CLOSE_REVIEW),
    name="approve_reconciliation",
    responses=described(Reconciliation),
)
def approve_reconciliation(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: Annotated[SignOffBody | None, Body()] = None,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    signed = body or SignOffBody()
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_REVIEW,
        payload=signed.model_dump(mode="json"),
        step=lambda tx: reconciliations.approve(
            tx, entity_id, period, profile_id, p=p, request_id=request_id_var.get(), affirmed=signed.affirmed
        ),
    )


@router.post(
    f"{ONE}:send-back",
    openapi_extra=access(Action.CLOSE_REVIEW),
    name="send_back_reconciliation",
    responses=described(Reconciliation),
)
def send_back_reconciliation(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: ReasonBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.CLOSE_REVIEW,
        payload=body.model_dump(mode="json"),
        step=lambda tx: reconciliations.send_back(
            tx, entity_id, period, profile_id, p=p, reason=body.reason, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{ONE}:reopen",
    openapi_extra=access(Action.PERIOD_MANAGE),
    name="reopen_reconciliation",
    responses=described(Reconciliation),
)
def reopen_reconciliation(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: ReasonBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.PERIOD_MANAGE,
        payload=body.model_dump(mode="json"),
        step=lambda tx: reconciliations.reopen(
            tx, entity_id, period, profile_id, p=p, reason=body.reason, request_id=request_id_var.get()
        ),
    )


@router.post(
    f"{ONE}:reassign",
    openapi_extra=access(Action.PERIOD_MANAGE),
    name="reassign_reconciliation",
    responses=described(Reconciliation),
)
def reassign_reconciliation(
    request: Request,
    p: Caller,
    *,
    entity_id: str,
    period: str,
    profile_id: str,
    body: ReconReassignBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    if body.preparer is None and body.reviewer is None and body.approver is None:
        raise Problem(422, "Name a new preparer, reviewer or approver", kind="validation-failed")
    return _move(
        request,
        p,
        where=(entity_id, period, profile_id),
        action=Action.PERIOD_MANAGE,
        payload=body.model_dump(mode="json"),
        step=lambda tx: reconciliations.reassign(
            tx,
            entity_id,
            period,
            profile_id,
            p=p,
            preparer=body.preparer,
            reviewer=body.reviewer,
            approver=body.approver,
            request_id=request_id_var.get(),
        ),
    )
