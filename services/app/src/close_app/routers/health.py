"""Liveness and readiness. Readiness fails unless the schema is at the expected head and every
dependency check passes, so a rolling deploy never routes traffic to an instance that cannot work."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from close_app.authz import access
from close_app.context import AppContext

router = APIRouter()
_log = logging.getLogger("close_app.readiness")


@router.get("/healthz", openapi_extra=access("public"))
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", openapi_extra=access("public"))
def readyz(request: Request) -> JSONResponse:
    ctx: AppContext = request.app.state.ctx
    results = {}
    ready = True
    for name, check in ctx.readiness:
        try:
            ok, detail = check()
        except Exception as exc:  # a failing dependency makes the instance not ready, never crashes it
            # The public answer names the failure's kind only; its text (a host, a user, a path) goes to the log.
            _log.warning("readiness check %s failed", name, exc_info=exc)
            ok, detail = False, f"{type(exc).__name__} (the app's log has the detail)"
        results[name] = {"ok": ok, "detail": detail}
        ready = ready and ok
    return JSONResponse({"ready": ready, "checks": results}, status_code=200 if ready else 503)
