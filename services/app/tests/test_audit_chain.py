"""The hash-chained audit log (Gate 4): contiguous appends, exact round trips, rollback, concurrency, and
tampering by the migrator role detected by the verifier."""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, event, text
from sqlalchemy.exc import OperationalError

from close_app import audit
from close_contracts.canonical_json import canonical_json

pytestmark = pytest.mark.pg


def _append(engine: Engine, n: int = 1, **payload: Any) -> None:
    with engine.begin() as tx:
        for i in range(n):
            audit.append(tx, audit.Event("u1", "test.event", entity_ids=("US01",), target=f"t{i}", payload=payload))


def _verify(engine: Engine) -> audit.Verdict:
    with engine.connect() as conn:
        return audit.verify(conn)


def test_appends_are_contiguous_and_verify(engine: Engine) -> None:
    _append(engine, 3)
    _append(engine, 2, note="second batch")
    verdict = _verify(engine)
    assert verdict.ok, verdict
    assert (verdict.events, verdict.head_seq) == (5, 5)


def test_an_append_during_verification_is_not_reported_as_tampering(engine: Engine) -> None:
    _append(engine, 3)
    with engine.connect() as conn:
        real_execute = conn.execute
        appended = False

        def execute(statement: Any, *args: Any, **kw: Any) -> Any:
            nonlocal appended
            result = real_execute(statement, *args, **kw)
            if not appended and "audit_chain_head" in str(statement):
                appended = True
                _append(engine)  # commits between the verifier's read of the head and its reads of the events
            return result

        conn.execute = execute  # type: ignore[method-assign]
        verdict = audit.verify(conn)
    assert appended
    assert verdict.ok, verdict
    assert (verdict.events, verdict.head_seq) == (3, 3)
    assert _verify(engine).events == 4


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"text": 'naïve café \u2028 \U0001f600 "quoted" \\ back\n', "nested": [1, {"z": None, "a": True}]},
        {"\U0001f600": 1, "\uffff": 2, "": [], "a\u0001": "\u007f"},  # RFC 8785 sorts names by UTF-16 code units
    ],
)
def test_the_pieces_around_the_time_and_position_are_the_records_canonical_json(payload: dict[str, Any]) -> None:
    """Stage 12a: the database joins the pieces with the time and the position it reads under the lock; joined,
    they are the record the verifier hashes."""
    happened = audit.Event("ané", "test.event", "denied", ("US01", "EU01"), 'target "1"\n', payload)
    for at, seq, request_id in (
        (datetime(2026, 12, 9, 1, 2, 3, tzinfo=UTC), 1, None),
        (datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=UTC), 2**53 - 1, "req-0001"),
    ):
        before_time, before_seq, after_seq = audit.pieces(happened, request_id, payload)
        joined = before_time + audit._stamp(at) + before_seq + str(seq) + after_seq
        assert joined.encode() == canonical_json(audit._record(seq, at, happened, request_id, payload))


def test_a_commit_appends_its_events_in_one_statement(engine: Engine) -> None:
    """Stage 12a: the head's lock, which every audited commit shares, is held for one statement and the commit."""
    ran: list[str] = []

    def count(*args: Any) -> None:
        ran.append(str(args[2]))

    with engine.begin() as tx:
        for i in range(3):
            audit.append(tx, audit.Event("u1", "test.event", entity_ids=("US01",), target=f"t{i}"))
        event.listen(engine, "before_cursor_execute", count)  # from here: what the commit runs
    event.remove(engine, "before_cursor_execute", count)
    assert len(ran) == 1
    assert "audit_append" in ran[0]
    verdict = _verify(engine)  # the function's hashes are the ones the verifier recomputes in Python
    assert verdict.ok, verdict
    assert verdict.events == 3


def test_payloads_round_trip_exactly(engine: Engine) -> None:
    payload = {
        "big": 2**53 - 1,
        "negative": -(2**53 - 1),
        "text": 'naïve café \u2028 \U0001f600 "quoted" \\ back',
        "nested": {"b": [1, {"c": None, "a": True}], "a": ""},
        "empty": {},
    }
    _append(engine, 1, **payload)
    assert _verify(engine).ok
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT payload FROM audit_events")).scalar_one()
    assert stored == payload


@pytest.mark.parametrize(
    "payload",
    [{"x": 1.5}, {"x": 2**53}, {"x": "nul\x00"}, {"x": {"\x00k": 1}}, {"x": b"bytes"}],
)
def test_payloads_that_would_not_round_trip_are_refused(engine: Engine, payload: dict[str, Any]) -> None:
    with pytest.raises(audit.PayloadError), engine.begin() as tx:
        audit.append(tx, audit.Event("u1", "test.event", payload=payload))
    assert _verify(engine).events == 0


def test_a_rolled_back_change_leaves_no_event_and_no_gap(engine: Engine) -> None:
    _append(engine, 1)

    def failing_change() -> None:
        with engine.begin() as tx:
            audit.append(tx, audit.Event("u1", "test.event"))
            raise RuntimeError("the change failed after its event was appended")

    with pytest.raises(RuntimeError):
        failing_change()
    _append(engine, 1)
    verdict = _verify(engine)
    assert verdict.ok
    assert verdict.events == 2


def test_concurrent_appends_never_fork_or_gap(engine: Engine) -> None:
    errors: list[BaseException] = []

    def worker(i: int) -> None:
        try:
            for j in range(10):
                with engine.begin() as tx:
                    audit.append(tx, audit.Event(f"w{i}", "test.event", target=str(j)))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    verdict = _verify(engine)
    assert verdict.ok, verdict
    assert verdict.events == 80


