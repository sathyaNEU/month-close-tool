"""Guards every request passes before the app reads it, and the headers every response carries (Stage 11b, ADR-0025).

A plain ASGI middleware, so a request is refused before its body is read and a response's headers are complete
whatever produced it (a route, a problem, the UI's files):

- **Body size.** A body larger than ``MAX_BODY`` (16 MiB: the largest any route takes is a 10 MiB attachment as
  base64 in JSON) is a 413, and a write that doesn't say how long its body is (chunked) a 411. Every route's own
  limits still apply after.
- **Cross-site writes.** A browser says where a request came from (``Sec-Fetch-Site``). A write from another site,
  or from another app on the same site (``same-site``: Databricks Apps share a domain), is a 403. The UI's own
  requests are ``same-origin``; a machine client sends no such header.
- **Rate.** Each user's writes (POST, PUT, PATCH, DELETE) are a token bucket: ``capacity`` at once, refilled at
  ``per_second``; a write over it is a 429 with Retry-After. The buckets are per app instance.
- **Response headers.** ``nosniff``, no referrer, no framing, a content security policy that allows nothing (for
  anything that isn't the UI's own page, which sets its own), not cached unless the response says otherwise, and
  readable only by this origin.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any, Final

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request

from close_app.errors import problem_response

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

MAX_BODY: Final = 16 * 1024 * 1024
WRITES: Final = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SAME_ORIGIN: Final = frozenset({"same-origin", "none"})  # none: the person typed or bookmarked it
RESPONSE_HEADERS: Final = (
    ("x-content-type-options", "nosniff"),
    ("referrer-policy", "no-referrer"),
    ("x-frame-options", "DENY"),
    ("content-security-policy", "default-src 'none'; frame-ancestors 'none'"),
    ("cache-control", "no-store"),
    ("cross-origin-resource-policy", "same-origin"),
)
IDLE_S: Final = 600.0  # a user's bucket is forgotten after this long without a write


class WriteRate:
    """Each user's writes as a token bucket, in this instance."""

    def __init__(self, capacity: float, per_second: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.capacity, self.per_second, self._clock = capacity, per_second, clock
        self._buckets: dict[str, tuple[float, float]] = {}  # user -> (tokens, when)
        self._lock = threading.Lock()
        self._swept = clock()

    def take(self, user: str) -> float:
        """0 if the user may write now (and a token is taken), else the seconds until they may."""
        now = self._clock()
        with self._lock:
            if now - self._swept > IDLE_S:
                self._buckets = {u: b for u, b in self._buckets.items() if now - b[1] <= IDLE_S}
                self._swept = now
            tokens, when = self._buckets.get(user, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - when) * self.per_second)
            if tokens >= 1:
                self._buckets[user] = (tokens - 1, now)
                return 0.0
            self._buckets[user] = (tokens, now)
            return (1 - tokens) / self.per_second


class Guards:
    def __init__(self, app: ASGIApp, *, max_body: int = MAX_BODY, rate: WriteRate | None = None) -> None:
        self.app, self.max_body, self.rate = app, max_body, rate

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in RESPONSE_HEADERS:
                    if name not in headers:
                        headers[name] = value
            await send(message)

        refused = self._refusal(scope)
        if refused is not None:
            await refused(scope, receive, with_headers)
            return
        await self.app(scope, receive, with_headers)

    def _refusal(self, scope: Scope) -> Any:
        if scope["method"] not in WRITES:
            return None
        headers = Headers(scope=scope)
        request = Request(scope)
        length = headers.get("content-length")
        if length is None and "chunked" in headers.get("transfer-encoding", "").lower():
            return problem_response(request, 411, "Length required", "send the body with its Content-Length")
        if length is not None and (not length.isdigit() or int(length) > self.max_body):
            return problem_response(
                request, 413, "Request too large", f"a request body is at most {self.max_body // (1024 * 1024)} MiB"
            )
        site = headers.get("sec-fetch-site")
        if site is not None and site.strip().lower() not in SAME_ORIGIN:
            return problem_response(request, 403, "Cross-site request refused", "write only from this app's pages")
        user = headers.get("x-forwarded-user", "").strip()
        if self.rate is not None and user:
            wait = self.rate.take(user)
            if wait > 0:
                response = problem_response(request, 429, "Too many requests", "slow down and retry")
                response.headers["Retry-After"] = str(max(1, math.ceil(wait)))
                return response
        return None
