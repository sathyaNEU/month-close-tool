"""Journals over HTTP (Stage 7a, ADR-0016).

    GET  /journals                                       journals in the caller's entities, newest number first, by
                                                         entity, status, period, mine or awaiting=me; keyset pages
    GET  /journal-setup?entity_id=                       what an editor needs: templates, chart, dimensions (9a)
    POST /journals                                       a new draft
    GET  /journals/{id}                                  one journal with its lines and current approvals (ETag)
    PUT  /journals/{id}                                  edit a draft (If-Match)
    POST /journals/{id}:submit|approve|reject|recall|cancel   move it (If-Match)
    POST /journals/{id}:reverse                          a reversing draft of an approved journal
    GET  /journals/{id}/history                          every move, with actors and reasons
    GET  /journals/{id}/attachments                      supporting documents (metadata)
    POST /journals/{id}/attachments                      add one (base64 JSON; drafts only)
    GET  /journals/{id}/attachments/{a}                  download one
    POST /journals/{id}/attachments/{a}:remove           mark one removed (drafts only)
    GET  /journals/{id}/comments, POST                   comments, from anyone who may read it (16d-1)
    GET  /journals/{id}/links, POST, POST .../{l}:remove links its preparer adds to a draft (16d-1)
    POST /journal-imports?entity_id=&submit=             a CSV file or an XLSX workbook of journals, all or nothing
    GET  /journal-imports/{import_id}                    an import's record
    GET  /journal-batches, POST /journal-batches         batches
    GET  /journal-batches/{id}                           one batch and its journals (ETag)
    POST /journal-batches/{id}/journals                  add a draft to a draft batch (If-Match)
    POST /journal-batches/{id}/journals/{j}:remove       take it out again (If-Match)
    POST /journal-batches/{id}:submit|approve|reject|recall|cancel   (If-Match)
    GET  /journal-population, /journal-population/summary, /journal-exceptions   evidence for auditors

- **Entity scope.** A journal in none of the caller's entities is a 404; a visible one without the permission is a
  403. Approving and rejecting need the level's authority, held directly or by delegation (checked by the workflow).
- **POSTs** go through ``Idempotency-Key``. Moves need ``If-Match``, checked after the idempotency lookup.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from typing import Annotated, Any, Final, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Body, Header, Query, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Connection, RowMapping, text

from close_app import audit, idempotency, paging, workflow_configs
from close_app.api_models import (
    AttachmentList,
    Batch,
    BatchList,
    ErpPostingList,
    History,
    Journal,
    JournalComment,
    JournalCommentList,
    JournalCount,
    JournalImport,
    JournalImportRecord,
    JournalLink,
    JournalLinkList,
    JournalList,
    JournalSetup,
    RecurringSchedule,
    described,
)
from close_app.authz import APPROVE_LEVEL, Action, access, holds
from close_app.context import AppContext
from close_app.errors import Problem, busy
from close_app.guard import Caller, deny, not_found, require
from close_app.identity import Principal
from close_app.journals import attachments, batches, comments, evidence, imports, store, tasks, workflow, xlsx
from close_app.journals.setup import active
from close_app.logs import request_id_var
from close_contracts.config.envelope import SLUG
from close_contracts.config.journal_workflow import RecurringJournal
from close_contracts.config.journaling import ENTITY
from close_contracts.fx import Rate, RateKey
from close_contracts.journals import JournalDraft
from close_contracts.money import CURRENCY_EXPONENTS
from close_platform.query import QueryBusyError, QueryTimeoutError

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header()]
IfMatch = Annotated[str | None, Header()]
EntityFilter = Annotated[str | None, Query(pattern=ENTITY)]


class StepBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, min_length=1, max_length=2000)  # reject
    accounting_date: date | None = None  # reverse: the reversal's date (default: the next period's first day)


class AttachmentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file_name: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=3, max_length=200)
    content_base64: str = Field(min_length=4, max_length=14_000_000)


class CommentBody(BaseModel):
    """Stage 16d-1: plain text, kept as written."""

    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=4000)

    @field_validator("body")
    @classmethod
    def _says_something(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a comment needs some text")
        return value


class LinkBody(BaseModel):
    """Stage 16d-1: an https address, opened in a new tab, and what it is."""

    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=9, max_length=2000, pattern=r"^https://\S+$")
    label: str = Field(min_length=1, max_length=200)


class BatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    description: str = Field(min_length=1, max_length=500)


class MemberBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    journal_id: UUID


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


def _rid() -> str | None:
    return request_id_var.get()


def _for(tx: Connection, p: Principal, row: RowMapping) -> dict[str, Any]:
    """A journal as the journal routes answer: its JSON, and what the caller may do to it now."""
    return store.as_json(tx, row) | {"allowed_actions": workflow.allowed_actions(tx, p, row)}


def check_if_match(request: Request, current: str) -> None:
    values = request.headers.getlist("if-match")
    if not values:
        raise Problem(428, "If-Match is required", "send the ETag you last read", kind="precondition-required")
    if current not in {v.strip() for value in values for v in value.split(",")}:
        raise Problem(412, "It has changed", "reload it", kind="precondition-failed", current_etag=current)


def _journal(conn: Connection, p: Principal, journal_id: UUID, action: Action, *, lock: bool = False) -> RowMapping:
    row = store.load(conn, journal_id, lock=lock)
    if row is None:
        raise not_found(f"journal {journal_id}")
    require(p, action, [row["entity_id"]], target=store.target(row))
    return row


def lookup_rates(ctx: AppContext, keys: set[RateKey]) -> dict[RateKey, Rate]:
    """Rates through the narrow lookup, outside any transaction (Stage 7c, ADR-0018)."""
    if not keys:
        return {}
    if ctx.rates is None:
        raise Problem(503, "Exchange rates are unavailable", "the read path is not configured")
    try:
        return ctx.rates.rates(keys)
    except QueryBusyError:
        raise busy("The read path is busy") from None
    except QueryTimeoutError:
        raise Problem(504, "The rate lookup timed out") from None


def needed_rates(ctx: AppContext, needs: dict[UUID, workflow.RateNeed], numbers: dict[UUID, int]) -> dict[UUID, Rate]:
    """Each journal's rate, by journal; a 422 naming every journal whose rate isn't published."""
    found = lookup_rates(ctx, {n.key for n in needs.values() if n.key is not None})
    missing = [(numbers[j], n.key) for j, n in needs.items() if n.key is not None and n.key not in found]
    if missing:
        issues = [
            {"code": "no_rate", "path": f"/journals/{number}", "message": f"no {key.label()} rate has been published"}
            for number, key in sorted(missing)
        ]
        raise Problem(
            422, "No exchange rate", f"{len(missing)} journal(s) have no rate", kind="validation-failed", issues=issues
        )
    return {j: found[n.key] for j, n in needs.items() if n.key is not None}


def readable_entities(p: Principal, action: Action, entity_id: str | None) -> list[str]:
    """The entities a list or export covers: the one asked for, or every visible one where ``action`` is held."""
    if entity_id is not None:
        require(p, action, [entity_id], target=f"entity:{entity_id}")
        return [entity_id]
    held = sorted(e for e in p.entities if holds(p.assignments, action, e))
    if not held:
        raise deny(p, action, "journals")
    return held


# ---------------------------------------------------------------------------------------------- journals


@router.get(
    "/journals", openapi_extra=access(Action.JOURNAL_READ), name="list_journals", responses=described(JournalList)
)
def list_journals(
    request: Request,
    p: Caller,
    *,
    entity_id: EntityFilter = None,
    status: Annotated[str | None, Query(pattern=r"^[a-z_]{1,20}$")] = None,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
    mine: Annotated[bool, Query(description="Only journals the caller prepared.")] = False,
    awaiting: Annotated[
        Literal["me"] | None, Query(description="Only journals waiting at a level the caller may approve now.")
    ] = None,
    source: Annotated[Literal["manual", "import", "recurring", "reversal", "matching", "rule"] | None, Query()] = None,
    import_id: Annotated[UUID | None, Query(description="Only the journals this import created.")] = None,
    rule_id: Annotated[str | None, Query(pattern=SLUG, description="Only the journals this rule made.")] = None,
    batch_id: Annotated[UUID | None, Query(description="Only the journals in this batch.")] = None,
    unbatched: Annotated[bool, Query(description="Only journals in no batch.")] = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Journals in the caller's entities, ordered by entity and then newest number first. A page holds ``limit``
    journals; ``next_cursor``, sent back as ``cursor`` with the same filters, gives the next one."""
    entities = readable_entities(p, Action.JOURNAL_READ, entity_id)
    filters = {"entity_id": entity_id, "status": status, "period": period, "mine": mine, "awaiting": awaiting}
    fp = paging.fingerprint(
        p.user_id,
        filters
        | {"source": source, "import_id": str(import_id), "batch_id": str(batch_id), "unbatched": unbatched}
        | {"rule_id": rule_id},
    )
    where, params = _selected(
        p, entities, status=status, period=period, mine=mine, source=source, import_id=import_id, batch_id=batch_id,
        unbatched=unbatched, rule_id=rule_id,
    )  # fmt: skip
    params["limit"] = limit + 1
    if cursor is not None:
        at = paging.decode(cursor, fp)
        if not (isinstance(at.get("e"), str) and isinstance(at.get("n"), int)):
            raise paging.invalid("it can't be read")  # pragma: no cover - only an edited cursor gets here
        where += " AND j.entity_id >= :ce AND (j.entity_id > :ce OR j.number < :cn)"  # a range the index can start at
        params |= {"ce": at["e"], "cn": at["n"]}
    with _ctx(request).engine.connect() as conn:
        if awaiting == "me":
            if (authority := _awaiting(conn, p, entities)) is None:
                return {"items": [], "next_cursor": None}
            where, params = where + _AWAITING, params | authority
        rows = conn.execute(text(_PAGE.format(where=where)), params).mappings().all()
        page = rows[:limit]
        items = [store.as_json(conn, r, detail=False) for r in page]
    next_cursor = None
    if len(rows) > limit:  # so the page is full
        next_cursor = paging.encode({"e": page[-1]["entity_id"], "n": page[-1]["number"]}, fp)
    return {"items": items, "next_cursor": next_cursor}