def test_work_after_an_append_never_deadlocks_with_a_writer_that_locked_first(engine: Engine) -> None:
    """T1 records an event, then needs a lock T2 holds; T2 then records its own event and commits. When an append
    locked the head at once, T1 held the head while waiting for T2, and T2 waited for the head: a deadlock, a 500.
    Now the head is locked at commit, after everything else."""
    t1_recorded, t2_locked = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def first() -> None:
        try:
            with engine.begin() as tx:
                audit.append(tx, audit.Event("t1", "test.event", target="t1"))  # e.g. approving an accrual...
                t1_recorded.set()
                t2_locked.wait(5)
                tx.execute(text("SELECT pg_advisory_xact_lock(4242)"))  # ...then creating its reversal
        except BaseException as exc:
            errors.append(exc)

    def second() -> None:
        try:
            with engine.begin() as tx:
                tx.execute(text("SELECT pg_advisory_xact_lock(4242)"))  # e.g. a journal create holding the counter
                t2_locked.set()
                t1_recorded.wait(5)
                time.sleep(0.3)  # T1 is now waiting for this lock
                audit.append(tx, audit.Event("t2", "test.event", target="t2"))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert errors == []
    verdict = _verify(engine)
    assert verdict.ok, verdict
    with engine.connect() as conn:
        assert conn.execute(text("SELECT target FROM audit_events ORDER BY seq")).scalars().all() == ["t2", "t1"]


def test_a_savepoint_that_rolls_back_drops_only_its_events(engine: Engine) -> None:
    with engine.begin() as tx:
        audit.append(tx, audit.Event("u1", "test.event", target="kept-1"))
        savepoint = tx.begin_nested()  # as an automatic reversal that fails does
        audit.append(tx, audit.Event("u1", "test.event", target="dropped"))
        savepoint.rollback()
        audit.append(tx, audit.Event("u1", "test.event", target="kept-2"))
    assert _verify(engine).ok
    with engine.connect() as conn:
        assert conn.execute(text("SELECT target FROM audit_events ORDER BY seq")).scalars().all() == [
            "kept-1",
            "kept-2",
        ]


def test_when_the_events_cannot_be_written_nothing_commits(engine: Engine, admin_engine: Engine) -> None:
    _append(engine, 1)

    def record_two_events() -> None:
        with engine.begin() as tx:
            tx.execute(text("SET LOCAL lock_timeout = '200ms'"))
            audit.append(tx, audit.Event("u1", "test.event", target="never"))
            audit.append(tx, audit.Event("u1", "test.event", target="never either"))

    with admin_engine.connect() as holder:
        holder.execute(text("SELECT 1 FROM audit_chain_head WHERE id = 1 FOR UPDATE"))  # the head is busy
        with pytest.raises(OperationalError, match="lock"):
            record_two_events()
        holder.rollback()
    verdict = _verify(engine)
    assert verdict.ok, verdict
    assert verdict.events == 1  # neither event, and so nothing the transaction changed, was committed


TAMPERS = {
    "edit a payload": 'UPDATE audit_events SET payload = \'{"note": "changed"}\' WHERE seq = 2',
    "edit an actor": "UPDATE audit_events SET actor = 'someone else' WHERE seq = 3",
    "delete an event": "DELETE FROM audit_events WHERE seq = 2",
    "truncate the tail": "DELETE FROM audit_events WHERE seq >= 4",
    "reorder two events": (
        "UPDATE audit_events SET seq = CASE seq WHEN 2 THEN 1002 WHEN 3 THEN 2 END WHERE seq IN (2, 3); "
        "UPDATE audit_events SET seq = 3 WHERE seq = 1002"
    ),
    "move the head back": "UPDATE audit_chain_head SET last_seq = 3",
}


@pytest.mark.parametrize("tamper", sorted(TAMPERS))
def test_tampering_as_the_migrator_is_detected(engine: Engine, admin_engine: Engine, tamper: str) -> None:
    _append(engine, 5, note="original")
    assert _verify(engine).ok
    with admin_engine.begin() as tx:
        for statement in TAMPERS[tamper].split("; "):
            tx.execute(text(statement))
    verdict = _verify(engine)
    assert not verdict.ok, tamper
    assert verdict.first_bad_seq is not None


@pytest.mark.xfail(strict=True, reason="a database owner can rewrite the tail and recompute the chain (ADR-0014)")
def test_a_recomputed_chain_is_detected(engine: Engine, admin_engine: Engine) -> None:
    _append(engine, 3, note="original")
    with admin_engine.begin() as tx:
        rows = tx.execute(text("SELECT * FROM audit_events ORDER BY seq")).mappings().all()
        prev = audit.GENESIS
        for r in rows:
            event = audit.Event(r["actor"], r["action"], r["outcome"], tuple(r["entity_ids"]), r["target"])
            payload = {"note": "rewritten"}
            record = audit._record(r["seq"], r["recorded_at"], event, r["request_id"], payload)
            digest = audit.record_hash(prev, record)
            tx.execute(
                text(
                    "UPDATE audit_events SET payload = CAST(:p AS jsonb), prev_hash = :prev, hash = :h WHERE seq = :s"
                ),
                {"p": '{"note": "rewritten"}', "prev": prev, "h": digest, "s": r["seq"]},
            )
            prev = digest
        tx.execute(text("UPDATE audit_chain_head SET last_hash = :h"), {"h": prev})
    assert not _verify(engine).ok


def test_the_cli_verifies_and_reports(engine: Engine, capsys: pytest.CaptureFixture[str]) -> None:
    _append(engine, 2)
    assert audit.main(["verify"], engine) == 0
    assert '"ok": true' in capsys.readouterr().out
    assert audit.main(["nonsense"], engine) == 2
