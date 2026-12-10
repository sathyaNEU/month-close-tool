"""The ERP adapter's work in the app (Stage 16c-1, ADR-0042).

- **Checking before posting** (:func:`check_candidates`): before a posting run's transaction, the journals it would
  take now are sent to the ERP's check. The run then freezes only those the ERP accepted at the revision it checked;
  one it refused stays approved, with the ERP's reason and when on it, and the run lists it as skipped with why. One
  approved since, changed since, or that the ERP couldn't be asked about, waits for the next run.
- **Sending** (:func:`send_posted`, a scheduler task): journals the GL took and the ERP hasn't yet are claimed (``FOR
  UPDATE SKIP LOCKED``, ``erp_sent_at``), sent outside any transaction, and settled: accepted ones become
  ``erp_confirmed`` with the ERP's document and link, rejected ones ``erp_rejected`` with its message. A reversal of a
  confirmed journal is sent as a reversal of its document; a reversal of a rejected one is never sent (``erp_skip``).
  When the ERP can't be asked, the journals stay posted and are claimed again after ``RETRY``. A journal a file extract
  holds (Stage 16c-2) is never sent: the ERP takes each journal once.
- **Every answer** is kept in ``erp_postings``, with the call, the adapter, the outcome and the ERP's code, message,
  document and link.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import Connection, Engine, RowMapping, text

from close_app.erp import ErpAdapter, ErpAnswer, ErpJournal, ErpLine
from close_app.journals import store

SYSTEM: Final = "system:erp"
BATCH: Final = 100  # journals a tick of the sending task takes
RETRY: Final = "5 minutes"  # a claim older than this is taken again: the ERP didn't answer, or an instance stopped
_LINES: Final = text(
    "SELECT l.journal_id, l.line_no, l.account, l.side, l.amount_minor, l.dimensions FROM journal_lines l "
    "JOIN journals j ON j.journal_id = l.journal_id AND j.revision = l.revision WHERE l.journal_id = ANY (:ids) "
    "ORDER BY l.journal_id, l.line_no"
)
_RECORD: Final = text(
    "INSERT INTO erp_postings (posting_id, journal_id, revision, call, adapter, outcome, code, message, document_id, "
    "url, requested_by) VALUES (:id, :j, :r, :call, :adapter, :outcome, :code, :message, :doc, :url, :by)"
)
_REFUSED: Final = text(
    "UPDATE journals SET erp_check_reason = :why, erp_checked_at = clock_timestamp() "
    "WHERE journal_id = :id AND revision = :r AND status = 'approved'"
)
_ACCEPTED_CHECK: Final = text(
    "UPDATE journals SET erp_check_reason = NULL, erp_checked_at = clock_timestamp() "
    "WHERE journal_id = :id AND revision = :r AND status = 'approved'"
)
_CLAIM: Final = text(
    "UPDATE journals SET erp_sent_at = clock_timestamp() WHERE journal_id IN ("
    "SELECT journal_id FROM journals WHERE status = 'posted' AND NOT erp_skip "
    "AND (CAST(:all_entities AS boolean) OR entity_id = ANY (:e)) "
    "AND (erp_sent_at IS NULL OR erp_sent_at < clock_timestamp() - CAST(:retry AS interval)) "
    # Stage 16c-2: never one a file extract holds: the ERP takes a journal once, by its connector or in a file
    "AND NOT EXISTS (SELECT FROM journal_extract_journals x WHERE x.journal_id = journals.journal_id) "
    "ORDER BY posted_at, journal_id LIMIT :n FOR UPDATE SKIP LOCKED) RETURNING *"
)
_CONFIRMED: Final = text(
    "UPDATE journals SET status = 'erp_confirmed', erp_document_id = :doc, erp_document_url = :url, "
    "erp_confirmed_at = clock_timestamp(), erp_confirmed_by = :by, row_version = row_version + 1 "
    "WHERE journal_id = :id AND status = 'posted' AND revision = :r"
)
_REJECTED: Final = text(
    "UPDATE journals SET status = 'erp_rejected', erp_message = :message, erp_rejected_at = clock_timestamp(), "
    "row_version = row_version + 1 WHERE journal_id = :id AND status = 'posted' AND revision = :r"
)
_ORIGINAL: Final = text("SELECT journal_id, status, erp_document_id, revision FROM journals WHERE journal_id = :id")


@dataclass(frozen=True)
class Checked:
    """The ERP's check of a posting run's candidates: each journal's answer at the revision checked."""

    adapter: str
    answers: Mapping[str, tuple[int, ErpAnswer]]


