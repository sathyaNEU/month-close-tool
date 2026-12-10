"""FastAPI application for the close platform (a Databricks App; locally behind devproxy).

``python -m close_app`` serves ``app_factory`` on ``$DATABRICKS_APP_PORT``. Tests build their own
instance with ``create_app(context=...)``, so importing this module has no side effects.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Final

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
    journal_extracts,
    journal_rules,
    journals,
    ledger,
    matching,
    people,
    periods,
    personal_data,
    posting,
    rates,
    reconciliations,
    smoke,
)
from close_app.settings import Settings

# The routers in the order a request is matched against them. FastAPI tries an included router's routes one by one
# until one matches, so the routes most requests take come first (Stage 13c's gate: matching a request against every
# route before its own cost an instance a tenth of its CPU under a close's load). No route of one router matches a
# request another router's route does (tests/test_routes.py), so the order chooses no handler, only the time taken.
ROUTERS: Final = (
    journals.router,  # the journals, their counts, the approvals inbox
    smoke.router,  # who am I
    delegations.router,  # notifications
    periods.router,
    health.router,  # the platform's health checks
    close.router,
    reconciliations.router,
    governance.router,
    groups.router,  # Stage 13a
    people.router,
    posting.router,
    ledger.router,
    matching.router,  # Stage 15a
    journal_rules.router,  # Stage 16b: journal rules' runs
    journal_extracts.router,  # Stage 16c-2: file extracts for an ERP without a connector
    rates.router,
    personal_data.router,
    configs.router,
)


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
    for router in ROUTERS:
        app.include_router(router)
    ui.install(app, configured.ui_dir)
    return app


def app_factory() -> FastAPI:
    """uvicorn factory for the deployed app: JSON logs, settings from the environment."""
    logs.configure()
    return create_app()
