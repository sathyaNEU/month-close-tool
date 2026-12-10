"""Matching runs: the sample stand-in for the Spark matching job (Stage 15a, ADR-0031).

- **Starting a run** (:func:`start`) snapshots what the run depends on into ``config_snapshots``: the match set's active
  version and the active versions of the data sources it binds, read ``FOR SHARE`` so an activation can't slip in
  between, and the entity. It records the run and starts the ``match_ref`` job under the lease
  ``match:<match set>.<entity>``, passing the snapshot's hash: one run at a time per match set and entity, which a
  partial unique index on the runs also holds. The job reads its snapshot, through ``job_config_snapshots``, only
  while the run is in progress.
- **Refused before it starts:** a match set with no active version, one that doesn't cover the entity, and one that
  matches across entities (the stand-in runs one entity at a time).
- **Reconciling** (:func:`reconcile`, a scheduler task) settles finished runs from the job's result line: a run that
  reported its totals for the configuration it was started with has ``succeeded``, a refusal is ``refused`` with its
  reason, and anything else has ``failed``. The totals stay with the run, so they show without reading the lake.
- **Audit:** starting a run is ``matching.start`` by the person who asked; settling it is ``matching.<status>``.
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
from close_contracts.canonical_json import content_sha256
from close_contracts.config.match_set import MatchSet
from close_platform.coordinator import RunCoordinator
from close_platform.leases import LeaseBusyError

JOB: Final = "match_ref"
SETTLER: Final = "system:matching"
HASH: Final = re.compile(r"^[0-9a-f]{64}$")
COUNTS: Final = ("items", "matched", "suggested", "in_transit", "open")
TOTALS: Final = (
    *COUNTS,
    "held",
    "pool",
    "new_items",
    "corrected",
    "voided",
    "statuses",
    "groups",
    "by_rule",
    "rows",
)
_MATCH_SET: Final = text(
    "SELECT config_id, version, spec FROM config_versions "
    "WHERE kind = 'match_set' AND config_id = :c AND status = 'active' FOR SHARE"
)
_SOURCES: Final = text(
    "SELECT config_id, version, spec FROM config_versions "
    "WHERE kind = 'data_source' AND config_id = ANY (:c) AND status = 'active' ORDER BY config_id FOR SHARE"
)
_SNAPSHOT: Final = text(
    "INSERT INTO config_snapshots (snapshot_hash, purpose, configuration_hash, entity_id, content, created_by) "
    "VALUES (:h, 'matching', :ch, :e, CAST(:content AS jsonb), :by) ON CONFLICT (snapshot_hash) DO NOTHING"
)
_INSERT_RUN: Final = text(
    "INSERT INTO matching_runs (run_id, match_set_id, match_set_version, entity_id, requested_by, snapshot_hash, "
    "configuration_hash, status) VALUES (:id, :ms, :v, :e, :by, :h, :ch, 'running') "
    "ON CONFLICT (match_set_id, entity_id) WHERE status = 'running' DO NOTHING"
)
_RUN: Final = text("SELECT * FROM matching_runs WHERE run_id = :id")
_RUN_LOCKED: Final = text("SELECT * FROM matching_runs WHERE run_id = :id FOR UPDATE")
_FINISHED: Final = text(
    "SELECT m.run_id, r.state, r.result, r.error FROM matching_runs m JOIN runs r ON r.run_id = m.run_id "
    "WHERE m.status = 'running' AND r.state IN ('succeeded', 'failed', 'cancelled', 'submit_failed') "
    "ORDER BY m.requested_at"
)
_SETTLE: Final = text(
    "UPDATE matching_runs SET status = :st, items = :items, matched = :matched, suggested = :suggested, "
    "in_transit = :in_transit, open = :open, digest = :digest, totals = CAST(:totals AS jsonb), reason = :why, "
    "result = CAST(:result AS jsonb), settled_at = clock_timestamp(), row_version = row_version + 1 "
    "WHERE run_id = :id"
)
BUSY: Final = ("The match set is busy", "a matching run for it and the entity is in progress")


def _plain(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else str(value) if isinstance(value, UUID) else value


def run_json(row: RowMapping) -> dict[str, Any]:
    return {k: _plain(v) for k, v in row.items()}


def lease_of(match_set_id: str, entity_id: str) -> str:
    """The run's lease: one writer per match set and entity (the roadmap's single writer)."""
    return f"match:{match_set_id}.{entity_id}"


def snapshot_for(tx: Connection, match_set_id: str, entity_id: str) -> dict[str, Any]:
    """What a run for the match set and entity depends on, as canonical JSON: a 409 unless it can run."""
    found = tx.execute(_MATCH_SET, {"c": match_set_id}).mappings().first()
    if found is None:
        raise Problem(409, "The match set has no active version", match_set_id, kind="conflict")
    match_set = MatchSet.model_validate(found["spec"])
    if entity_id not in match_set.entity_ids:
        raise Problem(409, "The match set doesn't cover the entity", f"{match_set_id}: {entity_id}", kind="conflict")
    if match_set.kind == "intercompany":
        raise Problem(
            409,
            "The match set matches across entities",
            "the matching stand-in runs one entity at a time; the Spark matching job will run intercompany sets",
            kind="conflict",
        )
    bound = sorted({b.source_id for b in match_set.sources})
    sources = [dict(r) for r in tx.execute(_SOURCES, {"c": bound}).mappings()]
    missing = sorted(set(bound) - {r["config_id"] for r in sources})
    if missing:
        raise Problem(409, "A data source of the match set has no active version", ", ".join(missing), kind="conflict")
    return {
        "match_set": {"config_id": found["config_id"], "version": found["version"], "spec": found["spec"]},
        "data_sources": [{"config_id": r["config_id"], "version": r["version"], "spec": r["spec"]} for r in sources],
        "entity_id": entity_id,
    }


def configuration_hash(snapshot: dict[str, Any]) -> str:
    """The digest of what a run runs, as the job reports it (``close_engine.jobs.match_reference``)."""
    return content_sha256({"match_set": snapshot["match_set"], "data_sources": snapshot["data_sources"]})


def start(
    tx: Connection,
    coordinator: RunCoordinator,
    match_set_id: str,
    entity_id: str,
    *,
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    snapshot = snapshot_for(tx, match_set_id, entity_id)
    snapshot_hash, configuration = content_sha256(snapshot), configuration_hash(snapshot)
    tx.execute(
        _SNAPSHOT,
        {"h": snapshot_hash, "ch": configuration, "e": entity_id, "content": json.dumps(snapshot), "by": p.user_id},
    )
    run_id = uuid.uuid4()
    version = int(snapshot["match_set"]["version"])
    inserted = tx.execute(
        _INSERT_RUN,
        {
            "id": run_id,
            "ms": match_set_id,
            "v": version,
            "e": entity_id,
            "by": p.user_id,
            "h": snapshot_hash,
            "ch": configuration,
        },
    )
    if inserted.rowcount != 1:
        raise Problem(409, *BUSY, kind="conflict")
    try:
        coordinator.start(
            tx,
            job_key=JOB,
            lease_resource=lease_of(match_set_id, entity_id),
            requested_by=p.user_id,
            request_id=request_id,
            params={"match_set_id": match_set_id, "entity_id": entity_id, "snapshot_hash": snapshot_hash},
            run_id=run_id,
        )
    except LeaseBusyError:
        raise Problem(409, *BUSY, kind="conflict") from None
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            "matching.start",
            entity_ids=(entity_id,),
            target=f"matching_run:{run_id}",
            payload={
                "match_set_id": match_set_id,
                "match_set_version": version,
                "snapshot_hash": snapshot_hash,
                "configuration_hash": configuration,
            },
        ),
        request_id,
    )
    row = tx.execute(_RUN, {"id": run_id}).mappings().first()
    if row is None:
        raise RuntimeError("the matching run just created is missing")
    return row


def _counts(result: dict[str, Any]) -> dict[str, int] | None:
    """The run's counts, when every one is a whole number of items."""
    counts = {k: result.get(k) for k in COUNTS}
    ok = all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 2**31 for v in counts.values())
    return {k: int(v) for k, v in counts.items() if isinstance(v, int)} if ok else None


