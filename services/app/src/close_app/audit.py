"""The hash-chained audit log (Stage 4) and its verifier.

    python -m close_app.audit verify     # exit 0 when the chain is intact, 1 at the first broken position

- **Append.** An event is recorded in the transaction that makes the change it records, and written when that
  transaction commits: a listener on every engine writes the transaction's events just before its COMMIT. So the
  chain head (``last_seq``, ``last_hash``) is always the **last** lock the transaction takes, held only until
  the commit. Events get the next contiguous positions even when other transactions roll back, and appends
  never deadlock with the counters, periods, leases, runs or outbox rows a request locks first, however much
  work follows the call to :func:`append`.
- **Rollback.** A transaction that rolls back writes none of its events, and a savepoint that rolls back drops
  the events recorded since it began. A connection in autocommit mode has no commit to write them with, so
  audited changes run in a transaction.
- **The record.** A transaction's events are stamped with one ``clock_timestamp()``, read after the lock. Each
  hash is SHA-256 of the previous hash and the RFC 8785 JSON of the record, with the timestamp in one UTC format.
- **One statement under the lock** (Stage 12a, migration 0017). ``audit_append`` takes the head, stamps, hashes with
  Postgres's own SHA-256, inserts and moves the head, so the lock all commits share is held for that statement and
  the commit. The app sends each record's RFC 8785 JSON in three :func:`pieces` around the time and the position,
  which only the head gives; the verifier below recomputes every hash in Python. The function runs as its owner,
  and the app may not insert events or move the head itself.
- **Payloads** are limited to what survives ``jsonb`` unchanged (strings without NUL, JSON-safe integers,
  booleans, null, lists and string-keyed objects), so the verifier re-derives each hash from what Postgres
  returns.
- **Verification** needs contiguous positions from 1, each event linked to the previous hash, each hash
  matching its record, and the head matching the last event. Time order is not checked: positions carry
  the order.
- **The residual risk.** A database owner who rewrites the tail and recomputes every hash is not detected
  without an external checkpoint of the head (Stage 11).
"""

from __future__ import annotations

import hashlib
import json
import sys
import threading
import weakref
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import Connection, Engine, event, text

from close_contracts.canonical_json import MAX_SAFE_INTEGER, canonical_json

GENESIS: Final = bytes(32)
OUTCOMES: Final = frozenset({"ok", "denied"})


@dataclass(frozen=True)
class Event:
    actor: str
    action: str
    outcome: str = "ok"
    entity_ids: tuple[str, ...] = ()  # empty for a global event
    target: str | None = None
    payload: Mapping[str, Any] = field(default_factory=dict)


class PayloadError(ValueError):
    pass


class UnstorableTextError(PayloadError):
    """A string holds NUL, which Postgres cannot store: the request's input, so a 422 rather than a 500."""


