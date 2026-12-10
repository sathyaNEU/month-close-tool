"""The routers' order (Stage 13c's gate): FastAPI matches a request against an included router's routes one by one, so
``close_app.main.ROUTERS`` puts the routes most requests take first. That order may only cost or save time, never
choose a handler: no route of one router may match a request that another router's route is for."""

from __future__ import annotations

import re
import uuid

from fastapi.routing import APIRoute

from close_app.main import ROUTERS

_PARAMETER = re.compile(r"\{([^}:]+)(?::([^}]+))?\}")
_VALUES = {  # starlette's converters, and the app's own (periods, close tasks, reconciliation profiles)
    "uuid": str(uuid.UUID(int=1)), "int": "1", "float": "1.5", "path": "a/b", "period": "2026-11", "task": "x1",
    "profile": "x1",
}  # fmt: skip


def example(path: str) -> str:
    """A request path for a route's template: each parameter a value its converter takes."""
    return _PARAMETER.sub(lambda m: _VALUES.get(m.group(2) or "str", "x1"), path)


def test_the_examples_are_requests_for_their_own_route() -> None:
    routes = [r for router in ROUTERS for r in router.routes if isinstance(r, APIRoute)]
    assert len(routes) > 100
    assert [r.path for r in routes if not r.path_regex.fullmatch(example(r.path))] == []


def test_no_route_of_one_router_matches_a_request_another_routers_route_is_for() -> None:
    routes = [(i, r) for i, router in enumerate(ROUTERS) for r in router.routes if isinstance(r, APIRoute)]
    clashes = [
        (sorted(a.methods & b.methods), a.path, b.path)
        for i, a in routes
        for j, b in routes
        if i != j and a.methods & b.methods and b.path_regex.fullmatch(example(a.path))
    ]
    assert clashes == []


def test_the_busiest_routes_come_first() -> None:
    """The load test's mix: the journals (with their counts and the approvals inbox), who am I, notifications."""
    first = {r.path for router in ROUTERS[:3] for r in router.routes if isinstance(r, APIRoute)}
    assert {"/api/v1/journals", "/api/v1/journal-counts", "/api/v1/whoami", "/api/v1/notifications"} <= first
