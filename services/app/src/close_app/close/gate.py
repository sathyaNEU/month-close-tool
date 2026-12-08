"""What a hard close waits for (Stage 8b, ADR-0020), read inside the close's own transaction.

A period without a generated checklist closes as before (Stage 7a). One with a checklist closes only from
``soft_closed``, and only when every task is done and no check that read the GL is out of date.

- **The ledger's last change** for an entity is the latest of these Postgres times, each stamped after the GL data
  it stands for was committed, so a check that started earlier is always found out of date:
  - a journal reaching ``posted`` (set when its run is settled, after its Delta commit);
  - a journaling run settled with lines or rollups written, or settled as failed: a run can fail after its Delta
    commit, and its rerun writes nothing (it is insert-only), so counting only what reconciled runs wrote missed
    those lines.

  A check records Postgres time *before* it starts reading, so a change during the read makes it stale, never the
  other way round. Every GL check is out of date once the ledger changes after it.
- **What a check compared against**, from its evidence, is compared with what is committed now, rather than by
  time: an ERP extract or flux explanation is stamped when its row is inserted, which can be seconds before its
  transaction commits, so a check could start after the stamp and still miss the row.
  - ``erp_ties`` is out of date unless it tied to the latest accepted extract for the period;
  - ``flux_reviewed`` is out of date unless it saw every flux explanation for the period (they are insert-only, so
    their count is their version; the check counts them before it reads).

  Evidence from before these fields existed counts as out of date, so the check is simply run again.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final

from sqlalchemy import Connection, RowMapping, text

from close_contracts.config.close import GL_CHECKS

_CHECKLIST: Final = text("SELECT 1 FROM close_checklists WHERE entity_id = :e AND period = :p")
_TASKS: Final = text("SELECT * FROM close_tasks WHERE entity_id = :e AND period = :p ORDER BY position")
LEDGER_CHANGED: Final = text(
    "SELECT max(at) FROM ("
    " SELECT max(posted_at) AS at FROM journals WHERE entity_id = :e"
    " UNION ALL SELECT max(reconciled_at) FROM journaling_runs WHERE entity_id = :e AND (status = 'failed'"
    "   OR (status = 'reconciled' AND coalesce(lines_written, 0) + coalesce(rollups_written, 0) > 0))"
    ") AS changes"
)
LATEST_EXTRACT: Final = text(  # as the tie-out picks it (ledger.erp)
    "SELECT extract_id FROM erp_trial_balances WHERE entity_id = :e AND period = :p AND status = 'accepted' "
    "ORDER BY version DESC LIMIT 1"
)
EXPLANATIONS: Final = text("SELECT count(*) FROM flux_explanations WHERE entity_id = :e AND period = :p")


def has_checklist(tx: Connection, entity_id: str, period: str) -> bool:
    return tx.execute(_CHECKLIST, {"e": entity_id, "p": period}).first() is not None


def stale(
    task: RowMapping, ledger_changed: datetime | None, latest_extract: str | None, explanations: int
) -> str | None:
    """Why a done or prepared automatic task's check is out of date, or None if it isn't (see the module notes)."""
    if task["check_name"] not in GL_CHECKS or task["checked_at"] is None:
        return None
    if ledger_changed is not None and ledger_changed > task["checked_at"]:
        return "was checked before the ledger last changed"
    evidence: dict[str, Any] = task["evidence"] or {}
    if task["check_name"] == "erp_ties" and (
        evidence.get("extract_id") is None or evidence["extract_id"] != latest_extract
    ):
        return "tied to an ERP extract that is no longer the latest accepted one"
    if task["check_name"] == "flux_reviewed" and evidence.get("explanations") != explanations:
        return "was checked before the latest flux explanations"
    return None


def blockers(tx: Connection, entity_id: str, period: str) -> list[str]:
    """Every reason the period's checklist keeps it open; empty when the close may go ahead."""
    tasks = list(tx.execute(_TASKS, {"e": entity_id, "p": period}).mappings())
    changed = tx.execute(LEDGER_CHANGED, {"e": entity_id}).scalar()
    extract = tx.execute(LATEST_EXTRACT, {"e": entity_id, "p": period}).scalar()
    explanations = int(tx.execute(EXPLANATIONS, {"e": entity_id, "p": period}).scalar_one())
    reasons = [f"{t['task_id']} is {t['status']}" for t in tasks if t["status"] != "done"]
    latest = str(extract) if extract else None
    for t in tasks:
        why = stale(t, changed, latest, explanations) if t["status"] == "done" else None
        if why:
            reasons.append(f"{t['task_id']} {why}: check it again")
    return reasons
