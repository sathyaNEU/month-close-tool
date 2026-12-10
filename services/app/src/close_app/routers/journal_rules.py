"""Journal rules' runs (Stage 16b-2, ADR-0041).

    POST /journal-rules/{rule_id}/runs                    queue a run of the rule for an entity and a period
    GET  /journal-rules/{rule_id}/runs?entity_id=         the rule's runs in the caller's entities, newest first
    GET  /journal-rule-runs/{run_id}                      one run: what it read, made and skipped, and why

A journal preparer in the entity queues a run; the scheduler runs it (it has the read path), and a settled matching
run of the match set a rule reads queues one too. Its journals are prepared by the rule's owner, who must still hold
``journal.prepare`` there. The rules themselves are configuration (``/journal-rules`` and their versions).
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, text

from close_app import audit, idempotency, paging
from close_app.api_models import JournalRuleRun, JournalRuleRunList, described
from close_app.authz import Action, access
from close_app.context import AppContext
from close_app.guard import Caller, not_found, require
from close_app.journals import rules
from close_app.logs import request_id_var
from close_app.routers.journals import readable_entities
from close_contracts.config.envelope import SLUG
from close_contracts.config.journal_workflow import PERIOD
from close_contracts.config.journaling import ENTITY

router = APIRouter(prefix="/api/v1")
IdempotencyKey = Annotated[str | None, Header()]
RuleId = Annotated[str, Path(pattern=SLUG)]


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entity_id: str = Field(pattern=ENTITY)
    period: str = Field(pattern=PERIOD)


def _ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


@router.post(
    "/journal-rules/{rule_id}/runs",
    status_code=202,
    openapi_extra=access(Action.JOURNAL_PREPARE),
    name="queue_journal_rule_run",
    responses=described(JournalRuleRun, status=202),
)
def queue_journal_rule_run(
    request: Request,
    p: Caller,
    rule_id: RuleId,
    body: RunBody,
    idempotency_key: IdempotencyKey = None,  # noqa: ARG001
) -> Any:
    """Queue a run of the rule's active version for the entity and the period: the scheduler runs it. A run of the same
    rule, entity and period already waiting is answered instead."""
    require(p, Action.JOURNAL_PREPARE, [body.entity_id], target=f"journal_rule:{rule_id}.{body.entity_id}")
    ctx = _ctx(request)

    def effect(tx: Connection) -> tuple[int, dict[str, Any], str | None]:
        active = tx.execute(rules.ACTIVE_RULE, {"r": rule_id, "e": body.entity_id}).mappings().first()
        if active is None:
            raise not_found(f"journal rule {rule_id} in {body.entity_id}")
        row, made = rules.queue(
            tx,
            rule_id=rule_id,
            rule_version=int(active["version"]),
            entity_id=body.entity_id,
            period=body.period,
            requested_by=p.user_id,
        )
        if made:
            event = audit.Event(
                p.user_id,
                "journal_rule.queue",
                entity_ids=(body.entity_id,),
                target=f"journal_rule_run:{row['run_id']}",
                payload={"rule_id": rule_id, "rule_version": int(active["version"]), "period": body.period},
            )
            audit.append(tx, event, request_id_var.get())
        return 202, rules.run_json(row), f"journal_rule_run:{row['run_id']}"

    return idempotency.run_once(ctx.engine, request, p.user_id, {"rule_id": rule_id} | body.model_dump(), effect)


@router.get(
    "/journal-rules/{rule_id}/runs",
    openapi_extra=access(Action.JOURNAL_READ),
    name="list_journal_rule_runs",
    responses=described(JournalRuleRunList),
)
def list_journal_rule_runs(
    request: Request,
    p: Caller,
    rule_id: RuleId,
    *,
    entity_id: Annotated[str | None, Query(pattern=ENTITY)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=paging.MAX_CURSOR)] = None,
) -> dict[str, Any]:
    """The rule's runs, newest first, a page at a time."""
    entities = readable_entities(p, Action.JOURNAL_READ, entity_id)
    fp = paging.fingerprint(p.user_id, {"list": "journal-rule-runs", "rule_id": rule_id, "entity_id": entity_id})
    with _ctx(request).engine.connect() as conn:
        rows, next_cursor = paging.recent(
            conn, "journal_rule_runs", {"e": entities, "r": rule_id}, fp=fp, limit=limit, cursor=cursor
        )
        return {"items": [rules.run_json(r) for r in rows], "next_cursor": next_cursor}


@router.get(
    "/journal-rule-runs/{run_id:uuid}",
    openapi_extra=access(Action.JOURNAL_READ),
    name="get_journal_rule_run",
    responses=described(JournalRuleRun),
)
def get_journal_rule_run(request: Request, p: Caller, run_id: UUID) -> dict[str, Any]:
    with _ctx(request).engine.connect() as conn:
        row = (
            conn.execute(text("SELECT * FROM journal_rule_runs WHERE run_id = :id"), {"id": run_id}).mappings().first()
        )
    if row is None:
        raise not_found(f"journal rule run {run_id}")
    require(p, Action.JOURNAL_READ, [row["entity_id"]], target=f"journal_rule_run:{run_id}")
    return rules.run_json(row)
