"""The jar fetcher tries again when Maven Central is busy (a 429 met in CI) or a connection drops, and not when the
answer won't change."""

from __future__ import annotations

import io
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

from tools.fetch_jars import ATTEMPTS, download


def refused(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://repo1.maven.org/maven2/x.jar", code, "busy", headers, io.BytesIO())


class Opener:
    def __init__(self, *answers: Exception | bytes) -> None:
        self.answers = list(answers)
        self.calls = 0

    def __call__(self, url: str, timeout: float) -> Any:
        self.calls += 1
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)


def test_a_busy_or_dropped_answer_is_tried_again_after_the_pause_it_asks_for(tmp_path: Path) -> None:
    pauses: list[float] = []
    opener = Opener(refused(429, "7"), refused(503), urllib.error.URLError("reset"), b"jar bytes")
    download("https://repo1.maven.org/maven2/x.jar", tmp_path / "x.part", opener=opener, sleep=pauses.append)
    assert (tmp_path / "x.part").read_bytes() == b"jar bytes"
    assert pauses == [7.0, 4.0, 8.0]  # Retry-After when given, else doubling


def test_an_answer_that_wont_change_fails_at_once_and_a_busy_one_after_every_attempt(tmp_path: Path) -> None:
    pauses: list[float] = []
    with pytest.raises(urllib.error.HTTPError, match="404"):
        download("u", tmp_path / "a", opener=Opener(refused(404)), sleep=pauses.append)
    assert pauses == []
    busy = Opener(*[refused(429, "1")] * ATTEMPTS)
    with pytest.raises(urllib.error.HTTPError, match="429"):
        download("u", tmp_path / "b", opener=busy, sleep=pauses.append)
    assert busy.calls == ATTEMPTS
    assert pauses == [1.0] * (ATTEMPTS - 1)
