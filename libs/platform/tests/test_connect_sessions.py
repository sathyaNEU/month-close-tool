"""The Spark Connect session pool's failures: an unreachable server is QueryUnavailableError, a 503 wherever
QueryBusyError is handled, and the next query starts a fresh session."""

from __future__ import annotations

from typing import Any

import pytest

from close_platform.query import QueryBusyError, QueryUnavailableError
from close_platform.query.connect import ConnectSessions


class _Session:
    def addTag(self, tag: str) -> None: ...  # noqa: N802 (the PySpark API)
    def removeTag(self, tag: str) -> None: ...  # noqa: N802
    def interruptTag(self, tag: str) -> None: ...  # noqa: N802
    def stop(self) -> None: ...


def test_a_server_that_cannot_be_reached_is_unavailable() -> None:
    def refuse(remote: str) -> Any:
        raise ConnectionRefusedError(f"{remote}: Connection refused")

    with pytest.raises(QueryUnavailableError):
        ConnectSessions("sc://nowhere:15002", builder=refuse).run(lambda _session: 1)


def test_a_server_that_goes_away_mid_query_is_unavailable_and_the_next_query_reconnects() -> None:
    built: list[_Session] = []

    def build(remote: str) -> _Session:
        built.append(_Session())
        return built[-1]

    def lost(session: Any) -> int:
        raise RuntimeError("<_MultiThreadedRendezvous: status = StatusCode.UNAVAILABLE, details = Socket closed>")

    sessions = ConnectSessions("sc://spark:15002", builder=build)
    with pytest.raises(QueryUnavailableError) as caught:
        sessions.run(lost)
    assert isinstance(caught.value, QueryBusyError)  # every read-path handler already turns that into a 503
    assert sessions.run(lambda _session: 7) == 7
    assert len(built) == 2
