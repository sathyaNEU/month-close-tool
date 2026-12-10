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

from fastapi import FastAPI, Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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


class RequestContext:
    """The request id, one JSON access line, and a 500 problem for any error nothing else handled, as plain ASGI
    (Stage 13c's gate: Starlette's ``BaseHTTPMiddleware`` gave each request a task and memory streams of its own)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        raw = request.headers.get("x-request-id", "")
        token = request_id_var.set(raw if _REQUEST_ID_RE.fullmatch(raw) else None)
        started = time.perf_counter()
        status: int | None = None

        async def sending(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            try:
                await self.app(scope, receive, sending)
            except Exception as exc:  # the 500 carries no detail; the log line has it, with the same id
                _errors.error("unhandled error", exc_info=exc)
                if status is not None:  # the answer has begun: the server ends the connection instead
                    raise
                await problem_response(request, 500, "Internal error")(scope, receive, sending)
            _access.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "user": _user(request),
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
        finally:
            request_id_var.reset(token)


def install(app: FastAPI, *, rate: WriteRate | None = None) -> None:
    # Added first, so it runs inside the request context: its refusals carry the request id and are logged.
    app.add_middleware(Guards, rate=rate)
    app.add_middleware(RequestContext)
