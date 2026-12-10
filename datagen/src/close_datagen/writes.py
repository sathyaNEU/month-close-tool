"""The datagen job's writes, made while the generator goes on generating (gate step 35's small run, Stage 16a)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Final

WRITE_WORKERS: Final = 4  # generated batches written side by side, a table's own in order
WRITE_ROWS: Final = 120_000  # rows written while the generator goes on; a larger batch goes alone, as it always did


class Writes:
    """The generator's batches written while it goes on generating, a few tables at a time.

    Most of a write's time is the lake's fixed cost: a frame from the rows, a Delta commit. One after another, the
    small run's writes took a third of its three minutes through the stack (gate step 35 at 186 s, in the 15e-1 run).
    Side by side they share that cost out, as the read-back's reads do.

    Each table's batches are written in the order they came, the first replacing the table and the rest appending,
    because each one waits for the one before it of the same table. The generator waits while ``WRITE_ROWS`` rows are
    waiting for the lake. A batch larger than that goes when nothing else is waiting, and the generator waits for it
    to be written, as it always did: a medium run's large batches (11 of its 60) are written as before, and at most
    ``WRITE_ROWS`` rows are written while it goes on, so the jobs container's memory stays near what its budget was
    measured with. A write that fails stops the next ``submit`` and every ``wait``, so a broken lake doesn't wait for
    the whole profile.
    """

    def __init__(self) -> None:
        self._pool = ThreadPoolExecutor(max_workers=WRITE_WORKERS, thread_name_prefix="write")
        self._room = threading.Condition()
        self._waiting = 0  # rows submitted and not yet written
        self._failed: BaseException | None = None
        self._last: dict[str, Future[None]] = {}
        self._all: list[Future[None]] = []

    def __enter__(self) -> Writes:
        return self

    def __exit__(self, *_: object) -> None:
        self._pool.shutdown(wait=True, cancel_futures=True)

    def submit(self, table: str, rows: int, write: Callable[[], None]) -> None:
        def room() -> bool:
            return self._failed is not None or not self._waiting or self._waiting + rows <= WRITE_ROWS

        with self._room:
            self._room.wait_for(room)
            if self._failed is not None:
                raise self._failed
            self._waiting += rows
        before = self._last.get(table)

        def task() -> None:
            try:
                if before is not None:
                    before.result()  # submitted earlier, so started earlier: a table's batches stay in order
                write()
            except BaseException as e:
                with self._room:
                    self._failed = self._failed or e
                raise
            finally:
                with self._room:
                    self._waiting -= rows
                    self._room.notify_all()

        future = self._pool.submit(task)
        self._last[table] = future
        self._all.append(future)
        if rows > WRITE_ROWS:
            future.result()  # a large batch is written before the generator goes on, as it always was

    def wait(self) -> None:
        """Every write submitted so far done; the first failure raised."""
        pending, self._all = self._all, []
        for future in pending:
            future.result()
