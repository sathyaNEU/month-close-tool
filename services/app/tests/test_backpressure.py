"""Backpressure (Stage 12a): when an instance's capacity is in use, a request hears so at once, and when to try again.

- **The database pool.** Every connection in use past the pool's wait is a 503 with Retry-After, never a 500 after
  SQLAlchemy's default 30 s.
- **The read path.** Busy, unreachable or slow, it answers the same wherever it is called from: a 503 with
  Retry-After, or a 504. The vault's and the calendars' lookups had no mapping of their own, so they were 500s.
- **The handlers' threads.** Their pool is sized by a setting, applied when the app starts.
"""

from __future__ import annotations

import time
from typing import NoReturn

import anyio.to_thread
import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import h
from pgtestkit import TEST_PG, read_env
from sqlalchemy import Engine

from close_app.context import AppContext, build_context
from close_app.main import create_app
from close_app.settings import Settings
from close_platform.compute.fake import FakeComputeBackend
from close_platform.db.credentials import StaticCredentialProvider
from close_platform.db.engine import make_engine
from close_platform.query import QueryBusyError, QueryTimeoutError, QueryUnavailableError

pytestmark = pytest.mark.pg


def test_an_exhausted_pool_is_a_503_with_retry_after_within_its_wait(engine: Engine, settings: Settings) -> None:
    env = read_env("pg-app.env")
    tiny = make_engine(
        StaticCredentialProvider(env["PGPASSWORD"]),
        pool_size=1,
        max_overflow=0,
        pool_timeout_s=0.3,
        overrides={**TEST_PG, "user": env["PGUSER"]},
    )
    try:
        app = create_app(context=build_context(settings, engine=tiny, compute=FakeComputeBackend()))
        with TestClient(app) as client:
            headers = {"X-Forwarded-User": "1001", "X-Forwarded-Email": "a@example.com"}
            assert client.get("/api/v1/whoami", headers=headers).status_code == 200
            with tiny.connect():  # the only connection, held
                started = time.monotonic()
                busy = client.get("/api/v1/whoami", headers=headers)
                waited = time.monotonic() - started
            assert (busy.status_code, busy.headers.get("retry-after")) == (503, "2"), busy.text
            assert busy.json()["title"] == "The database is busy"
            assert waited < 2
            assert client.get("/api/v1/whoami", headers=headers).status_code == 200  # free again
    finally:
        tiny.dispose()


def test_the_handlers_thread_pool_is_sized_by_its_setting(engine: Engine, settings: Settings) -> None:
    sized = settings.model_copy(update={"worker_threads": 7})
    app = create_app(context=build_context(sized, engine=engine, compute=FakeComputeBackend()))
    with TestClient(app) as client:
        assert client.portal is not None
        assert client.portal.call(lambda: anyio.to_thread.current_default_thread_limiter().total_tokens) == 7


class _FailingVault:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    def reveal(self, *_: object) -> NoReturn:
        raise self.exc

    search = reveal


@pytest.mark.parametrize(
    ("exc", "status", "title"),
    [
        (QueryBusyError("every SQL warehouse slot is taken"), 503, "The read path is busy"),
        (QueryUnavailableError("the warehouse can't be reached"), 503, "The read path is unavailable"),
        (QueryTimeoutError("the statement ran past its timeout"), 504, "The query timed out"),
    ],
)
def test_a_read_path_failure_in_any_lookup_is_retryable(
    client: TestClient, engine: Engine, ctx: AppContext, exc: Exception, status: int, title: str
) -> None:
    assign(engine, "pii-viewer", "pii_viewer", "US01")
    ctx.vault = _FailingVault(exc)
    answer = client.post(
        "/api/v1/personal-data/reveal",
        json={"scope": "US01", "tokens": ["pii_" + "0" * 32], "case": "DSR-2026-0042"},
        headers=h("pii-viewer"),
    )
    assert (answer.status_code, answer.json()["title"]) == (status, title)
    assert answer.headers.get("retry-after") == ("2" if status == 503 else None)
