"""RFC 9457 problem details for every error response (unexpected failures: see ``middleware``)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError

from close_app.logs import request_id_var
from close_platform.query import QueryBusyError, QueryTimeoutError, QueryUnavailableError

PROBLEM_JSON = "application/problem+json"


PROBLEM_TYPES = frozenset(
    {
        "forbidden",
        "not-found",
        "sod-violation",
        "precondition-failed",
        "precondition-required",
        "validation-failed",
        "conflict",
        "busy",
    }
)
# Lock wait timeout, deadlock, serialization failure: the transaction rolled back and the same request can simply be
# sent again (every POST carries an Idempotency-Key), so they are a 503 with Retry-After, not a 500.
BUSY_SQLSTATES = frozenset({"55P03", "40P01", "40001"})
RETRY_AFTER_S = "2"


def problem_type(slug: str | None) -> str:
    """A stable problem type URI (RFC 9457), or ``about:blank`` when the status says it all."""
    if slug is None:
        return "about:blank"
    if slug not in PROBLEM_TYPES:
        raise ValueError(f"unknown problem type {slug}")
    return f"urn:close:problem:{slug}"


class Problem(Exception):  # noqa: N818 (the RFC 9457 name)
    def __init__(
        self,
        status: int,
        title: str,
        detail: str | None = None,
        *,
        kind: str | None = None,
        headers: Mapping[str, str] | None = None,
        **extra: Any,
    ) -> None:
        self.status, self.title, self.detail, self.extra = status, title, detail, extra
        self.type = problem_type(kind)
        self.headers = dict(headers or {})
        super().__init__(title)


class Denied(Problem):
    """A refused privileged action (403, or 409 for separation of duties). The refusal itself is audited,
    in its own transaction, because the request's transaction has rolled back."""

    def __init__(
        self,
        actor: str,
        action: str,
        *,
        target: str | None,
        entity_ids: tuple[str, ...] = (),
        sod: str | None = None,
    ) -> None:
        detail = sod or f"{action} is not granted to you here"
        status, kind = (409, "sod-violation") if sod else (403, "forbidden")
        super().__init__(status, "Separation of duties" if sod else "Forbidden", detail, kind=kind)
        self.actor, self.action, self.target, self.entity_ids, self.sod = actor, action, target, entity_ids, sod


def busy(title: str, detail: str = "send the request again shortly") -> Problem:
    """Capacity in use (Stage 12a): a 503 that says when to send the same request again."""
    return Problem(503, title, detail, kind="busy", headers={"Retry-After": RETRY_AFTER_S})


def problem_response(
    request: Request,
    status: int,
    title: str,
    detail: str | None = None,
    *,
    type_uri: str = "about:blank",
    headers: Mapping[str, str] | None = None,
    **extra: Any,
) -> JSONResponse:
    body = {
        "type": type_uri,
        "title": title,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        "request_id": request_id_var.get(),
        **extra,
    }
    return JSONResponse(
        {k: v for k, v in body.items() if v is not None},
        status_code=status,
        media_type=PROBLEM_JSON,
        headers=dict(headers) if headers else None,
    )


def is_nul_error(exc: BaseException) -> bool:
    """Postgres text and jsonb cannot hold the NUL character: psycopg refuses it for text, the server for jsonb."""
    return getattr(exc, "sqlstate", None) == "22P05" or "NUL (0x00)" in str(exc)


def install(app: FastAPI) -> None:
    @app.exception_handler(Problem)
    def _problem(request: Request, exc: Problem) -> JSONResponse:
        if isinstance(exc, Denied):
            _audit_denial(request, exc)
        return problem_response(
            request, exc.status, exc.title, exc.detail, type_uri=exc.type, headers=exc.headers, **exc.extra
        )

    @app.exception_handler(DBAPIError)
    def _database(request: Request, exc: DBAPIError) -> JSONResponse:
        if getattr(exc.orig, "sqlstate", None) in BUSY_SQLSTATES:
            return problem_response(
                request,
                503,
                "The database is busy",
                "nothing was changed: send the request again",
                type_uri=problem_type("busy"),
                headers={"Retry-After": RETRY_AFTER_S},
            )
        if exc.orig is not None and is_nul_error(exc.orig):
            return _nul(request)
        raise exc  # the middleware turns it into a logged 500

    @app.exception_handler(SQLAlchemyTimeoutError)
    def _pool_exhausted(request: Request, exc: SQLAlchemyTimeoutError) -> JSONResponse:  # noqa: ARG001
        # Stage 12a: every connection of this instance is in use past its wait: a 503, never a 500 after 30 s.
        return problem_response(
            request,
            503,
            "The database is busy",
            "every connection is in use: send the request again",
            type_uri=problem_type("busy"),
            headers={"Retry-After": RETRY_AFTER_S},
        )

    @app.exception_handler(QueryBusyError)
    def _read_path_busy(request: Request, exc: QueryBusyError) -> JSONResponse:
        # Stage 12a: a busy or unreachable read path answers the same way wherever it is called from (the query
        # engine, the rates, calendars, history and vault lookups), never a 500.
        unreachable = isinstance(exc, QueryUnavailableError)
        return _problem(request, busy("The read path is unavailable" if unreachable else "The read path is busy"))

    @app.exception_handler(QueryTimeoutError)
    def _read_path_timeout(request: Request, exc: QueryTimeoutError) -> JSONResponse:  # noqa: ARG001
        return problem_response(request, 504, "The query timed out")

    from close_app.audit import UnstorableTextError  # a late import: audit needs the database layer, errors does not

    @app.exception_handler(UnstorableTextError)
    def _unstorable(request: Request, exc: UnstorableTextError) -> JSONResponse:  # noqa: ARG001
        return _nul(request)

    @app.exception_handler(HTTPException)
    def _http(request: Request, exc: HTTPException) -> JSONResponse:
        return problem_response(request, exc.status_code, str(exc.detail))

    @app.exception_handler(RequestValidationError)
    def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", "")} for e in exc.errors()]
        return problem_response(
            request, 422, "Request validation failed", type_uri=problem_type("validation-failed"), errors=errors
        )


def _nul(request: Request) -> JSONResponse:
    return problem_response(
        request,
        422,
        "Text cannot contain the NUL character",
        "remove the character U+0000 and send the request again",
        type_uri=problem_type("validation-failed"),
    )


def _audit_denial(request: Request, exc: Denied) -> None:
    from close_app import audit  # a late import: audit needs the database layer, errors does not

    event = audit.Event(
        actor=exc.actor,
        action=exc.action,
        outcome="denied",
        entity_ids=exc.entity_ids,
        target=exc.target,
        payload={"reason": exc.detail or "", "method": request.method, "path": request.url.path},
    )
    with request.app.state.ctx.engine.begin() as tx:
        audit.append(tx, event, request_id_var.get())
