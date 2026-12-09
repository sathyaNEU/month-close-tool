"""FastAPI application for the close platform (a Databricks App; locally behind devproxy).

``python -m close_app`` serves ``app_factory`` on ``$DATABRICKS_APP_PORT``. Tests build their own
instance with ``create_app(context=...)``, so importing this module has no side effects.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI

from close_app import errors, logs, middleware, ui
from close_app.context import AppContext, build_context
from close_app.guards import WriteRate
from close_app.routers import (
    close,
    configs,
    delegations,
    governance,
    groups,
    health,
    journals,
    ledger,
    people,
    periods,
    personal_data,
    posting,
    rates,
    reconciliations,
    smoke,
)
from close_app.settings import Settings


def create_app(settings: Settings | None = None, *, context: AppContext | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx = context or build_context(settings or Settings())
        app.state.ctx = ctx
        # Stage 12a: the handlers' thread pool, which every sync route runs in, sized per instance.
        anyio.to_thread.current_default_thread_limiter().total_tokens = ctx.settings.worker_threads
        ctx.start_background()
        try:
            yield
        finally:
            ctx.stop_background()

    configured = context.settings if context is not None else (settings or Settings())
    # Stage 11b (ADR-0025): no interactive API documentation and no schema to fetch: the API is described by the
    # committed OpenAPI document (frontend/src/api/openapi.json), which the UI's types are generated from.
    app = FastAPI(
        title="close platform", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    rate = (
        WriteRate(configured.write_burst, configured.writes_per_second)
        if configured.write_burst > 0 and configured.writes_per_second > 0
        else None
    )
    middleware.install(app, rate=rate)
    errors.install(app)
    app.include_router(health.router)
    app.include_router(smoke.router)
    app.include_router(configs.router)
    app.include_router(governance.router)
    app.include_router(groups.router)  # Stage 13a
    app.include_router(journals.router)
    app.include_router(periods.router)
    app.include_router(delegations.router)
    app.include_router(posting.router)
    app.include_router(rates.router)
    app.include_router(ledger.router)
    app.include_router(close.router)
    app.include_router(reconciliations.router)
    app.include_router(people.router)
    app.include_router(personal_data.router)
    ui.install(app, configured.ui_dir)
    return app


def app_factory() -> FastAPI:
    """uvicorn factory for the deployed app: JSON logs, settings from the environment."""
    logs.configure()
    return create_app()