def to_erp(conn: Connection, rows: Sequence[RowMapping]) -> list[ErpJournal]:
    """The journals as the ERP is sent them, with their lines at their current revision."""
    lines: dict[str, list[ErpLine]] = {}
    ids = [r["journal_id"] for r in rows]
    for start in range(0, len(ids), 1000):
        for line in conn.execute(_LINES, {"ids": ids[start : start + 1000]}).mappings():
            lines.setdefault(str(line["journal_id"]), []).append(
                ErpLine(str(line["account"]), line["side"], int(line["amount_minor"]), dict(line["dimensions"] or {}))
            )
    return [
        ErpJournal(
            journal_id=str(r["journal_id"]),
            revision=int(r["revision"]),
            entity_id=str(r["entity_id"]),
            number=int(r["number"]),
            period=str(r["period"]),
            accounting_date=str(r["accounting_date"]),
            currency=str(r["currency"]),
            description=str(r["description"])[:500],
            lines=tuple(lines.get(str(r["journal_id"]), [])),
        )
        for r in rows
    ]


def record(
    tx: Connection,
    answers: Iterable[tuple[int, ErpAnswer]],
    *,
    call: str,
    adapter: str,
    by: str,
) -> None:
    """Keep each answer, with the revision it is for."""
    for revision, a in answers:
        tx.execute(
            _RECORD,
            {
                "id": uuid.uuid4(), "j": uuid.UUID(a.journal_id), "r": revision, "call": call, "adapter": adapter,
                "outcome": a.outcome, "code": a.code, "message": a.message, "doc": a.document_id, "url": a.url,
                "by": by,
            },
        )  # fmt: skip


# ---------------------------------------------------------------------------------------------- checking


def check_candidates(adapter: ErpAdapter, engine: Engine, rows: Sequence[RowMapping]) -> Checked:
    """Ask the ERP about these approved journals, outside any transaction."""
    with engine.connect() as conn:
        journals = to_erp(conn, rows)
    answers = adapter.check(journals)
    return Checked(adapter.name, {a.journal_id: (j.revision, a) for j, a in zip(journals, answers, strict=True)})


def why_not(checked: Checked, row: RowMapping) -> str | None:
    """Why a posting run leaves this journal approved after the ERP's check (None: the ERP accepted it as it is)."""
    found = checked.answers.get(str(row["journal_id"]))
    if found is None:
        return "the ERP hasn't checked it yet: the next run does"
    revision, answer = found
    if revision != int(row["revision"]):
        return "it changed since the ERP checked it: the next run checks it again"
    if answer.outcome == "accepted":
        return None
    if answer.outcome == "refused":
        return f"the ERP refused it: {answer.message or answer.code or 'no reason given'}"
    return f"the ERP couldn't check it: {answer.message or 'no answer'}"


def settle_check(tx: Connection, checked: Checked, by: str) -> None:
    """Record the check's answers, and mark each refused journal with the ERP's reason (cleared once accepted)."""
    record(tx, checked.answers.values(), call="check", adapter=checked.adapter, by=by)
    for revision, a in checked.answers.values():
        if a.outcome == "refused":
            why = (a.message or a.code or "refused")[:2000]
            tx.execute(_REFUSED, {"id": uuid.UUID(a.journal_id), "r": revision, "why": why})
        elif a.outcome == "accepted":
            tx.execute(_ACCEPTED_CHECK, {"id": uuid.UUID(a.journal_id), "r": revision})


