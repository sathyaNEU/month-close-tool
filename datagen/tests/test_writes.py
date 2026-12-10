"""The datagen job's writes, made while the generator goes on (gate step 35's small run): each table's batches in
order and other tables' beside them, at most ``WRITE_ROWS`` rows written at a time, a larger batch written before the
generator goes on, and a failed write stopping it."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest

from close_datagen.writes import WRITE_ROWS, Writes

WAIT_S = 5.0  # long enough for a loaded machine; a passing test never waits it out


def _in_thread(go: Callable[[], None]) -> threading.Thread:
    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    return thread


def test_a_tables_batches_are_written_in_order_and_other_tables_beside_them() -> None:
    done: list[tuple[str, int]] = []
    together = threading.Barrier(2, timeout=WAIT_S)  # broken unless two tables' first batches are written at once

    def batch(table: str, n: int, *, meet: bool = False) -> Callable[[], None]:
        def write() -> None:
            if meet:
                together.wait()
            time.sleep(0.01 * (3 - n))  # later batches would finish first if they weren't kept in order
            done.append((table, n))

        return write

    with Writes() as writes:
        writes.submit("a", 10, batch("a", 0, meet=True))
        writes.submit("b", 10, batch("b", 0, meet=True))
        writes.submit("a", 10, batch("a", 1))
        writes.submit("a", 10, batch("a", 2))
        writes.wait()
    assert [n for table, n in done if table == "a"] == [0, 1, 2]
    assert ("b", 0) in done


def test_the_generator_waits_while_write_rows_rows_are_being_written() -> None:
    release = threading.Event()
    with Writes() as writes:
        half = WRITE_ROWS // 2
        writes.submit("a", half, lambda: release.wait(WAIT_S))
        writes.submit("b", half, lambda: release.wait(WAIT_S))  # the two fill the budget, and are both written
        third = _in_thread(lambda: writes.submit("c", 1, lambda: None))
        third.join(0.2)
        assert third.is_alive()  # one row more waits for room
        release.set()
        third.join(WAIT_S)
        assert not third.is_alive()
        writes.wait()


def test_a_larger_batch_is_written_alone_before_the_generator_goes_on() -> None:
    release = threading.Event()
    written: list[str] = []

    def large() -> None:
        time.sleep(0.05)
        written.append("large")

    with Writes() as writes:
        writes.submit("a", 1, lambda: (release.wait(WAIT_S), written.append("a")))
        alone = _in_thread(lambda: writes.submit("b", WRITE_ROWS + 1, large))
        alone.join(0.2)
        assert alone.is_alive()  # waits until nothing else is being written
        release.set()
        alone.join(WAIT_S)
        assert written == ["a", "large"]  # and was written before submit returned


def test_a_failed_write_stops_the_generator_and_the_tables_later_batches() -> None:
    fail = threading.Event()
    later: list[str] = []

    def broken() -> None:
        fail.wait(WAIT_S)
        raise OSError("the lake is down")

    with Writes() as writes:
        writes.submit("a", 1, broken)
        writes.submit("a", 1, lambda: later.append("a"))  # submitted before the failure is known
        fail.set()
        with pytest.raises(OSError, match="the lake is down"):
            writes.wait()
        with pytest.raises(OSError, match="the lake is down"):
            writes.submit("b", 1, lambda: later.append("b"))
    assert later == []