def _check(value: Any, path: str = "payload") -> None:
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INTEGER:
            raise PayloadError(f"{path}: integers must be JSON-safe")
        return
    if isinstance(value, str):
        if "\x00" in value:
            raise UnstorableTextError(f"{path}: NUL cannot be stored")
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            _check(item, f"{path}[{i}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str) or "\x00" in key:
                raise UnstorableTextError(f"{path}: keys must be strings without NUL")
            _check(item, f"{path}.{key}")
        return
    raise PayloadError(f"{path}: {type(value).__name__} is not allowed (use strings for decimals and dates)")


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def record_hash(prev_hash: bytes, record: Mapping[str, Any]) -> bytes:
    return hashlib.sha256(prev_hash + canonical_json(dict(record))).digest()


def _record(seq: int, at: datetime, event: Event, request_id: str | None, payload: Any) -> dict[str, Any]:
    return {
        "seq": seq,
        "recorded_at": _stamp(at),
        "actor": event.actor,
        "action": event.action,
        "outcome": event.outcome,
        "entity_ids": sorted(event.entity_ids),
        "target": event.target,
        "request_id": request_id,
        "payload": payload,
    }


@dataclass(frozen=True)
class _Pending:
    event: Event
    request_id: str | None
    payload: dict[str, Any]


@dataclass
class _Buffer:
    """A transaction's events not yet written, and the buffer's length when each open savepoint began."""

    events: list[_Pending] = field(default_factory=list)
    savepoints: list[int] = field(default_factory=list)


_BUFFERS: weakref.WeakKeyDictionary[Connection, _Buffer] = weakref.WeakKeyDictionary()
_BUFFERS_LOCK: Final = threading.Lock()
_APPEND: Final = text("SELECT audit_append(CAST(:events AS jsonb))")


def _buffer(conn: Connection) -> _Buffer:
    with _BUFFERS_LOCK:
        found = _BUFFERS.get(conn)
        if found is None:
            found = _BUFFERS[conn] = _Buffer()
        return found


def _take(conn: Connection) -> _Buffer | None:
    with _BUFFERS_LOCK:
        return _BUFFERS.pop(conn, None)


def append(tx: Connection, event: Event, request_id: str | None = None) -> None:
    """Record ``event`` in the caller's transaction. It is written when the transaction commits, after every other
    lock the transaction takes, and it is dropped if the transaction, or a savepoint it was recorded in, rolls
    back. A payload that wouldn't round-trip is refused here, at once."""
    if event.outcome not in OUTCOMES:
        raise PayloadError(f"unknown outcome {event.outcome}")
    payload = dict(event.payload)
    _check(payload)
    if not tx.in_transaction():  # as running SQL would: the event commits or rolls back with what follows
        tx.begin()
    _buffer(tx).events.append(_Pending(event, request_id, payload))


def pieces(event: Event, request_id: str | None, payload: Any) -> tuple[str, str, str]:
    """The record's RFC 8785 JSON in three pieces around its time and its position, which only the chain's head
    gives: the record is ``before_time + stamp + before_seq + seq + after_seq``. RFC 8785 sorts the record's members
    as action, actor, entity_ids, outcome, payload, recorded_at, request_id, seq, target."""

    def j(value: Any) -> str:
        return canonical_json(value).decode()

    return (
        f'{{"action":{j(event.action)},"actor":{j(event.actor)},"entity_ids":{j(sorted(event.entity_ids))},'
        f'"outcome":{j(event.outcome)},"payload":{j(payload)},"recorded_at":"',
        f'","request_id":{j(request_id)},"seq":',
        f',"target":{j(event.target)}}}',
    )


def _write(tx: Connection, pending: list[_Pending]) -> None:
    """Append ``pending`` to the chain, in order, in one statement: the function takes the head's lock."""
    events = []
    for p in pending:
        before_time, before_seq, after_seq = pieces(p.event, p.request_id, p.payload)
        events.append(
            {
                "actor": p.event.actor,
                "action": p.event.action,
                "outcome": p.event.outcome,
                "entity_ids": sorted(p.event.entity_ids),
                "target": p.event.target,
                "request_id": p.request_id,
                "payload": p.payload,
                "before_time": before_time,
                "before_seq": before_seq,
                "after_seq": after_seq,
            }
        )
    tx.execute(_APPEND, {"events": json.dumps(events, ensure_ascii=False)})


# Listeners on every engine (the Engine class), so no engine and no transaction can commit without writing its
# events. SQLAlchemy calls "commit" just before the database COMMIT, while the transaction is still active.
@event.listens_for(Engine, "commit")
def _on_commit(conn: Connection) -> None:
    buffer = _take(conn)
    if buffer is not None and buffer.events:
        _write(conn, buffer.events)  # if this fails, the transaction doesn't commit and rolls back


@event.listens_for(Engine, "rollback")
def _on_rollback(conn: Connection) -> None:
    _take(conn)


@event.listens_for(Engine, "savepoint")
def _on_savepoint(conn: Connection, _name: str | None) -> None:
    buffer = _buffer(conn)
    buffer.savepoints.append(len(buffer.events))  # savepoints nest, so a stack: SQLAlchemy names them later


@event.listens_for(Engine, "rollback_savepoint")
def _on_rollback_savepoint(conn: Connection, _name: str, _context: object) -> None:
    buffer = _buffer(conn)
    if buffer.savepoints:
        del buffer.events[buffer.savepoints.pop() :]


@event.listens_for(Engine, "release_savepoint")
def _on_release_savepoint(conn: Connection, _name: str, _context: object) -> None:
    buffer = _buffer(conn)
    if buffer.savepoints:
        buffer.savepoints.pop()  # its events now belong to the enclosing transaction


@dataclass(frozen=True)
class Verdict:
    ok: bool
    events: int
    head_seq: int
    first_bad_seq: int | None = None
    reason: str | None = None

    def as_json(self) -> str:
        return json.dumps(self.__dict__, sort_keys=True)


_HEAD: Final = text("SELECT last_seq, last_hash FROM audit_chain_head WHERE id = 1")
_SLICE: Final = text(
    "SELECT seq, recorded_at, actor, action, outcome, entity_ids, target, request_id, payload, prev_hash, hash "
    "FROM audit_events WHERE seq > :after AND seq <= :last ORDER BY seq LIMIT :n"
)


@dataclass(frozen=True)
class Slice:
    """One stretch of the chain checked: from ``after`` (whose hash was ``prev`` going in) up to ``checked_to``, whose
    hash is ``prev`` coming out. ``done`` when the head was reached; ``ok`` False at the first event that breaks it."""

    head_seq: int
    after: int
    checked_to: int
    prev: bytes
    events: int
    done: bool
    ok: bool
    first_bad_seq: int | None = None
    reason: str | None = None


def verify_slice(
    conn: Connection, *, after: int, prev: bytes, limit: int, batch: int = 5000, head: tuple[int, bytes] | None = None
) -> Slice:
    """Check up to ``limit`` events after position ``after``, trusting only that ``prev`` is the hash there: every
    record and link from there on is recomputed (Stage 9c). Bounded by the head as read first: an event is appended in
    the same transaction that moves the head, so every event up to it is committed, and later ones are left out."""
    if head is None:  # a whole verification passes the head it read first, so every slice ends at the same place
        row = conn.execute(_HEAD).one()
        head = (int(row.last_seq), bytes(row.last_hash))
    head_seq, head_hash = head
    last, at, count = min(head_seq, after + limit), after, 0

    def broken(seq: int, reason: str) -> Slice:
        return Slice(head_seq, after, at, prev, count, False, False, seq, reason)

    while at < last:
        rows = conn.execute(_SLICE, {"after": at, "last": last, "n": batch}).all()
        if not rows:
            return broken(at + 1, f"position {at + 1} is missing")
        for r in rows:
            if r.seq != at + 1:
                return broken(at + 1, f"position {at + 1} is missing")
            if bytes(r.prev_hash) != prev:
                return broken(r.seq, "not linked to the previous event")
            event = Event(r.actor, r.action, r.outcome, tuple(r.entity_ids), r.target)
            if record_hash(prev, _record(r.seq, r.recorded_at, event, r.request_id, r.payload)) != bytes(r.hash):
                return broken(r.seq, "the record does not match its hash")
            prev, at, count = bytes(r.hash), r.seq, count + 1
    done = at == head_seq
    if done and head_hash != prev:
        return broken(at + 1, "the head does not match the last event")
    return Slice(head_seq, after, at, prev, count, done, True)


def verify(conn: Connection, batch: int = 5000) -> Verdict:
    """Check the whole chain up to the head as read first, one slice after another."""
    row = conn.execute(_HEAD).one()
    head = (int(row.last_seq), bytes(row.last_hash))
    head_seq = head[0]
    after, prev, count = 0, GENESIS, 0
    while True:
        part = verify_slice(conn, after=after, prev=prev, limit=max(head_seq - after, 1), batch=batch, head=head)
        count += part.events
        if not part.ok:
            return Verdict(False, count, part.head_seq, part.first_bad_seq, part.reason)
        if part.checked_to >= head_seq:
            return Verdict(True, count, head_seq)
        after, prev = part.checked_to, part.prev


def main(argv: list[str], engine: Engine | None = None) -> int:
    if argv != ["verify"]:
        sys.stderr.write("usage: python -m close_app.audit verify\n")
        return 2
    if engine is None:
        from close_platform.db.credentials import StaticCredentialProvider
        from close_platform.db.engine import make_engine

        engine = make_engine(StaticCredentialProvider.from_env(), pool_size=1, max_overflow=0)
    with engine.connect() as conn:
        verdict = verify(conn)
    sys.stdout.write(verdict.as_json() + "\n")
    return 0 if verdict.ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