# ---------------------------------------------------------------------------------------------- sending


def send_posted(adapter: ErpAdapter, engine: Engine, entity_ids: frozenset[str]) -> int:
    """Send the journals the GL took and the ERP hasn't yet. Returns how many the ERP accepted or rejected."""
    claim = {"all_entities": not entity_ids, "e": sorted(entity_ids), "n": BATCH, "retry": RETRY}
    with engine.begin() as tx:
        claimed = list(tx.execute(_CLAIM, claim).mappings())
        originals = {
            str(r["journal_id"]): tx.execute(_ORIGINAL, {"id": r["reverses_journal_id"]}).mappings().first()
            for r in claimed
            if r["source"] == "reversal" and r["reverses_journal_id"] is not None
        }
        journals = to_erp(tx, claimed)
    if not claimed:
        return 0
    answers: dict[str, ErpAnswer] = {}
    calls: dict[str, str] = {}
    to_post = []
    for j in journals:
        original = originals.get(j.journal_id)
        if original is not None and original["status"] == "erp_confirmed" and original["erp_document_id"]:
            answers[j.journal_id] = _as_reversal(
                adapter.reverse(str(original["journal_id"]), int(original["revision"]), original["erp_document_id"]),
                j.journal_id,
            )
            calls[j.journal_id] = "reverse"
        else:
            to_post.append(j)
    for a in adapter.post(to_post):
        answers[a.journal_id] = a
        calls[a.journal_id] = "post"
    return _settle_sent(engine, adapter.name, claimed, answers, calls)


def _as_reversal(answer: ErpAnswer, reversal_id: str) -> ErpAnswer:
    """A reversal call answers for the original journal: its answer is the reversal journal's."""
    return ErpAnswer(reversal_id, answer.outcome, answer.code, answer.message, answer.document_id, answer.url)


def _settle_sent(
    engine: Engine,
    adapter: str,
    claimed: Sequence[RowMapping],
    answers: Mapping[str, ErpAnswer],
    calls: Mapping[str, str],
) -> int:
    settled = 0
    with engine.begin() as tx:
        for row in claimed:
            a = answers.get(str(row["journal_id"]))
            if a is None:
                continue
            record(tx, [(int(row["revision"]), a)], call=calls[a.journal_id], adapter=adapter, by=SYSTEM)
            if a.outcome == "accepted" and a.document_id:
                params: dict[str, Any] = {"id": row["journal_id"], "r": row["revision"], "doc": a.document_id,
                                          "url": a.url, "by": SYSTEM}  # fmt: skip
                if tx.execute(_CONFIRMED, params).rowcount == 1:
                    new = store.reload(tx, row)
                    store.history(tx, action="erp_confirm", actor=SYSTEM, journal=new, from_status="posted",
                                  to_status="erp_confirmed")  # fmt: skip
                    store.audit_event(tx, SYSTEM, "erp_confirm", new, None, document_id=a.document_id, adapter=adapter)
                    settled += 1
            elif a.outcome == "rejected":
                message = (a.message or a.code or "rejected by the ERP")[:2000]
                if tx.execute(_REJECTED, {"id": row["journal_id"], "r": row["revision"], "message": message}).rowcount:
                    new = store.reload(tx, row)
                    store.history(tx, action="erp_reject", actor=SYSTEM, journal=new, from_status="posted",
                                  to_status="erp_rejected", reason=message[:500])  # fmt: skip
                    store.audit_event(
                        tx, SYSTEM, "erp_reject", new, None, code=a.code, message=message, adapter=adapter
                    )
                    settled += 1
            # failed: the journal stays posted, claimed until RETRY passes
    return settled