def _selected(
    p: Principal,
    entities: list[str],
    *,
    status: str | None,
    period: str | None,
    mine: bool,
    source: str | None = None,
    import_id: UUID | None = None,
    batch_id: UUID | None = None,
    unbatched: bool = False,
    rule_id: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """The journal list's filters as a WHERE clause over ``journals j``, and its parameters."""
    where, params = "j.entity_id = ANY (:e)", dict[str, Any]({"e": entities})
    if status is not None:
        where, params["s"] = where + " AND j.status = :s", status
    if period is not None:
        where, params["p"] = where + " AND j.period = :p", period
    if mine:
        where, params["me"] = where + " AND j.created_by = :me", p.user_id
    if source is not None:
        where, params["src"] = where + " AND j.source = :src", source
    if import_id is not None:
        where, params["imp"] = where + " AND j.import_id = :imp", import_id
    if batch_id is not None:
        where, params["bat"] = where + " AND j.batch_id = :bat", batch_id
    if unbatched:
        where += " AND j.batch_id IS NULL"
    if rule_id is not None:  # Stage 16b-3: a journal rule's journals (journals_by_rule)
        where, params["rule"] = where + " AND j.rule_id = :rule", rule_id
    return where, params


COUNT_CAP: Final = 10_000
# The WHERE clause is built from these fixed fragments only (_selected, the cursor's, _AWAITING); values are bound.
_PAGE: Final = "SELECT j.* FROM journals j WHERE {where} ORDER BY j.entity_id, j.number DESC LIMIT :limit"
_COUNT: Final = "SELECT count(*) FROM (SELECT 1 FROM journals j WHERE {where} LIMIT :cap) AS selected"


@router.get(
    "/journal-counts",
    openapi_extra=access(Action.JOURNAL_READ),
    name="count_journals",
    responses=described(JournalCount),
)
def count_journals(
    request: Request,
    p: Caller,
    *,
    entity_id: EntityFilter = None,
    status: Annotated[str | None, Query(pattern=r"^[a-z_]{1,20}$")] = None,
    period: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
    mine: Annotated[bool, Query(description="Only journals the caller prepared.")] = False,
    awaiting: Annotated[
        Literal["me"] | None, Query(description="Only journals waiting at a level the caller may approve now.")
    ] = None,
) -> dict[str, Any]:
    """How many journals the list's filters select, counted up to COUNT_CAP (Stage 12a): Home's tiles count without
    loading the journals."""
    entities = readable_entities(p, Action.JOURNAL_READ, entity_id)
    where, params = _selected(p, entities, status=status, period=period, mine=mine)
    with _ctx(request).engine.connect() as conn:
        if awaiting == "me":
            if (authority := _awaiting(conn, p, entities)) is None:
                return {"count": 0, "capped": False}
            where, params = where + _AWAITING, params | authority
        found = int(conn.execute(text(_COUNT.format(where=where)), params | {"cap": COUNT_CAP}).scalar_one())
    return {"count": found, "capped": found >= COUNT_CAP}


_AWAITING: Final = (
    " AND j.status = 'pending_approval' AND j.batch_id IS NULL AND EXISTS ("
    "SELECT 1 FROM unnest(CAST(:ae AS text[]), CAST(:al AS integer[]), CAST(:ag AS integer[])) AS a(e, l, g) "
    "WHERE a.e = j.entity_id AND a.l = j.current_level AND NOT EXISTS ("
    "SELECT 1 FROM unnest(CAST(:pp AS text[]), CAST(:pg AS integer[])) AS who(person, g) WHERE who.g = a.g AND ("
    "who.person = j.created_by OR EXISTS (SELECT 1 FROM journal_approvals x WHERE x.journal_id = j.journal_id "
    "AND x.submission = j.submission AND who.person IN (x.approver, x.on_behalf_of)))))"
)


def _awaiting(conn: Connection, p: Principal, entities: list[str]) -> dict[str, Any] | None:
    """The parameters of :data:`_AWAITING`, which keeps journals waiting at a level the caller may approve now, by
    the rules approving checks: the level's authority, held or by delegation (:func:`workflow.acting`); nobody
    acting is the preparer; nobody acting approved an earlier level of the submission. Journals in a batch are
    approved as a batch. None when the caller may approve nothing.

    Each (entity, level) the caller may act at belongs to a group, the people acting there: the caller, and the
    delegator they stand in for, if any."""
    today = workflow.now(conn).date()
    groups: dict[frozenset[str], int] = {}
    authority: list[tuple[str, int, int]] = []
    for entity in entities:
        for level in APPROVE_LEVEL:
            who = workflow.acting(conn, p, entity, level, today)
            if who is not None:
                group = groups.setdefault(frozenset(who.people()), len(groups))
                authority.append((entity, level, group))
    if not authority:
        return None
    people = [(person, g) for members, g in groups.items() for person in sorted(members)]
    return {
        "ae": [e for e, _, _ in authority],
        "al": [lv for _, lv, _ in authority],
        "ag": [g for _, _, g in authority],
        "pp": [person for person, _ in people],
        "pg": [g for _, g in people],
    }


@router.get(
    "/journal-setup", openapi_extra=access(Action.JOURNAL_READ), name="journal_setup", responses=described(JournalSetup)
)
def journal_setup(request: Request, p: Caller, entity_id: Annotated[str, Query(pattern=ENTITY)]) -> dict[str, Any]:
    """What a journal editor needs for one entity, from the active configuration: the entity, every active template,
    the chart of accounts, the dimensions, and the minor units of every currency."""
    require(p, Action.JOURNAL_READ, [entity_id], target=f"entity:{entity_id}")
    with _ctx(request).engine.connect() as conn:
        setup = active(conn)
    return {
        "entity": setup.entity(entity_id).model_dump(mode="json"),
        "templates": [
            {"version": version, "template": template.model_dump(mode="json")}
            for _, (template, version) in sorted(setup.templates.items())
        ],
        "chart": setup.chart.model_dump(mode="json"),
        "dimensions": setup.dimensions.model_dump(mode="json") if setup.dimensions is not None else None,
        "currency_exponents": dict(CURRENCY_EXPONENTS),
    }


_MADE: Final = text(
    "SELECT recurring_id, recurring_period, journal_id, number, status FROM journals "
    "WHERE entity_id = :e AND recurring_id = ANY (CAST(:ids AS text[])) ORDER BY recurring_id, recurring_period DESC"
)
RECENT: Final = 12  # the journals a recurring journal shows, the latest first
_SCHEDULED: Final = frozenset(
    {"recurring_id", "description", "template_id", "frequency", "day", "first_period", "last_period", "preparer"}
    | {"auto_approve"}
)


def _next_due(recurring: RecurringJournal, made: set[str], today: date) -> str | None:
    """The first period, from this month on, whose journal is due by the schedule, isn't made, and whose day is
    still to come (a day already past is listed as missed). None after the last period, or beyond three years."""
    year, month = today.year, today.month
    for _ in range(36):
        period = f"{year:04d}-{month:02d}"
        if recurring.last_period is not None and period > recurring.last_period:
            return None
        if recurring.due(period) and period not in made and date(year, month, recurring.day) > today:
            return period
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return None


@router.get(
    "/recurring-schedule",
    openapi_extra=access(Action.JOURNAL_READ),
    name="recurring_schedule",
    responses=described(RecurringSchedule),
)
def recurring_schedule(request: Request, p: Caller, entity_id: Annotated[str, Query(pattern=ENTITY)]) -> dict[str, Any]:
    """The entity's active recurring journals (Stage 9b): each one's schedule and amount, its next due period, the
    periods already due with no journal (skipped: its preparer was told why), and its latest journals."""
    require(p, Action.JOURNAL_READ, [entity_id], target=f"entity:{entity_id}")
    with _ctx(request).engine.connect() as conn:
        at = workflow.now(conn)
        functional = active(conn).entity(entity_id).functional_currency
        found = [r for _, r in sorted(workflow_configs.context(conn, ("active",)).recurring.items())]
        mine = [r for r in found if r.entity_id == entity_id]
        rows = conn.execute(_MADE, {"e": entity_id, "ids": [r.recurring_id for r in mine]}).mappings().all()
    made: dict[str, list[RowMapping]] = {}
    for row in rows:
        made.setdefault(str(row["recurring_id"]), []).append(row)
    items = []
    for r in mine:
        journals = made.get(r.recurring_id, [])
        periods = {str(j["recurring_period"]) for j in journals}
        items.append(
            r.model_dump(mode="json", include=set(_SCHEDULED))
            | {
                "currency": r.currency or functional,
                "amount_minor": sum(ln.amount_minor for ln in r.lines if ln.side == "DR"),
                "line_count": len(r.lines),
                "next_due": _next_due(r, periods, at.date()),
                "missed": [q for q in tasks.due_periods(r, at) if q not in periods],
                "journals": [
                    {
                        "period": str(j["recurring_period"]),
                        "journal_id": str(j["journal_id"]),
                        "number": int(j["number"]),
                        "status": str(j["status"]),
                    }
                    for j in journals[:RECENT]
                ],
            }
        )
    return {"entity_id": entity_id, "items": items}


@router.post(
    "/journals",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="create_journal",
    responses=described(Journal, status=201),
)
def create_journal(
    request: Request,
    p: Caller,
    body: JournalDraft,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    require(p, Action.JOURNAL_PREPARE, [body.entity_id], target=f"journal:{body.entity_id}:new")

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = workflow.create(tx, active(tx), body, created_by=p.user_id, actor=p.user_id, request_id=_rid())
        return 201, _for(tx, p, row), store.target(row)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/journals/{journal_id:uuid}",
    openapi_extra=access(Action.JOURNAL_READ),
    name="get_journal",
    responses=described(Journal),
)
def get_journal(request: Request, p: Caller, journal_id: UUID) -> JSONResponse:
    with _ctx(request).engine.connect() as conn:
        row = _journal(conn, p, journal_id, Action.JOURNAL_READ)
        return JSONResponse(_for(conn, p, row), headers={"ETag": store.etag(row)})


@router.put(
    "/journals/{journal_id:uuid}",
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="edit_journal",
    responses=described(Journal),
)
def edit_journal(
    request: Request,
    p: Caller,
    journal_id: UUID,
    body: JournalDraft,
    if_match: IfMatch = None,  # noqa: ARG001 (read by check_if_match)
) -> JSONResponse:
    with _ctx(request).engine.begin() as tx:
        row = _journal(tx, p, journal_id, Action.JOURNAL_PREPARE, lock=True)
        check_if_match(request, store.etag(row))
        new = workflow.edit(tx, active(tx), row, body, p=p, request_id=_rid())
        out = _for(tx, p, new)
    return JSONResponse(out, headers={"ETag": store.etag(new)})


def authorize(tx: Connection, verb: str, row: RowMapping, p: Principal, target: str) -> None:
    """The permission a move needs beyond seeing the object, checked before its state and its ETag, so a caller
    without it always gets a 403."""
    entity_id = row["entity_id"]
    if verb in ("approve", "reject") and not workflow.may_approve(tx, p, entity_id):
        raise deny(p, Action.JOURNAL_APPROVE_L1, target, [entity_id])
    if verb == "cancel" and not (
        holds(p.assignments, Action.JOURNAL_PREPARE, entity_id) or holds(p.assignments, Action.PERIOD_MANAGE, entity_id)
    ):
        raise deny(p, Action.JOURNAL_PREPARE, target, [entity_id])


def _step(
    tx: Connection, verb: str, row: RowMapping, p: Principal, payload: dict[str, Any], *, rate: Rate | None = None
) -> RowMapping:
    if verb == "submit":
        return workflow.submit(tx, active(tx), row, p=p, request_id=_rid(), rate=rate)
    if verb == "approve":
        return workflow.approve(tx, active(tx), row, p=p, request_id=_rid())
    if verb == "reject":
        if not payload["reason"]:
            raise Problem(422, "A rejection needs a reason", kind="validation-failed")
        return workflow.reject(tx, row, p=p, reason=payload["reason"], request_id=_rid())
    if verb == "recall":
        return workflow.recall(tx, row, p=p, request_id=_rid())
    return workflow.cancel(tx, row, p=p, request_id=_rid())


def _register_step(verb: str, action: Action) -> None:
    visibility = Action.JOURNAL_READ if verb in ("approve", "reject", "cancel") else action

    @router.post(
        f"/journals/{{journal_id:uuid}}:{verb}",
        openapi_extra=access(action),
        name=f"{verb}_journal",
        responses=described(Journal),
    )
    def step(
        request: Request,
        p: Caller,
        journal_id: UUID,
        *,
        body: StepBody | None = None,
        idempotency_key: IdempotencyKey = None,  # noqa: ARG001
        if_match: IfMatch = None,  # noqa: ARG001
    ) -> Any:
        payload = (body or StepBody()).model_dump(mode="json")
        ctx = _ctx(request)
        rate: Rate | None = None
        if verb == "submit":
            if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
                return stored
            try:
                rate = _submit_rate(request, p, journal_id)
            except Problem:  # the first of two duplicates may have committed since: answer as its replay
                if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
                    return stored
                raise

        def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
            row = _journal(tx, p, journal_id, visibility, lock=True)
            authorize(tx, verb, row, p, store.target(row))
            check_if_match(request, store.etag(row))
            new = _step(tx, verb, row, p, payload, rate=rate)
            return 200, _for(tx, p, new), store.target(new)

        return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


def _submit_rate(request: Request, p: Principal, journal_id: UUID) -> Rate | None:
    """What a submit checks before its transaction, in the order the transaction checks it (visibility,
    authority, ETag, state), then the rate a foreign-currency journal needs, looked up outside any transaction."""
    ctx = _ctx(request)
    with ctx.engine.connect() as conn:
        row = _journal(conn, p, journal_id, Action.JOURNAL_PREPARE)
        authorize(conn, "submit", row, p, store.target(row))
        check_if_match(request, store.etag(row))
        workflow.need_status(row, "draft", verb="submit")
        workflow.not_in_batch(row)
        workflow.preparer_only(p, row, "submit it")
        need = workflow.rate_need(conn, row)
    return needed_rates(ctx, {row["journal_id"]: need}, {row["journal_id"]: row["number"]}).get(row["journal_id"])


for _verb, _action in (
    ("submit", Action.JOURNAL_PREPARE),
    ("approve", Action.JOURNAL_APPROVE_L1),
    ("reject", Action.JOURNAL_APPROVE_L1),
    ("recall", Action.JOURNAL_PREPARE),
    ("cancel", Action.JOURNAL_PREPARE),
):
    _register_step(_verb, _action)


@router.post(
    "/journals/{journal_id:uuid}:reverse",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="reverse_journal",
)
def reverse_journal(
    request: Request,
    p: Caller,
    journal_id: UUID,
    *,
    body: StepBody | None = None,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    payload = (body or StepBody()).model_dump(mode="json")

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _journal(tx, p, journal_id, Action.JOURNAL_PREPARE, lock=True)
        day = date.fromisoformat(payload["accounting_date"]) if payload["accounting_date"] else None
        new = workflow.reverse(tx, active(tx), row, p=p, accounting_date=day, request_id=_rid())
        return 201, _for(tx, p, new), store.target(new)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, payload, effect)


@router.post(
    "/journals/{journal_id:uuid}:copy",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="copy_journal",
    responses=described(Journal, status=201),
)
def copy_journal(
    request: Request,
    p: Caller,
    journal_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """A new draft with the journal's content, prepared by the caller (Stage 16c): a rejected journal's correction,
    after its reversal, or any journal's next one."""

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _journal(tx, p, journal_id, Action.JOURNAL_PREPARE)
        new = workflow.copy(tx, active(tx), row, p=p, request_id=_rid())
        return 201, _for(tx, p, new), store.target(new)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, {"journal_id": str(journal_id)}, effect)


@router.get(
    "/journals/{journal_id:uuid}/erp-answers",
    openapi_extra=access(Action.JOURNAL_READ),
    name="journal_erp_answers",
    responses=described(ErpPostingList),
)
def journal_erp_answers(request: Request, p: Caller, journal_id: UUID) -> dict[str, Any]:
    """The ERP's answers for the journal (Stage 16c), oldest first: its checks, its post and any reversal."""
    with _ctx(request).engine.connect() as conn:
        row = _journal(conn, p, journal_id, Action.JOURNAL_READ)
        rows = conn.execute(_ERP_ANSWERS, {"id": row["journal_id"]}).mappings().all()
    return {"items": [{k: _plain_value(v) for k, v in r.items()} for r in reversed(rows)]}


_ERP_ANSWERS: Final = text(  # the newest 200, shown oldest first
    "SELECT * FROM erp_postings WHERE journal_id = :id ORDER BY at DESC, posting_id LIMIT 200"
)


def _plain_value(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else str(value) if isinstance(value, UUID) else value


@router.get(
    "/journals/{journal_id:uuid}/history",
    openapi_extra=access(Action.JOURNAL_READ),
    name="journal_history",
    responses=described(History),
)
def journal_history(request: Request, p: Caller, journal_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        row = _journal(conn, p, journal_id, Action.JOURNAL_READ)
        rows = conn.execute(
            text("SELECT * FROM journal_history WHERE journal_id = :id ORDER BY history_id"), {"id": row["journal_id"]}
        ).mappings()
        items = [
            {
                k: (v.isoformat() if isinstance(v, datetime) else str(v) if isinstance(v, UUID) else v)
                for k, v in r.items()
            }
            for r in rows
        ]
    return {"items": items}


# ---------------------------------------------------------------------------------------------- attachments


@router.get(
    "/journals/{journal_id:uuid}/attachments",
    openapi_extra=access(Action.JOURNAL_READ),
    name="list_attachments",
    responses=described(AttachmentList),
)
def list_attachments(request: Request, p: Caller, journal_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        return {"items": attachments.listing(conn, _journal(conn, p, journal_id, Action.JOURNAL_READ))}


@router.post(
    "/journals/{journal_id:uuid}/attachments",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="add_attachment",
)
def add_attachment(
    request: Request,
    p: Caller,
    journal_id: UUID,
    body: AttachmentBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _journal(tx, p, journal_id, Action.JOURNAL_PREPARE, lock=True)
        meta = attachments.add(
            tx,
            row,
            p=p,
            file_name=body.file_name,
            content_type=body.content_type,
            content_base64=body.content_base64,
            request_id=_rid(),
        )
        return 201, meta, store.target(row)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/journals/{journal_id:uuid}/attachments/{attachment_id:uuid}",
    openapi_extra=access(Action.JOURNAL_READ),
    name="download_attachment",
)
def download_attachment(request: Request, p: Caller, journal_id: UUID, attachment_id: UUID) -> Response:
    with _ctx(request).engine.connect() as conn:
        row = _journal(conn, p, journal_id, Action.JOURNAL_READ)
        found = attachments.content(conn, row, attachment_id)
    if found is None:
        raise not_found(f"attachment {attachment_id}")
    fallback = "".join(c if (c.isascii() and c.isalnum()) or c in "._-" else "_" for c in found["file_name"])
    disposition = f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(found['file_name'], safe='')}"
    return Response(
        content=bytes(found["content"]),
        media_type=found["content_type"],
        headers={"Content-Disposition": disposition, "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.post(
    "/journals/{journal_id:uuid}/attachments/{attachment_id:uuid}:remove",
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="remove_attachment",
)
def remove_attachment(
    request: Request,
    p: Caller,
    journal_id: UUID,
    attachment_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _journal(tx, p, journal_id, Action.JOURNAL_PREPARE, lock=True)
        return 200, attachments.remove(tx, row, attachment_id, p=p, request_id=_rid()), store.target(row)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, {}, effect)


# ---------------------------------------------------------------------------------------------- comments and links


@router.get(
    "/journals/{journal_id:uuid}/comments",
    openapi_extra=access(Action.JOURNAL_READ),
    name="journal_comments",
    responses=described(JournalCommentList),
)
def journal_comments(request: Request, p: Caller, journal_id: UUID) -> dict[str, Any]:
    """Stage 16d-1: the journal's comments, oldest first (the first 500, and how many there are)."""
    with _ctx(request).engine.connect() as conn:
        row = _journal(conn, p, journal_id, Action.JOURNAL_READ)
        return comments.comments(conn, row)


@router.post(
    "/journals/{journal_id:uuid}/comments",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_READ),
    name="comment_on_journal",
    responses=described(JournalComment, status=201),
)
def comment_on_journal(
    request: Request,
    p: Caller,
    journal_id: UUID,
    body: CommentBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Anyone who may read the journal may comment on it, at any status. A comment is never changed or removed."""

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _journal(tx, p, journal_id, Action.JOURNAL_READ)
        written = comments.comment(tx, row, body.body, p=p, request_id=_rid())
        return 201, written, store.target(row)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/journals/{journal_id:uuid}/links",
    openapi_extra=access(Action.JOURNAL_READ),
    name="journal_links",
    responses=described(JournalLinkList),
)
def journal_links(request: Request, p: Caller, journal_id: UUID) -> dict[str, Any]:
    """Stage 16d-1: the journal's links, removed ones included (20 live at most)."""
    with _ctx(request).engine.connect() as conn:
        row = _journal(conn, p, journal_id, Action.JOURNAL_READ)
        return {"items": comments.links(conn, row)}


@router.post(
    "/journals/{journal_id:uuid}/links",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="add_journal_link",
    responses=described(JournalLink, status=201),
)
def add_journal_link(
    request: Request,
    p: Caller,
    journal_id: UUID,
    body: LinkBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """A link on a draft, by its preparer, as an attachment is."""

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _journal(tx, p, journal_id, Action.JOURNAL_PREPARE, lock=True)
        added = comments.add_link(tx, row, body.url, body.label, p=p, request_id=_rid())
        return 201, added, store.target(row)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.post(
    "/journals/{journal_id:uuid}/links/{link_id:uuid}:remove",
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="remove_journal_link",
    responses=described(JournalLink),
)
def remove_journal_link(
    request: Request,
    p: Caller,
    journal_id: UUID,
    link_id: UUID,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _journal(tx, p, journal_id, Action.JOURNAL_PREPARE, lock=True)
        return 200, comments.remove_link(tx, row, link_id, p=p, request_id=_rid()), store.target(row)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, {}, effect)


# ---------------------------------------------------------------------------------------------- imports


@router.post(
    "/journal-imports",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="import_journals",
    responses=described(JournalImport, status=201),
)
def import_journals(
    request: Request,
    p: Caller,
    entity_id: Annotated[str, Query(pattern=ENTITY)],
    body: Annotated[bytes, Body(media_type="text/csv")],
    *,
    submit: Annotated[bool, Query()] = False,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Every journal in the file, or none. With ``submit`` (Stage 16c-3), each is submitted too, routed as if by hand,
    and a journal that can't be submitted refuses the import, with why."""
    require(p, Action.JOURNAL_PREPARE, [entity_id], target=f"journal_import:{entity_id}")
    digest = hashlib.sha256(body).hexdigest()
    payload: dict[str, Any] = {"entity_id": entity_id, "sha256": digest} | ({"submit": True} if submit else {})
    ctx = _ctx(request)
    if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
        return stored  # a replay never parses the file again
    csv_body, refused = body, None
    if request.headers.get("content-type", "").split(";")[0].strip().lower() == xlsx.CONTENT_TYPE:
        try:  # before the transaction: no connection is held while an untrusted file is parsed
            csv_body = xlsx.to_csv(body)
        except Problem as exc:
            if exc.status != 422:
                raise
            refused = list(exc.extra.get("issues", []))
    rates = _import_rates(ctx, entity_id, csv_body) if submit and refused is None else {}

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        setup = active(tx)
        entity = setup.entity(entity_id)
        status, out = imports.run(
            tx, setup, entity, csv_body, p=p, request_id=_rid(), digest=digest, refused=refused, submit=submit,
            rates=rates,
        )  # fmt: skip
        return status, out, f"journal_import:{out['import_id']}"

    return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


def _import_rates(ctx: AppContext, entity_id: str, body: bytes) -> dict[RateKey, Rate]:
    """The rates an import that submits needs, looked up before its transaction: the file is read once here for its
    foreign-currency journals. A rate that isn't published refuses that journal's submission in the transaction."""
    if len(body) > imports.MAX_BYTES:
        return {}
    with ctx.engine.connect() as conn:
        setup = active(conn)
        entity = setup.entity(entity_id)
        parsed, _, issues = imports.parse(body, setup, entity, conn)
    return lookup_rates(ctx, imports.rate_keys(parsed, entity)) if not issues else {}


@router.get(
    "/journal-imports/{import_id:uuid}",
    openapi_extra=access(Action.JOURNAL_READ),
    name="get_import",
    responses=described(JournalImportRecord),
)
def get_import(request: Request, p: Caller, import_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        found = imports.load(conn, import_id)
    if found is None:
        raise not_found(f"journal import {import_id}")
    require(p, Action.JOURNAL_READ, [found["entity_id"]], target=f"journal_import:{import_id}")
    return found


# ---------------------------------------------------------------------------------------------- batches


def _batch(conn: Connection, p: Principal, batch_id: UUID, action: Action, *, lock: bool = False) -> RowMapping:
    row = batches.load(conn, batch_id, lock=lock)
    if row is None:
        raise not_found(f"journal batch {batch_id}")
    require(p, action, [row["entity_id"]], target=batches.target(row))
    return row


_BATCHES: Final = (
    "SELECT b.*, (SELECT count(*) FROM journals j WHERE j.batch_id = b.batch_id) AS journal_count "
    "FROM journal_batches b WHERE b.entity_id = ANY (:e)"
)


@router.get(
    "/journal-batches", openapi_extra=access(Action.JOURNAL_READ), name="list_batches", responses=described(BatchList)
)
def list_batches(
    request: Request,
    p: Caller,
    *,
    entity_id: EntityFilter = None,
    status: Annotated[Literal["draft", "pending_approval", "approved", "cancelled"] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """Batches in the caller's entities, newest first, each with how many journals it holds (Stage 9b: one batch's
    page lists them). A page holds ``limit`` batches; ``next_cursor`` gives the next, with the same filters."""
    entities = readable_entities(p, Action.JOURNAL_READ, entity_id)
    fp = paging.fingerprint(p.user_id, {"entity_id": entity_id, "status": status})
    sql, params = _BATCHES, {"e": entities, "limit": limit + 1}
    if status is not None:
        sql, params["s"] = sql + " AND b.status = :s", status
    if cursor is not None:
        at = paging.decode(cursor, fp)
        if not (isinstance(at.get("t"), str) and isinstance(at.get("b"), str)):
            raise paging.invalid("it can't be read")  # pragma: no cover - only an edited cursor gets here
        sql += " AND (b.created_at, b.batch_id) < (CAST(:ct AS timestamptz), CAST(:cb AS uuid))"
        params |= {"ct": at["t"], "cb": at["b"]}
    with _ctx(request).engine.connect() as conn:
        rows = conn.execute(text(sql + " ORDER BY b.created_at DESC, b.batch_id DESC LIMIT :limit"), params)
        found = list(rows.mappings())
    page = found[:limit]
    next_cursor = None
    if len(found) > limit:
        last = page[-1]
        next_cursor = paging.encode({"t": last["created_at"].isoformat(), "b": str(last["batch_id"])}, fp)
    return {"items": [batches.summary(r) for r in page], "next_cursor": next_cursor}


@router.post(
    "/journal-batches",
    status_code=201,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="create_batch",
    responses=described(Batch, status=201),
)
def create_batch(
    request: Request,
    p: Caller,
    body: BatchBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    require(p, Action.JOURNAL_PREPARE, [body.entity_id], target=f"journal_batch:{body.entity_id}:new")

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = batches.create(tx, body.entity_id, body.description, p=p, request_id=_rid())
        return 201, batches.as_json(tx, row, p), batches.target(row)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.get(
    "/journal-batches/{batch_id:uuid}",
    openapi_extra=access(Action.JOURNAL_READ),
    name="get_batch",
    responses=described(Batch),
)
def get_batch(request: Request, p: Caller, batch_id: UUID) -> JSONResponse:
    with _ctx(request).engine.connect() as conn:
        row = _batch(conn, p, batch_id, Action.JOURNAL_READ)
        body = batches.as_json(conn, row, p)
        return JSONResponse(body, headers={"ETag": body["etag"]})


@router.post(
    "/journal-batches/{batch_id:uuid}/journals",
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="add_to_batch",
    responses=described(Batch),
)
def add_to_batch(
    request: Request,
    p: Caller,
    batch_id: UUID,
    *,
    body: MemberBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
    if_match: IfMatch = None,  # noqa: ARG001
) -> Any:
    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _batch(tx, p, batch_id, Action.JOURNAL_PREPARE, lock=True)
        check_if_match(request, batches.etag(tx, row, lock=True))
        journal = _journal(tx, p, body.journal_id, Action.JOURNAL_PREPARE, lock=True)
        new = batches.add(tx, row, journal, p=p, request_id=_rid())
        return 200, batches.as_json(tx, new, p), batches.target(new)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, body.model_dump(mode="json"), effect)


@router.post(
    "/journal-batches/{batch_id:uuid}/journals/{journal_id:uuid}:remove",
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="remove_from_batch",
    responses=described(Batch),
)
def remove_from_batch(
    request: Request,
    p: Caller,
    batch_id: UUID,
    journal_id: UUID,
    *,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
    if_match: IfMatch = None,  # noqa: ARG001
) -> Any:
    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        row = _batch(tx, p, batch_id, Action.JOURNAL_PREPARE, lock=True)
        check_if_match(request, batches.etag(tx, row, lock=True))
        journal = _journal(tx, p, journal_id, Action.JOURNAL_PREPARE, lock=True)
        new = batches.remove(tx, row, journal, p=p, request_id=_rid())
        return 200, batches.as_json(tx, new, p), batches.target(new)

    return idempotency.run_once(_ctx(request).engine, request, p.user_id, {}, effect)


def _batch_step(
    tx: Connection,
    verb: str,
    row: RowMapping,
    p: Principal,
    payload: dict[str, Any],
    *,
    rates: dict[UUID, Rate] | None = None,
) -> RowMapping:
    if verb == "submit":
        return batches.submit(tx, active(tx), row, p=p, request_id=_rid(), rates=rates)
    if verb == "approve":
        return batches.approve(tx, active(tx), row, p=p, request_id=_rid())
    if verb == "reject":
        if not payload["reason"]:
            raise Problem(422, "A rejection needs a reason", kind="validation-failed")
        return batches.reject(tx, row, p=p, reason=payload["reason"], request_id=_rid())
    if verb == "recall":
        return batches.recall(tx, row, p=p, request_id=_rid())
    return batches.cancel(tx, row, p=p, request_id=_rid())


def _register_batch_step(verb: str, action: Action) -> None:
    visibility = Action.JOURNAL_READ if verb in ("approve", "reject") else action

    @router.post(
        f"/journal-batches/{{batch_id:uuid}}:{verb}",
        openapi_extra=access(action),
        name=f"{verb}_batch",
        responses=described(Batch),
    )
    def step(
        request: Request,
        p: Caller,
        batch_id: UUID,
        *,
        body: StepBody | None = None,
        idempotency_key: IdempotencyKey = None,  # noqa: ARG001
        if_match: IfMatch = None,  # noqa: ARG001
    ) -> Any:
        payload = (body or StepBody()).model_dump(mode="json")
        ctx = _ctx(request)
        rates: dict[UUID, Rate] | None = None
        if verb == "submit":
            if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
                return stored
            try:
                rates = _batch_rates(request, p, batch_id)
            except Problem:  # as for a journal: a duplicate that lost the race replays
                if (stored := idempotency.replay(ctx.engine, request, p.user_id, payload)) is not None:
                    return stored
                raise

        def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
            row = _batch(tx, p, batch_id, visibility, lock=True)
            authorize(tx, verb, row, p, batches.target(row))
            check_if_match(request, batches.etag(tx, row, lock=True))
            new = _batch_step(tx, verb, row, p, payload, rates=rates)
            return 200, batches.as_json(tx, new, p), batches.target(new)

        return idempotency.run_once(ctx.engine, request, p.user_id, payload, effect)


def _batch_rates(request: Request, p: Principal, batch_id: UUID) -> dict[UUID, Rate]:
    """A batch submit's checks before its transaction, then every foreign-currency member's rate in one lookup."""
    ctx = _ctx(request)
    with ctx.engine.connect() as conn:
        row = _batch(conn, p, batch_id, Action.JOURNAL_PREPARE)
        authorize(conn, "submit", row, p, batches.target(row))
        check_if_match(request, batches.etag(conn, row))
        batches.submittable(p, row)
        members = batches.members(conn, row)
        needs = {m["journal_id"]: workflow.rate_need(conn, m) for m in members}
        numbers = {m["journal_id"]: m["number"] for m in members}
    return needed_rates(ctx, needs, numbers)


for _verb, _action in (
    ("submit", Action.JOURNAL_PREPARE),
    ("approve", Action.JOURNAL_APPROVE_L1),
    ("reject", Action.JOURNAL_APPROVE_L1),
    ("recall", Action.JOURNAL_PREPARE),
    ("cancel", Action.JOURNAL_PREPARE),
):
    _register_batch_step(_verb, _action)


# ---------------------------------------------------------------------------------------------- evidence


@router.get("/journal-population", openapi_extra=access(Action.JOURNAL_EXPORT), name="journal_population")
def journal_population(request: Request, p: Caller, entity_id: EntityFilter = None) -> PlainTextResponse:
    entities = readable_entities(p, Action.JOURNAL_EXPORT, entity_id)
    engine = _ctx(request).engine
    with engine.connect() as conn:
        body = evidence.population_csv(conn, entities)
    with engine.begin() as tx:  # Stage 11b: who took the population away, and exactly what they took
        audit.append(
            tx,
            audit.Event(
                p.user_id,
                "journals.export",
                entity_ids=tuple(sorted(entities)),
                target="journal-population",
                payload={"sha256": hashlib.sha256(body.encode()).hexdigest(), "rows": body.count("\n") - 1},
            ),
            request_id_var.get(),
        )
    return PlainTextResponse(
        body,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="journal-population.csv"', "Cache-Control": "no-store"},
    )


@router.get(
    "/journal-population/summary", openapi_extra=access(Action.JOURNAL_EXPORT), name="journal_population_summary"
)
def journal_population_summary(request: Request, p: Caller, entity_id: EntityFilter = None) -> dict[str, Any]:
    entities = readable_entities(p, Action.JOURNAL_EXPORT, entity_id)
    with _ctx(request).engine.connect() as conn:
        return {"items": evidence.summary(conn, entities)}


@router.get("/journal-exceptions", openapi_extra=access(Action.JOURNAL_EXPORT), name="journal_exceptions")
def journal_exceptions(request: Request, p: Caller, entity_id: EntityFilter = None) -> dict[str, Any]:
    entities = readable_entities(p, Action.JOURNAL_EXPORT, entity_id)
    with _ctx(request).engine.connect() as conn:
        return {"items": evidence.exceptions(conn, entities)}
