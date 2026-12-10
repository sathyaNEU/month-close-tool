"""Every kind of configuration the API serves is offered on Administration's configuration pages
(``frontend/src/pages/admin/kinds.ts``). Reconciliation profiles weren't, so nobody could edit them on screen; building
16a's export found it."""

from __future__ import annotations

import re
from pathlib import Path

from close_app.configs import RESOURCES

KINDS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "pages" / "admin" / "kinds.ts"


def test_the_ui_offers_every_kind_the_api_serves() -> None:
    source = KINDS.read_text(encoding="utf-8")
    offered = re.findall(r'resource: "([a-z-]+)"', source)
    assert sorted(offered) == sorted(RESOURCES)
    assert len(offered) == len(set(offered))
    # Stage 16a: each by the server's name for it too, as a configuration bundle names it
    named = dict(re.findall(r'resource: "([a-z-]+)", configKind: "([a-z_]+)"', source))
    assert named == {resource: kind.value for resource, kind in RESOURCES.items()}
