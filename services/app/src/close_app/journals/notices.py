"""The next approvers told (Stage 16d-2, ADR-0043): when a journal or a batch reaches a level of approval, on its
submission or when the level before approves it, each person who may approve that level hears at once.

- **Who:** each person who may approve the level in the journal's entity, by their own roles or through a group
  (``effective_roles``), and each person one of them has delegated to for that entity on that day. Not its
  preparers, not anyone who has already approved this submission, and not anyone the workspace says is gone.
- **How:** an ``approval_needed`` notification in the step's own transaction. Its key is the journal or batch, the
  submission, the level and the person, so a step replayed tells no one twice. The reminders follow as before.
- **Email waits for a transport.** Each notification written also puts an event on the outbox
  (``notification.email``, its aggregate the person). Its handler, :func:`deliver`, sends nothing until an email
  service is chosen: choosing one then changes only the handler.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Final
from uuid import UUID

from sqlalchemy import Connection, text

from close_app.authz import APPROVE_LEVEL, POLICY, Action, Role
from close_platform.outbox import Outbox, OutboxEvent

log = logging.getLogger(__name__)

# Who holds an action, and writing notifications: the reminders' (journals.tasks) and the close's too.
# Stage 13a: through their own grants or a group's (effective_roles, migration 0019); Stage 13c: not those the
# workspace says are gone
_HOLDERS: Final = text(
    "SELECT DISTINCT e.user_id FROM effective_roles e WHERE e.role = ANY (:roles) AND e.scope = :e "
    "AND NOT EXISTS (SELECT 1 FROM people p WHERE p.user_id = e.user_id AND p.gone_since IS NOT NULL)"
)
_NOTIFY_ALL: Final = text(
    "INSERT INTO notifications "
    "(notification_id, user_id, kind, dedup_key, entity_id, journal_id, batch_id, message, task_ref) "
    "SELECT * FROM unnest(CAST(:ids AS uuid[]), CAST(:users AS text[]), CAST(:kinds AS text[]), "
    "CAST(:keys AS text[]), CAST(:entities AS text[]), CAST(:journals AS uuid[]), CAST(:batches AS uuid[]), "
    "CAST(:messages AS text[]), CAST(:refs AS text[])) "
    "ON CONFLICT (dedup_key) DO NOTHING RETURNING notification_id, user_id"
)
TOPIC: Final = "notification.email"
KIND: Final = "approval_needed"
_DELEGATES: Final = text(
    "SELECT DISTINCT d.delegate FROM delegations d WHERE d.delegator = ANY (:holders) AND :e = ANY (d.entity_ids) "
    "AND d.starts_on <= :d AND d.ends_on >= :d AND d.revoked_at IS NULL "
    "AND NOT EXISTS (SELECT 1 FROM people p WHERE p.user_id = d.delegate AND p.gone_since IS NOT NULL)"
)
_JOURNAL_APPROVERS: Final = text(
    "SELECT approver, on_behalf_of FROM journal_approvals WHERE journal_id = :id AND submission = :s"
)
_BATCH_APPROVERS: Final = text(
    "SELECT DISTINCT a.approver, a.on_behalf_of FROM journal_approvals a "
    "JOIN journals j ON j.journal_id = a.journal_id WHERE a.batch_id = :b AND a.submission = j.submission"
)


def holders(tx: Connection, entity_id: str, action: Action) -> set[str]:
    roles = [r.value for r in Role if action in POLICY[r]]
    return {str(u) for (u,) in tx.execute(_HOLDERS, {"roles": roles, "e": entity_id})}


@dataclass(frozen=True)
class Notice:
    """A notification to write; a scheduler tick writes its notices together (:func:`notify_all`)."""

    user_id: str
    kind: str
    key: str
    entity_id: str
    message: str
    journal_id: uuid.UUID | None = None
    batch_id: uuid.UUID | None = None
    task_ref: str | None = None


def notify_all(tx: Connection, notices: Iterable[Notice]) -> int:
    """Write the notices whose keys aren't written yet, in one statement however many there are. Returns how many
    were written."""
    return len(notify_written(tx, notices))


def notify_written(tx: Connection, notices: Iterable[Notice]) -> list[tuple[uuid.UUID, str]]:
    """As :func:`notify_all`, returning each notification written and whose it is (Stage 16d-2)."""
    fresh = list({n.key: n for n in notices}.values())
    if not fresh:
        return []
    written = tx.execute(
        _NOTIFY_ALL,
        {
            "ids": [uuid.uuid4() for _ in fresh],
            "users": [n.user_id for n in fresh],
            "kinds": [n.kind for n in fresh],
            "keys": [n.key for n in fresh],
            "entities": [n.entity_id for n in fresh],
            "journals": [n.journal_id for n in fresh],
            "batches": [n.batch_id for n in fresh],
            "messages": [n.message for n in fresh],
            "refs": [n.task_ref for n in fresh],
        },
    )
    return [(row.notification_id, str(row.user_id)) for row in written]


def approvers_of(tx: Connection, journal_id: UUID, submission: int) -> set[str]:
    """Who has approved a journal's submission so far, in their own name or another's."""
    found: set[str] = set()
    for approver, on_behalf_of in tx.execute(_JOURNAL_APPROVERS, {"id": journal_id, "s": submission}):
        found |= {str(a) for a in (approver, on_behalf_of) if a}
    return found


def batch_approvers_of(tx: Connection, batch_id: UUID) -> set[str]:
    """Who has approved a batch's current submission so far, in their own name or another's."""
    found: set[str] = set()
    for approver, on_behalf_of in tx.execute(_BATCH_APPROVERS, {"b": batch_id}):
        found |= {str(a) for a in (approver, on_behalf_of) if a}
    return found


def tell(
    tx: Connection,
    *,
    entity_id: str,
    level: int,
    submission: int,
    label: str,
    involved: Iterable[str],
    on: date,
    journal_id: UUID | None = None,
    batch_id: UUID | None = None,
) -> int:
    """Tell the people who may approve ``level`` that the journal or batch waits for them. Returns how many were told
    (none already told for this submission and level)."""
    may = holders(tx, entity_id, APPROVE_LEVEL[level])
    delegates = (
        {str(u) for (u,) in tx.execute(_DELEGATES, {"holders": sorted(may), "e": entity_id, "d": on})} if may else set()
    )
    subject = f"journal:{journal_id}" if journal_id is not None else f"batch:{batch_id}"
    message = f"{entity_id} {label} waits for your level {level} approval"
    key = f"{KIND}:{subject}:{submission}:{level}"
    notices = [
        Notice(user, KIND, f"{key}:{user}", entity_id, message, journal_id=journal_id, batch_id=batch_id)
        for user in sorted((may | delegates) - set(involved))
    ]
    written = notify_written(tx, notices)
    outbox = Outbox()
    for notification_id, user_id in written:
        payload = {
            "notification_id": str(notification_id),
            "user_id": user_id,
            "kind": KIND,
            "entity_id": entity_id,
            "journal_id": str(journal_id) if journal_id is not None else None,
            "batch_id": str(batch_id) if batch_id is not None else None,
            "message": message,
        }
        outbox.publish(tx, OutboxEvent(uuid.uuid4(), TOPIC, f"person:{user_id}", payload))
    return len(written)


def deliver(event: OutboxEvent) -> None:
    """The email a notification would send. No email service is chosen yet, so nothing is sent: the notification in
    the app is the only one. The event is done with, not retried."""
    log.info(
        "notification email not sent: no email service is chosen",
        extra={"notification_id": event.payload.get("notification_id"), "event_id": str(event.event_id)},
    )
