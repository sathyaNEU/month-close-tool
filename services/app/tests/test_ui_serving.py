"""The app serves the built UI (Stage 9a): files, the UI's own addresses, cache rules, the content security policy,
and nothing outside the build. No database: the UI's routes need none."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from close_app import ui
from close_app.main import create_app
from close_app.settings import Settings


@pytest.fixture
def built(tmp_path: Path) -> Path:
    (tmp_path / "assets").mkdir()
    page = '<!doctype html><meta name="csp-nonce" content="__CSP_NONCE__"><title>UI</title>'
    (tmp_path / "index.html").write_text(page)
    (tmp_path / "assets" / "app-0a1b2c.js").write_text("console.log(1)")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    (tmp_path / ".env").write_text("SECRET=1")
    return tmp_path


def _client(ui_dir: Path | None) -> TestClient:
    return TestClient(create_app(Settings(ui_dir=str(ui_dir) if ui_dir else None, scheduler_enabled=False)))


def test_the_ui_and_its_addresses_load(built: Path) -> None:
    client = _client(built)
    for path in (
        "/",
        "/journals",
        "/journals/0c9e0b1e-1111-2222-3333-444455556666",
        "/approvals?entity=US01",
        "/documents",
    ):
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.text.startswith("<!doctype html>")
        assert r.headers["cache-control"] == "no-store"  # its nonce is this response's alone
        nonce = r.text.split('content="', 1)[1].split('"', 1)[0]
        assert nonce != ui.NONCE_MARK
        assert len(nonce) >= 20
        assert r.headers["content-security-policy"] == ui.csp(nonce)
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"


def test_files_are_served_with_their_cache_rules(built: Path) -> None:
    client = _client(built)
    asset = client.get("/assets/app-0a1b2c.js")
    assert (asset.status_code, asset.text) == (200, "console.log(1)")
    assert asset.headers["cache-control"] == ui.IMMUTABLE
    icon = client.get("/favicon.svg")
    assert icon.status_code == 200
    assert icon.headers["cache-control"] == "no-cache"


def test_nothing_outside_the_build_or_hidden_is_served(built: Path) -> None:
    client = _client(built)
    for path in ("/assets/missing.js", "/missing.png", "/.env"):
        r = client.get(path)
        assert r.status_code == 404, path
        assert r.headers["content-type"].startswith("application/problem+json")
    assert ui._file(built, "../etc/passwd") is None
    assert ui._file(built, "assets/../../outside") is None
    assert ui._file(built, ".env") is None


def test_the_api_and_the_health_checks_are_never_the_ui(built: Path) -> None:
    client = _client(built)
    for path in ("/api/v1/nothing-here", "/api", "/__dev/login/alice", "/docs/x"):
        r = client.get(path)
        assert r.status_code == 404, path
        assert r.headers["content-type"].startswith("application/problem+json"), path
    assert client.get("/healthz").status_code == 200
    assert client.get("/openapi.json").status_code == 404  # Stage 11b: the committed document describes the API


def test_without_a_built_ui_the_root_says_how_to_build_one(tmp_path: Path) -> None:
    r = _client(tmp_path).get("/")
    assert r.status_code == 503
    assert "make ui" in r.text
    assert r.headers["content-security-policy"] == ui.CSP


def test_each_page_has_a_nonce_of_its_own_and_only_its_styles_are_allowed(built: Path) -> None:
    """Stage 14: Mantine and AG Grid write their theme into <style> elements, which the policy allows only with the
    page's nonce; a script is never allowed by it, and every other inline style stays refused."""
    client = _client(built)
    first, second = client.get("/"), client.get("/journals")
    nonces = [r.text.split('content="', 1)[1].split('"', 1)[0] for r in (first, second)]
    assert nonces[0] != nonces[1]
    policy = first.headers["content-security-policy"]
    assert f"style-src 'self' 'nonce-{nonces[0]}'" in policy
    assert "script-src 'self';" in policy
    assert "unsafe-inline" not in policy
    assert client.get("/index.html").headers["content-security-policy"].startswith("default-src 'none'")
    asset = client.get("/assets/app-0a1b2c.js")
    assert asset.headers["content-security-policy"] == ui.CSP  # files carry the plain policy
