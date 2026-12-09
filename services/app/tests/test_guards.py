"""What every request passes and every response carries (Stage 11b, ADR-0025): a body's size and length, writes from
another site refused, each user's writes at a bounded rate, the security headers on whatever answers, no interactive
API documentation, and who asked in the access log."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from close_app.guards import MAX_BODY, RESPONSE_HEADERS, Guards, WriteRate

pytestmark = pytest.mark.pg  # the app's own answers come from the test Postgres
Messages = list[dict[str, Any]]


async def _ok(scope: dict[str, Any], receive: Any, send: Any) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": b"ok"})


def call(guards: Guards, method: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    """One request through ``guards`` around an app that answers 200: the status, headers and body sent back."""
    scope = {
        "type": "http",
        "method": method,
        "path": "/api/v1/x",
        "raw_path": b"/api/v1/x",
        "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    }
    sent: Messages = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    asyncio.run(guards(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}, body


def test_a_body_larger_than_any_route_takes_or_of_no_stated_length_is_refused_before_it_is_read() -> None:
    guards = Guards(_ok)
    assert call(guards, "POST", {"content-length": str(MAX_BODY)})[0] == 200
    status, headers, body = call(guards, "POST", {"content-length": str(MAX_BODY + 1)})
    assert (status, headers["content-type"]) == (413, "application/problem+json")
    assert b"at most 16 MiB" in body
    assert call(guards, "PUT", {"content-length": "12abc"})[0] == 413
    assert call(guards, "POST", {"transfer-encoding": "chunked"})[0] == 411
    assert call(guards, "GET", {"content-length": str(MAX_BODY + 1)})[0] == 200  # a read sends no body to refuse


def test_a_write_from_another_site_is_refused_and_the_apps_own_and_machine_clients_pass() -> None:
    guards = Guards(_ok)
    for site in ("cross-site", "same-site", "Cross-Site"):  # same-site: another app on the platform's domain
        status, _, body = call(guards, "POST", {"content-length": "2", "sec-fetch-site": site})
        assert status == 403, site
        assert b"Cross-site request refused" in body
    assert call(guards, "POST", {"content-length": "2", "sec-fetch-site": "same-origin"})[0] == 200  # the UI's own
    assert call(guards, "POST", {"content-length": "2"})[0] == 200  # an ERP or a script: no browser, no header
    assert call(guards, "GET", {"sec-fetch-site": "cross-site"})[0] == 200  # a link to a page is fine


def test_each_users_writes_are_a_token_bucket_and_a_write_over_it_says_when_to_retry() -> None:
    now = [0.0]
    rate = WriteRate(2, 0.5, clock=lambda: now[0])
    guards = Guards(_ok, rate=rate)
    alice = {"content-length": "2", "x-forwarded-user": "alice"}
    assert [call(guards, "POST", alice)[0] for _ in range(2)] == [200, 200]
    status, headers, _ = call(guards, "POST", alice)
    assert (status, headers["retry-after"]) == (429, "2")  # half a token a second: two seconds to the next
    assert call(guards, "POST", {"content-length": "2", "x-forwarded-user": "bob"})[0] == 200  # each user their own
    assert call(guards, "GET", {"x-forwarded-user": "alice"})[0] == 200  # reads have their own limits
    now[0] = 2.0
    assert call(guards, "POST", alice)[0] == 200
    now[0] = 2000.0  # long idle: the buckets are swept, and a user starts full again
    assert [call(guards, "POST", alice)[0] for _ in range(2)] == [200, 200]


def test_every_answer_carries_the_security_headers_unless_it_sets_its_own(client: TestClient) -> None:
    for r in (client.get("/healthz"), client.get("/api/v1/whoami"), client.get("/api/v1/no-such-thing")):
        for name, value in RESPONSE_HEADERS:
            assert r.headers[name] == value, (r.url.path, name)
    _, headers, _ = call(Guards(_ok), "POST", {"content-length": "2", "sec-fetch-site": "cross-site"})
    assert headers["x-content-type-options"] == "nosniff"  # a refusal too

    async def cached(scope: dict[str, Any], receive: Any, send: Any) -> None:
        own = [(b"cache-control", b"public, max-age=31536000, immutable")]
        await send({"type": "http.response.start", "status": 200, "headers": own})
        await send({"type": "http.response.body", "body": b""})

    _, headers, _ = call(Guards(cached), "GET", {})
    assert headers["cache-control"] == "public, max-age=31536000, immutable"  # a hashed asset keeps its own


def test_there_is_no_interactive_api_documentation_or_schema_to_fetch(client: TestClient) -> None:
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert client.get(path).status_code == 404, path


def test_the_access_log_names_who_asked_and_never_an_unchecked_value(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="close_app.access"):
        client.get("/api/v1/whoami", headers={"X-Forwarded-User": "7001", "X-Forwarded-Email": "a@x"})
        client.get("/api/v1/whoami", headers={"X-Forwarded-User": "a,b", "X-Forwarded-Email": "a@x"})
        client.get("/healthz")
    users = [getattr(r, "user", "missing") for r in caplog.records if r.name == "close_app.access"]
    assert users == ["7001", None, None]