def _settle(tx: Connection, run: RowMapping, state: str, result: dict[str, Any] | None, error: str | None) -> str:
    ok = state == "succeeded" and result is not None and not result.get("fenced")
    counts = _counts(result) if result is not None else None
    if ok and result is not None and "refused" in result:
        status, reason = "refused", str(result["refused"])[:2000]
    elif ok and result is not None and result.get("configuration_hash") != run["configuration_hash"]:
        status, reason = "failed", "the job didn't report the configuration the run snapshotted"
    elif ok and result is not None and not HASH.fullmatch(str(result.get("digest", ""))):
        status, reason = "failed", "the job didn't report the digest of its decisions"
    elif ok and counts is None:
        status, reason = "failed", "the job's totals are malformed"
    elif ok:
        status, reason = "succeeded", None
    else:
        status, reason = "failed", (error or "the matching job did not report")[:2000]
    done = status == "succeeded" and result is not None and counts is not None
    totals = {k: result.get(k) for k in TOTALS} if done and result is not None else None
    tx.execute(
        _SETTLE,
        {
            "id": run["run_id"],
            "st": status,
            **{k: (counts or {}).get(k) if done else None for k in COUNTS},
            "digest": result.get("digest") if done and result is not None else None,
            "totals": None if totals is None else json.dumps(totals, default=str),
            "why": reason,
            "result": json.dumps(result if result is not None else {"error": error}, default=str),
        },
    )
    audit.append(
        tx,
        audit.Event(
            SETTLER,
            f"matching.{status}",
            entity_ids=(str(run["entity_id"]),),
            target=f"matching_run:{run['run_id']}",
            payload={
                "match_set_id": run["match_set_id"],
                "items": (counts or {}).get("items") if done else None,
                "matched": (counts or {}).get("matched") if done else None,
                "reason": reason,
            },
        ),
        None,
    )
    return status


def reconcile(engine: Engine) -> int:
    """Settle every matching run whose job has finished. Returns how many were settled."""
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
