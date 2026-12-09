"""The UI as built for production (Stage 11b): the dev sign-in exists only in the development server, so no file of the
built UI can reach the local proxy's ``/__dev/login``. Gates build the UI before they run these tests."""

from __future__ import annotations

from pathlib import Path

import pytest

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@pytest.mark.skipif(not (DIST / "index.html").exists(), reason="the UI isn't built (make ui)")
def test_the_production_build_has_no_dev_sign_in() -> None:
    files = [p for p in DIST.rglob("*") if p.is_file() and p.suffix in {".js", ".html", ".css", ".map"}]
    assert any(p.suffix == ".js" for p in files)
    assert [p.name for p in files if b"__dev/login" in p.read_bytes()] == []
