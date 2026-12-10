"""Personal data through the app (Stage 11d, ADR-0027): tokens revealed in one scope, people found by part of a value,
and erasures from the vault.

- **Who.** Revealing and searching need ``pii.read`` in the scope asked for: an entity, or ``GLOBAL`` for the rows
  that belong to no entity (bank lines and carrier invoice lines). Erasing needs ``pii.erase`` at ``GLOBAL``: it
  deletes a token's rows in every scope.
- **Audited, with tokens only.** Every reveal and search is an audit event, committed before any value is returned:
  the scope, the case it was for, the tokens asked for and those found. The event never holds a value or a search's
  text, which is personal, so the hash-chained log, which nobody can change, holds no personal data.
- **The case** names the request or ticket that a reveal or an erasure is for: letters, digits and a few separators,
  at most 80 characters (:data:`CASE`). It is no place for a person's details, and the screens say so.
- **Erasures** run the ``pii_erase`` job under the ``pii:vault`` lease, one at a time. A scheduler task settles them
  like other runs (:func:`reconcile`).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import Connection, Engine, RowMapping, text

from close_app import audit
from close_app.authz import GLOBAL, Action
from close_app.errors import Problem
from close_app.guard import require
from close_app.identity import Principal
from close_platform.coordinator import RunCoordinator
from close_platform.leases import LeaseBusyError
from close_platform.query.vault import Revealed, VaultLookup, VaultRequestError, check_tokens

CASE: Final = r"^[A-Za-z0-9][A-Za-z0-9 ._/#:()-]{2,79}$"
JOB: Final = "pii_erase"
LEASE: Final = "pii:vault"
SYSTEM: Final = "system:pii"

_INSERT: Final = text(
    "INSERT INTO pii_erasures (run_id, requested_by, case_ref, tokens, status) "
    "VALUES (:id, :by, :case, :tokens, 'running')"
)
_ERASURE: Final = text("SELECT * FROM pii_erasures WHERE run_id = :id")
_ERASURE_LOCKED: Final = text("SELECT * FROM pii_erasures WHERE run_id = :id FOR UPDATE")
_FINISHED: Final = text(
    "SELECT e.run_id, r.state, r.result, r.error FROM pii_erasures e JOIN runs r ON r.run_id = e.run_id "
    "WHERE e.status = 'running' AND r.state IN ('succeeded', 'failed', 'cancelled', 'submit_failed') "
    "ORDER BY e.requested_at"
)
_SETTLE: Final = text(
    "UPDATE pii_erasures SET status = :st, deleted_rows = :n, failure = :why, settled_at = clock_timestamp(), "
    "result = CAST(:result AS jsonb), row_version = row_version + 1 WHERE run_id = :id"
)


def _scope(scope: str) -> tuple[list[str] | None, tuple[str, ...]]:
    """The entities to check ``pii.read`` in (None: GLOBAL), and the audit event's entities."""
    return (None, ()) if scope == GLOBAL else ([scope], (scope,))


def _vault(vault: VaultLookup | None) -> VaultLookup:
    if vault is None:
        raise Problem(503, "The vault can't be read here", "no read path is configured")
    return vault


def _looked_up(call: Any) -> list[Revealed]:
    try:
        found: list[Revealed] = call()
    except VaultRequestError as exc:
        raise Problem(422, "Unprocessable request", str(exc), kind="validation-failed") from None
    return found


def reveal(
    engine: Engine,
    vault: VaultLookup | None,
    p: Principal,
    *,
    scope: str,
    tokens: Sequence[str],
    case: str,
    request_id: str | None,
) -> list[Revealed]:
    entities, ids = _scope(scope)
    require(p, Action.PII_READ, entities, target=f"pii:{scope}")
    asked = list(dict.fromkeys(tokens))
    found = _looked_up(lambda: _vault(vault).reveal(scope, asked))
    with engine.begin() as tx:  # committed before any value leaves: no reveal without its record
        audit.append(
            tx,
            audit.Event(
                p.user_id,
                "pii.read",
                entity_ids=ids,
                target=f"pii:{scope}",
                payload={"case": case, "scope": scope, "asked": asked, "revealed": [r.token for r in found]},
            ),
            request_id,
        )
    return found


