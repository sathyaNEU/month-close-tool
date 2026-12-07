"""Database contention is a retryable answer, never a 500: a lock timeout, deadlock or serialization failure is a
503 with Retry-After (the transaction rolled back, and every POST can be sent again with its Idempotency-Key), and a
duplicate of a request that is still running is a 409 (draft-ietf-httpapi-idempotency-key-header)."""

from __future__ import annotations

import hashlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from close_app import errors, idempotency
from close_app.errors import Problem


class _PgError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(f"sqlstate {sqlstate}")
        self.sqlstate = sqlstate


def test_lock_timeouts_deadlocks_and_serialization_failures_are_a_503_to_retry() -> None:
    app = FastAPI()
    errors.install(app)

    @app.get("/fail/{sqlstate}")
    def fail(sqlstate: str) -> None:
        raise OperationalError("UPDATE t SET x = 1", {}, _PgError(sqlstate))

    client = TestClient(app, raise_server_exceptions=False)
    for sqlstate in ("55P03", "40P01", "40001"):
        r = client.get(f"/fail/{sqlstate}")
        assert (r.status_code, r.headers["retry-after"], r.json()["type"]) == (503, "2", "urn:close:problem:busy")
    assert client.get("/fail/XX000").status_code == 500  # anything else is still an internal error


@pytest.mark.pg
def test_a_duplicate_of_a_request_still_in_flight_is_a_409(engine: Engine) -> None:
    scope = idempotency.IdempotencyScope("u1", "POST", "/api/v1/x", "key-in-flight", hashlib.sha256(b"{}").digest())
    with engine.begin() as first:
        assert idempotency.begin(first, scope) is None  # holds the key until it commits
        with engine.connect() as second:
            second.execute(text("SET lock_timeout = '200ms'"))
            with pytest.raises(Problem) as caught:
                idempotency.begin(second, scope)
    assert (caught.value.status, caught.value.headers) == (409, {"Retry-After": "2"})
