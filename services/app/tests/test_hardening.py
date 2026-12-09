"""Smaller fixes the threat model found (Stage 11b, ADR-0025): stored idempotent responses are purged once their 24
hours are up, and a database error never lists the statement's values (an email, a description, a file)."""

from __future__ import annotations

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from close_app import idempotency

pytestmark = pytest.mark.pg

_KEY = text(
    "INSERT INTO idempotency_keys (principal, method, route, key, request_sha256, response_status, response_body, "
    "expires_at) VALUES (:p, 'POST', '/api/v1/x', :k, '\\x00', 201, '{}', now() + make_interval(hours => :h))"
)


def test_expired_stored_responses_are_purged_in_batches_and_live_ones_stay(engine: Engine) -> None:
    with engine.begin() as tx:
        for i in range(5):
            tx.execute(_KEY, {"p": "u1", "k": f"expired-{i:04d}", "h": -1})
        tx.execute(_KEY, {"p": "u1", "k": "still-live-0001", "h": 23})
    assert idempotency.purge_expired(engine, batch=3) == 3
    assert idempotency.purge_expired(engine, batch=3) == 2
    assert idempotency.purge_expired(engine) == 0
    with engine.connect() as conn:
        assert conn.execute(text("SELECT key FROM idempotency_keys")).scalars().all() == ["still-live-0001"]


def test_a_database_error_never_lists_the_statements_values(engine: Engine) -> None:
    """SQLAlchemy would list every bound value in the error, and so in the unhandled-error log: an attachment's bytes,
    a description, an email. Postgres may still quote the one value it refused (an invalid input, a duplicate key);
    the threat model accepts that."""
    secret = "someone@example.com typed this"
    with pytest.raises(DBAPIError) as raised, engine.connect() as conn:
        conn.execute(text("SELECT CAST(:v AS text), 1 / 0"), {"v": secret})
    assert "division by zero" in str(raised.value)
    assert secret not in str(raised.value)
    assert "parameters hidden" in str(raised.value)