def search(
    engine: Engine,
    vault: VaultLookup | None,
    p: Principal,
    *,
    scope: str,
    value: str,
    case: str,
    request_id: str | None,
) -> list[Revealed]:
    entities, ids = _scope(scope)
    require(p, Action.PII_READ, entities, target=f"pii:{scope}")
    found = _looked_up(lambda: _vault(vault).search(scope, value))
    with engine.begin() as tx:
        audit.append(
            tx,
            audit.Event(
                p.user_id,
                "pii.search",
                entity_ids=ids,
                target=f"pii:{scope}",
                payload={"case": case, "scope": scope, "found": [r.token for r in found]},  # never the searched text
            ),
            request_id,
        )
    return found


def _plain(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else str(value) if isinstance(value, UUID) else value


def erasure_json(row: RowMapping) -> dict[str, Any]:
    return {k: _plain(v) for k, v in row.items() if k != "result"}


def request_erasure(
    tx: Connection,
    coordinator: RunCoordinator,
    p: Principal,
    *,
    tokens: Sequence[str],
    case: str,
    request_id: str | None,
) -> RowMapping:
    require(p, Action.PII_ERASE, None, target="pii:erasures")
    try:
        wanted = check_tokens(tokens)
    except VaultRequestError as exc:
        raise Problem(422, "Unprocessable request", str(exc), kind="validation-failed") from None
    if not wanted:
        raise Problem(422, "Unprocessable request", "name at least one token", kind="validation-failed")
    run_id = uuid.uuid4()
    tx.execute(_INSERT, {"id": run_id, "by": p.user_id, "case": case, "tokens": wanted})
    try:
        coordinator.start(
            tx,
            job_key=JOB,
            lease_resource=LEASE,
            requested_by=p.user_id,
            request_id=request_id,
            params={"tokens": ",".join(wanted)},
            run_id=run_id,
        )
    except LeaseBusyError:
        raise Problem(
            409, "An erasure is running", "erasures take turns: try again when it has ended", kind="conflict"
        ) from None
    audit.append(
        tx,
        audit.Event(p.user_id, "pii.erase", target=f"pii_erasure:{run_id}", payload={"case": case, "tokens": wanted}),
        request_id,
    )
    found = tx.execute(_ERASURE, {"id": run_id}).mappings().first()
    if found is None:
        raise RuntimeError("the erasure just recorded is missing")
    return found


def _settle(tx: Connection, run: RowMapping, state: str, result: dict[str, Any] | None, error: str | None) -> str:
    deleted = result.get("deleted_rows") if result is not None else None
    if state == "succeeded" and result is not None and not result.get("fenced") and isinstance(deleted, int):
        status, why = "erased", None
    else:
        status, why = "failed", (error or "the erase job did not report what it deleted")[:2000]
        deleted = None
    tx.execute(
        _SETTLE,
        {
            "id": run["run_id"],
            "st": status,
            "n": deleted,
            "why": why,
            "result": json.dumps(result if result is not None else {"error": error}, default=str),
        },
    )
    audit.append(
        tx,
        audit.Event(
            SYSTEM,
            f"pii.{status}",
            target=f"pii_erasure:{run['run_id']}",
            payload={"deleted_rows": deleted, "failure": why},
        ),
        None,
    )
    return status


def reconcile(engine: Engine) -> int:
    """Settle every erasure whose job has finished. Returns how many were settled."""
    with engine.connect() as conn:
        finished = [dict(r) for r in conn.execute(_FINISHED).mappings()]
    settled = 0
    for f in finished:
        with engine.begin() as tx:
            run = tx.execute(_ERASURE_LOCKED, {"id": f["run_id"]}).mappings().first()
            if run is None or run["status"] != "running":
                continue  # another instance settled it
            result = dict(f["result"]) if f["result"] is not None else None
            _settle(tx, run, str(f["state"]), result, f["error"])
            settled += 1
    return settled
