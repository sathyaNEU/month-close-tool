"""Per-request context: the request id, one JSON access line, and a problem response for any error
nothing else handled.

Unexpected errors are caught here rather than by an ``Exception`` handler. Starlette runs that
handler in its outermost middleware, after this one has already reset the request id, so the 500
body and its log line would lose the id that ties them together.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from close_app.errors import problem_response
from close_app.guards import Guards, WriteRate
from close_app.identity import USER_HEADER, VALUE_RE
from close_app.logs import request_id_var

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_access = logging.getLogger("close_app.access")


def _user(request: Request) -> str | None:
    """Who asked, as the proxy says (Stage 11b): the access log's answer to who did what, never an unchecked value."""
    values = request.headers.getlist(USER_HEADER)
    return values[0].strip() if len(values) == 1 and VALUE_RE.fullmatch(values[0].strip()) else None


_errors = logging.getLogger("close_app.errors")


def install(app: FastAPI, *, rate: WriteRate | None = None) -> None:
    # Added first, so it runs inside the request context below: its refusals carry the request id and are logged.
    app.add_middleware(Guards, rate=rate)

    @app.middleware("http")
    async def _request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        raw = request.headers.get("x-request-id", "")
        token = request_id_var.set(raw if _REQUEST_ID_RE.fullmatch(raw) else None)
        started = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception as exc:  # the 500 carries no detail; the log line has it, with the same id
                _errors.error("unhandled error", exc_info=exc)
                response = problem_response(request, 500, "Internal error")
            _access.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "user": _user(request),
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            return response
        finally:
            request_id_var.reset(token)
