"""The first platform admin on a new install (Stage 10a, ADR-0021): while no platform_admin has ever existed, the caller
whose proxy email is ``CLOSE_BOOTSTRAP_ADMIN_EMAIL`` becomes one, once in the install's life (Stage 11b), with an audit
event."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from close_app import audit
from close_app.context import build_context
from close_app.identity import bootstrap_admin
from close_app.main import create_app
from close_app.settings import Settings
from close_platform.compute.fake import FakeComputeBackend

pytestmark = pytest.mark.pg
OWNER = {"X-Forwarded-User": "8812345678", "X-Forwarded-Email": "Owner@Example.com"}


def _client(engine: Engine, settings: Settings, email: str | None) -> TestClient:
    configured = settings.model_copy(update={"bootstrap_admin_email": email})
    return TestClient(create_app(context=build_context(configured, engine=engine, compute=FakeComputeBackend())))


def _admins(engine: Engine) -> list[Any]:
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT user_id, granted_by FROM role_assignments WHERE role = 'platform_admin' AND revoked_at IS NULL"
            )
        ).all()


def test_the_named_email_becomes_the_first_admin_once_and_it_is_audited(engine: Engine, settings: Settings) -> None:
    with _client(engine, settings, "owner@example.com") as client:  # emails compare without case
        first = client.get("/api/v1/whoami", headers=OWNER).json()
        again = client.get("/api/v1/whoami", headers=OWNER).json()
    assert first["roles"] == again["roles"] == [["platform_admin", "GLOBAL"]]
    assert [tuple(r) for r in _admins(engine)] == [("8812345678", "bootstrap")]
    with engine.connect() as conn:
        events = conn.execute(text("SELECT actor, target FROM audit_events WHERE action = 'access.bootstrap'")).all()
        assert audit.verify(conn).ok
    assert [tuple(e) for e in events] == [("8812345678", "access:8812345678:platform_admin:GLOBAL")]


def test_nobody_else_and_never_while_an_admin_exists(engine: Engine, settings: Settings) -> None:
    stranger = {"X-Forwarded-User": "8800000001", "X-Forwarded-Email": "someone@example.com"}
    with _client(engine, settings, "owner@example.com") as client:
        assert client.get("/api/v1/whoami", headers=stranger).json()["roles"] == []
    with _client(engine, settings, None) as client:  # not configured: nothing happens for anyone
        assert client.get("/api/v1/whoami", headers=OWNER).json()["roles"] == []
    assert bootstrap_admin(engine, "8800000002", "first@example.com", "first@example.com", None)
    assert not bootstrap_admin(engine, "8812345678", "owner@example.com", "owner@example.com", None)  # one exists
    assert [r.user_id for r in _admins(engine)] == ["8800000002"]


def test_two_racing_first_requests_grant_once(engine: Engine) -> None:
    def grant(_: int) -> bool:
        return bootstrap_admin(engine, "8812345678", "owner@example.com", "owner@example.com", None)

    with ThreadPoolExecutor(max_workers=8) as pool:
        granted = list(pool.map(grant, range(8)))
    assert granted.count(True) == 1
    assert len(_admins(engine)) == 1


def test_once_an_admin_has_existed_revoking_every_admin_never_hands_the_role_back(engine: Engine) -> None:
    """Stage 11b: the bootstrap email stays in an install's configuration, so it must not re-arm when every admin is
    revoked; a new admin then comes from a database operator, deliberately."""
    assert bootstrap_admin(engine, "8812345678", "owner@example.com", "owner@example.com", None)
    with engine.begin() as tx:
        revoke = "UPDATE role_assignments SET revoked_at = now(), revoked_by = 'test' WHERE role = 'platform_admin'"
        tx.execute(text(revoke))
    assert _admins(engine) == []
    assert not bootstrap_admin(engine, "8812345678", "owner@example.com", "owner@example.com", None)
    assert not bootstrap_admin(engine, "8800000003", "owner@example.com", "owner@example.com", None)
    assert _admins(engine) == []
