"""App tests: the real FastAPI app against the test Postgres, with a scripted Jobs backend.

The background scheduler is off; tests drive the outbox relay and the poller explicitly, so every
step of a run's life is deterministic.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from apptestkit import GRANTS, assign
from fastapi.testclient import TestClient
from journalkit import calendar_days, rate_rows
from pgtestkit import admin_engine, clean_tables, engine, migrated  # noqa: F401 (pytest fixtures)
from sqlalchemy import Engine

from close_app.context import AppContext, build_context
from close_app.identity import forget_written
from close_app.main import create_app
from close_app.settings import Settings
from close_contracts.personal import TEST_KEY, Tokenizer
from close_contracts.query_cursor import CursorCodec
from close_contracts.table_schemas import ENGINE_WRITTEN
from close_platform.compute.fake import FakeComputeBackend
from close_platform.coordinator import DURABLE_TOPICS
from close_platform.outbox import Relay
from close_platform.query import QueryEngine
from close_platform.query.calendars import ReferenceCalendars
from close_platform.query.rates import ReferenceRates
from close_platform.query.reference import ReferenceBackend
from close_platform.query.vault import ReferenceVault
from close_platform.query.writers import ReferenceHistory


@pytest.fixture
def settings() -> Settings:
    return Settings(
        job_id_smoke=1001,
        job_id_post_journals=1004,
        job_id_journal_ref=1005,
        job_id_supporting_ref=1006,
        job_id_match_ref=1008,
        job_id_upload_ref=1009,
        job_id_pii_erase=1007,
        scheduler_enabled=False,
        instance_id="test-app",
        lake_root="s3a://test/lake",
    )


@pytest.fixture
def fake() -> FakeComputeBackend:
    return FakeComputeBackend()


@pytest.fixture
def lake() -> ReferenceBackend:
    """The read path's data, in memory: the app runs the real QueryEngine over the reference evaluator."""
    return ReferenceBackend()


@pytest.fixture
def rates() -> ReferenceRates:
    """Exchange rates for the narrow lookup (Stage 7c): daily spot rates for every day of September and October."""
    return ReferenceRates(rate_rows())


@pytest.fixture
def calendars() -> ReferenceCalendars:
    """Business calendars for the narrow lookup (Stage 8b): US01 on US_FED, with its 2026 holidays; EU01 and UK01
    on calendars the lake doesn't have."""
    return ReferenceCalendars({"US01": "US_FED", "EU01": "TARGET2"}, {"US_FED": calendar_days()})


@pytest.fixture
def history() -> ReferenceHistory:
    """The engine's tables' history for the writer check (Stage 11a): each made by the migrations' engine run in
    June, so a period's window holds no commit until a test adds one."""
    found = ReferenceHistory()
    made = json.dumps({"run_id": "d" * 32, "attempt": 1, "fencing_token": 1, "engine_version": "0.11.0"})
    found.create(ENGINE_WRITTEN, datetime(2026, 6, 1, tzinfo=UTC), made)
    return found


@pytest.fixture
def vault() -> ReferenceVault:
    """The vault for the narrow lookup (Stage 11d): a seller and a buyer seen in US01, the seller in EU01 too, and a
    bank line's text, of no entity. Tokens made with the public test key, as the sample data's are in memory."""
    t = Tokenizer(TEST_KEY)
    t.rows("landing.orders", [{"entity_id": "US01", "buyer_id": "BUS01000001", "seller_id": "SUS01000001"}])
    t.rows("landing.sellers", [{"entity_id": "EU01", "seller_id": "SUS01000001"}])
    t.rows("landing.bank_statement_lines", [{"customer_reference": None, "text": "REFUND J SMITH 0012"}])
    return ReferenceVault(t.vault())


@pytest.fixture(autouse=True)
def _people_forgotten(request: pytest.FixtureRequest) -> None:
    """The people directory's per-process memory of what it wrote, dropped with the tables it describes."""
    if request.node.get_closest_marker("pg") is not None:
        forget_written(request.getfixturevalue("engine"))


@pytest.fixture
def ctx(
    engine: Engine,  # noqa: F811 (the pgtestkit fixture)
    settings: Settings,
    fake: FakeComputeBackend,
    lake: ReferenceBackend,
    rates: ReferenceRates,
    calendars: ReferenceCalendars,
    history: ReferenceHistory,
    vault: ReferenceVault,
) -> AppContext:
    for user_id, entity in GRANTS:
        assign(engine, user_id, "match_preparer", entity)
    query = QueryEngine(lake, CursorCodec(b"t" * 32))
    return build_context(
        settings,
        engine=engine,
        compute=fake,
        query=query,
        rates=rates,
        calendars=calendars,
        history=history,
        vault=vault,
    )


@pytest.fixture
def client(ctx: AppContext) -> Iterator[TestClient]:
    with TestClient(create_app(context=ctx)) as c:
        yield c


@pytest.fixture
def relay(ctx: AppContext) -> Relay:
    return Relay(ctx.engine, ctx.coordinator.handlers(), instance_id="test-relay", never_dead_letter=DURABLE_TOPICS)
