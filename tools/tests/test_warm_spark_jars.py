"""CI resolves Spark's packages once before the suites, trying again while Maven Central is busy."""

from __future__ import annotations

from tools.warm_spark_jars import ATTEMPTS, pause, warm


def test_the_pause_grows_and_is_bounded() -> None:
    assert [pause(n) for n in range(1, 6)] == [20.0, 40.0, 80.0, 160.0, 160.0]


def test_a_busy_maven_central_is_tried_again_until_it_answers() -> None:
    answers = iter([1, 1, 0])
    slept: list[float] = []
    assert warm(lambda: next(answers), slept.append) == 3
    assert slept == [20.0, 40.0]


def test_it_gives_up_after_its_attempts_without_a_last_pause() -> None:
    calls: list[int] = []
    slept: list[float] = []

    def failing() -> int:
        calls.append(1)
        return 1

    assert warm(failing, slept.append) == 0
    assert len(calls) == ATTEMPTS
    assert len(slept) == ATTEMPTS - 1
