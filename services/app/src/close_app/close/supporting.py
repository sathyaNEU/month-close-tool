"""Supporting-balances runs (Stage 8c-2, ADR-0023): the stand-in job computes the subledger side of templates 8 and 12
for an entity, and the control plane keeps its balances with the run.

- **Starting** (:func:`start`): the controller starts a run for an entity, through the latest period the entity has.
  It takes the entity's ``supporting:<entity>`` lease, so two runs for an entity never overlap, while posting and
  journaling, which take the ledger's lease, carry on: the job only reads the lake.
- **Settling** (:func:`reconcile`, a scheduler task): a succeeded run's balances are stored in ``supporting_balances``
  and the run is ``succeeded``; a refusal is ``refused`` with its reason; anything else is ``failed``. A result that
  doesn't hold what a run reports (the entity, the digest, well-formed balances) fails it, so nothing half-read is kept.
- **Reading** (:func:`latest`): a reconciliation's refresh takes the latest succeeded run's balance for its entity,
  period and source.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import Connection, Engine, RowMapping, text

from close_app import audit
from close_app.errors import Problem
from close_app.identity import Principal
from close_contracts.config.reconciliation import MAX_MINOR
from close_platform.coordinator import RunCoordinator
from close_platform.leases import LeaseBusyError

JOB: Final = "supporting_ref"
SOURCES: Final = ("stored_value", "seller_payables", "psp_balance")
_PERIOD: Final = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_HASH: Final = re.compile(r"^[0-9a-f]{64}$")
_CURRENCY: Final = re.compile(r"^[A-Z]{3}$")
_LAST_PERIOD: Final = text("SELECT max(period) FROM accounting_periods WHERE entity_id = :e")
_RUNNING: Final = text("SELECT 1 FROM supporting_runs WHERE entity_id = :e AND status = 'running' LIMIT 1")
_INSERT: Final = text(
    "INSERT INTO supporting_runs (run_id, entity_id, through, requested_by, status) "
    "VALUES (:id, :e, :through, :by, 'running')"
)
_RUN: Final = text("SELECT * FROM supporting_runs WHERE run_id = :id")
_RUN_LOCKED: Final = text("SELECT * FROM supporting_runs WHERE run_id = :id FOR UPDATE")
_RUNS: Final = text(
    "SELECT * FROM supporting_runs WHERE entity_id = :e ORDER BY requested_at DESC, run_id DESC LIMIT :limit"
)
_FINISHED: Final = text(
    "SELECT s.run_id, r.state, r.result, r.error FROM supporting_runs s JOIN runs r ON r.run_id = s.run_id "
    "WHERE s.status = 'running' AND r.state IN ('succeeded', 'failed', 'cancelled', 'submit_failed') "
    "ORDER BY s.requested_at"
)
_SETTLE: Final = text(
    "UPDATE supporting_runs SET status = :st, inputs_digest = :d, balances = :n, reason = :why, "
    "result = CAST(:result AS jsonb), settled_at = clock_timestamp(), row_version = row_version + 1 "
    "WHERE run_id = :id"
)
_BALANCE: Final = text(
    "INSERT INTO supporting_balances (run_id, entity_id, period, source, currency, balance_minor, components) "
    "VALUES (:id, :e, :p, :s, :cur, :bal, CAST(:comp AS jsonb))"
)
_LATEST: Final = text(
    "SELECT b.*, r.requested_at, r.settled_at FROM supporting_balances b "
    "JOIN supporting_runs r ON r.run_id = b.run_id "
    "WHERE b.entity_id = :e AND b.period = :p AND b.source = :s AND r.status = 'succeeded' "
    "ORDER BY r.requested_at DESC, r.run_id DESC LIMIT 1"
)
_OF_RUN: Final = text(
    "SELECT period, source, currency, balance_minor, components FROM supporting_balances WHERE run_id = :id "
    "AND (CAST(:p AS text) IS NULL OR period = :p) ORDER BY period, source"
)


def _plain(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else str(value) if isinstance(value, UUID) else value


def run_json(row: RowMapping) -> dict[str, Any]:
    out = {k: _plain(row[k]) for k in ("run_id", "entity_id", "through", "requested_by", "requested_at", "status")}
    return out | {k: _plain(row[k]) for k in ("inputs_digest", "balances", "reason", "settled_at", "row_version")}


def target(run_id: UUID | str) -> str:
    return f"supporting_run:{run_id}"


def start(
    tx: Connection, coordinator: RunCoordinator, entity_id: str, *, p: Principal, request_id: str | None
) -> RowMapping:
    """Start a run for ``entity_id``, through the latest period it has."""
    through = tx.execute(_LAST_PERIOD, {"e": entity_id}).scalar()
    if through is None:
        raise Problem(409, "The entity has no periods", f"open a period for {entity_id} first", kind="conflict")
    if tx.execute(_RUNNING, {"e": entity_id}).first() is not None:
        raise Problem(409, "A supporting-balances run is in progress", f"for {entity_id}", kind="conflict")
    run_id = uuid.uuid4()
    tx.execute(_INSERT, {"id": run_id, "e": entity_id, "through": through, "by": p.user_id})
    try:
        coordinator.start(
            tx,
            job_key=JOB,
            lease_resource=f"supporting:{entity_id}",
            requested_by=p.user_id,
            request_id=request_id,
            params={"entity_id": entity_id, "through": str(through)},
            run_id=run_id,
        )
    except LeaseBusyError:
        raise Problem(409, "A supporting-balances run is in progress", f"for {entity_id}", kind="conflict") from None
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "supporting.start",
            entity_ids=(entity_id,),
            target=target(run_id),
            payload={"through": str(through)},
        ),
        request_id,
    )
    found = tx.execute(_RUN, {"id": run_id}).mappings().first()
    if found is None:
        raise RuntimeError("the supporting-balances run just created is missing")
    return found


def _balances(result: dict[str, Any], entity_id: str) -> list[dict[str, Any]] | str:
    """The result's balances, or why they can't be kept."""
    if result.get("entity_id") != entity_id:
        return "the job reported another entity"
    if not isinstance(result.get("inputs_digest"), str) or not _HASH.fullmatch(result["inputs_digest"]):
        return "the job didn't report the digest of its inputs"
    found = result.get("balances")
    if not isinstance(found, list):
        return "the job didn't report its balances"
    seen: set[tuple[str, str]] = set()
    for b in found:
        ok = (
            isinstance(b, dict)
            and isinstance(b.get("period"), str)
            and _PERIOD.fullmatch(b["period"]) is not None
            and b.get("source") in SOURCES
            and isinstance(b.get("currency"), str)
            and _CURRENCY.fullmatch(b["currency"]) is not None
            and type(b.get("balance_minor")) is int
            and abs(b["balance_minor"]) <= MAX_MINOR
            and isinstance(b.get("components"), dict)
        )
        if not ok or (b["period"], b["source"]) in seen:
            return "the job reported a balance it can't have computed"
        seen.add((b["period"], b["source"]))
    return found


def _settle(tx: Connection, run: RowMapping, state: str, result: dict[str, Any] | None, error: str | None) -> str:
    ok = state == "succeeded" and result is not None and not result.get("fenced")
    balances: list[dict[str, Any]] = []
    if ok and result is not None and "refused" in result:
        status, reason = "refused", str(result["refused"])[:2000]
    elif ok and result is not None:
        checked = _balances(result, str(run["entity_id"]))
        if isinstance(checked, str):
            status, reason = "failed", checked
        else:
            status, reason, balances = "succeeded", None, checked
    else:
        status, reason = "failed", (error or "the supporting-balances job did not report")[:2000]
    for b in balances:
        tx.execute(
            _BALANCE,
            {
                "id": run["run_id"],
                "e": run["entity_id"],
                "p": b["period"],
                "s": b["source"],
                "cur": b["currency"],
                "bal": b["balance_minor"],
                "comp": json.dumps(b["components"]),
            },
        )
    stored = result if result is not None else {"error": error}
    tx.execute(
        _SETTLE,
        {
            "id": run["run_id"],
            "st": status,
            "d": result.get("inputs_digest") if status == "succeeded" and result is not None else None,
            "n": len(balances) if status == "succeeded" else None,
            "why": reason,
            "result": json.dumps({k: v for k, v in stored.items() if k != "balances"}, default=str),
        },
    )
    audit.append(
        tx,
        audit.Event(
            "system:supporting",
            f"supporting.{status}",
            entity_ids=(str(run["entity_id"]),),
            target=target(run["run_id"]),
            payload={"balances": len(balances), "reason": reason},
        ),
        None,
    )
    return status


def reconcile(engine: Engine) -> int:
    """Settle every supporting-balances run whose job has finished. Returns how many were settled."""
    with engine.connect() as conn:
        finished = [dict(r) for r in conn.execute(_FINISHED).mappings()]
    settled = 0
    for f in finished:
        with engine.begin() as tx:
            run = tx.execute(_RUN_LOCKED, {"id": f["run_id"]}).mappings().first()
            if run is None or run["status"] != "running":
                continue  # another instance settled it
            result = dict(f["result"]) if f["result"] is not None else None
            _settle(tx, run, str(f["state"]), result, f["error"])
            settled += 1
    return settled


def latest(tx: Connection, entity_id: str, period: str, source: str) -> RowMapping | None:
    """The latest succeeded run's balance for the entity, period and source, if one has computed it."""
    return tx.execute(_LATEST, {"e": entity_id, "p": period, "s": source}).mappings().first()


def runs(tx: Connection, entity_id: str, limit: int = 20) -> list[dict[str, Any]]:
    return [run_json(r) for r in tx.execute(_RUNS, {"e": entity_id, "limit": limit}).mappings()]


def one(tx: Connection, run_id: UUID) -> RowMapping:
    row = tx.execute(_RUN, {"id": run_id}).mappings().first()
    if row is None:
        raise Problem(404, "Not found", f"supporting-balances run {run_id}", kind="not-found")
    return row


def balances_of(tx: Connection, run_id: UUID, period: str | None = None) -> list[dict[str, Any]]:
    rows = tx.execute(_OF_RUN, {"id": run_id, "p": period}).mappings()
    return [{k: r[k] for k in ("period", "source", "currency", "balance_minor", "components")} for r in rows]
