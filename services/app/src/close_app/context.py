"""Wiring: database engine, compute backend, run coordinator and background scheduler for one app process."""

from __future__ import annotations

import logging
import os
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Final

from databricks.sdk import WorkspaceClient
from databricks.sdk.core import Config
from sqlalchemy import Engine, text

from close_app import housekeeping, idempotency, leavers, pii
from close_app.close import checklists as close_checklists
from close_app.close import supporting as close_supporting
from close_app.erp import ErpAdapter, adapter_for
from close_app.erp import flow as erp_flow
from close_app.groups import DatabricksGroups, GroupSource, Memberships
from close_app.journals import notices
from close_app.journals import posting as journal_posting
from close_app.journals import rules as journal_rules
from close_app.journals import tasks as journal_tasks
from close_app.leavers import DatabricksDirectory, Directory
from close_app.ledger import journaling as ledger_journaling
from close_app.matching import runs as matching_runs
from close_app.matching import uploads as matching_uploads
from close_app.settings import Settings
from close_contracts.config.envelope import SLUG
from close_contracts.personal import TOKEN_RE
from close_contracts.query_cursor import CursorCodec
from close_contracts.resolver import PathTableResolver, resolver_for
from close_contracts.spark_runtime import PINNED_SPARK_CONF
from close_platform.compute.base import ComputeBackend
from close_platform.compute.databricks import DatabricksJobsBackend
from close_platform.coordinator import DURABLE_TOPICS, RunCoordinator
from close_platform.db.credentials import (
    CredentialError,
    LakebaseOAuthProvider,
    PgCredentialProvider,
    StaticCredentialProvider,
    lakebase_minter,
    running_in_databricks_app,
)
from close_platform.db.engine import make_engine
from close_platform.outbox import Relay
from close_platform.query import QueryEngine
from close_platform.query.calendars import CalendarLookup, DataFrameCalendars
from close_platform.query.rates import DataFrameRates, RateLookup
from close_platform.query.tables import DataFrameTables, TableLookup
from close_platform.query.vault import MAX_TOKENS, DataFrameVault, VaultLookup
from close_platform.query.writers import DataFrameHistory, HistoryReader
from close_platform.runs import Attempt, Run
from close_platform.scheduler import PeriodicTask, Scheduler

SCHEMA_HEAD = "0034"  # must equal the Alembic head; asserted by tests/test_migrations.py
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
CREDENTIAL_REFRESH_S: Final = 60  # each instance checks its Lakebase token this often; it renews 10 min before expiry

ReadinessCheck = Callable[[], tuple[bool, str]]
log = logging.getLogger(__name__)


def credential_provider(environ: Mapping[str, str] = os.environ) -> PgCredentialProvider:
    """A static password locally; in a Databricks App, a Lakebase token for the app's service principal, minted for the
    endpoint that ``app.yaml`` names in ``LAKEBASE_ENDPOINT`` (ADR-0021)."""
    if running_in_databricks_app(environ):
        endpoint = environ.get("LAKEBASE_ENDPOINT")
        if not endpoint:
            raise CredentialError("LAKEBASE_ENDPOINT is not set: app.yaml names the Lakebase endpoint")
        return LakebaseOAuthProvider(lakebase_minter(endpoint))
    return StaticCredentialProvider.from_env(environ)


_ENTITY_RE: Final = re.compile(r"^[A-Z0-9]{2,16}$")
_HASH_RE: Final = re.compile(r"^[0-9a-f]{64}$")
_SLUG_RE: Final = re.compile(SLUG)
_PERIOD_RE: Final = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_UUID_RE: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def job_params(settings: Settings) -> Callable[[Run, Attempt], Mapping[str, str]]:
    """The job parameter contract, plus each job's own parameters (smoke: rows; post_journals: entity_id)."""

    def build(run: Run, attempt: Attempt) -> Mapping[str, str]:
        request_id = run.request_id if run.request_id and _REQUEST_ID_RE.fullmatch(run.request_id) else "none"
        common = {
            "run_id": run.run_id.hex,
            "attempt": str(attempt.attempt),
            "lease_resource": run.lease_resource,
            "fencing_token": str(attempt.fencing_token),
            "requested_at": run.created_at.isoformat(),
            "request_id": request_id,
            "root_uri": settings.lake_root,
        }
        if run.job_key == "pii_erase":  # Stage 11d: tokens only, each checked again here
            tokens = str(run.params["tokens"]).split(",")
            if not 1 <= len(tokens) <= MAX_TOKENS or not all(TOKEN_RE.fullmatch(t) for t in tokens):
                raise ValueError("invalid erasure tokens")
            return common | {"tokens": ",".join(tokens)}
        if run.job_key == "match_ref":  # Stage 15a: names and a hash only, each checked again here
            names = {k: str(run.params[k]) for k in ("match_set_id", "entity_id", "snapshot_hash")}
            if not (
                _SLUG_RE.fullmatch(names["match_set_id"])
                and _ENTITY_RE.fullmatch(names["entity_id"])
                and _HASH_RE.fullmatch(names["snapshot_hash"])
            ):
                raise ValueError("invalid matching parameters")
            return common | names
        if run.job_key == "upload_ref":  # Stage 15e-1: an upload's id only, checked again here
            upload_id = str(run.params["upload_id"])
            if not _UUID_RE.fullmatch(upload_id):
                raise ValueError("invalid upload id")
            return common | {"upload_id": upload_id}
        if run.job_key == "supporting_ref":  # Stage 8c-2
            entity_id, through = str(run.params["entity_id"]), str(run.params["through"])
            if not _ENTITY_RE.fullmatch(entity_id) or not _PERIOD_RE.fullmatch(through):
                raise ValueError("invalid supporting-balances parameters")
            return common | {"entity_id": entity_id, "through": through}
        if run.job_key in ("post_journals", "journal_ref"):
            entity_id = str(run.params["entity_id"])
            if not _ENTITY_RE.fullmatch(entity_id):
                raise ValueError(f"invalid entity {entity_id!r}")
            if run.job_key == "post_journals":
                return common | {"entity_id": entity_id}
            hashes = {k: str(run.params.get(k) or "") for k in ("snapshot_hash", "pinned_inputs")}
            if not _HASH_RE.fullmatch(hashes["snapshot_hash"]) or (
                hashes["pinned_inputs"] and not _HASH_RE.fullmatch(hashes["pinned_inputs"])
            ):
                raise ValueError("invalid journaling hashes")
            return common | {"entity_id": entity_id, **hashes}
        return common | {"rows": str(int(run.params["rows"]))}

    return build


smoke_params = job_params  # the Stage 1 name


def jobs_backend(*, retry_timeout_s: int, http_timeout_s: int) -> DatabricksJobsBackend:
    """Jobs API client from the ``DATABRICKS_*`` environment (the app's service principal in production,
    ``jobs-client.env`` locally). Built lazily, so the app starts even when the workspace is unreachable."""

    def factory() -> WorkspaceClient:
        return WorkspaceClient(
            config=Config(retry_timeout_seconds=retry_timeout_s, http_timeout_seconds=http_timeout_s)
        )

    return DatabricksJobsBackend(factory)


def jobs_readiness(job_id: int) -> ReadinessCheck:
    probe = jobs_backend(retry_timeout_s=2, http_timeout_s=3)  # own short budget: readiness must answer quickly

    def check() -> tuple[bool, str]:
        return True, probe.describe_job(job_id)

    return check


def configured_jobs(settings: Settings) -> dict[str, int]:
    """The jobs this deployment has, by key. Until Stage 10b a Databricks deployment has none, and a route that would
    start one answers 503 (ADR-0021)."""
    found = {
        "smoke": settings.job_id_smoke,
        "post_journals": settings.job_id_post_journals,
        "journal_ref": settings.job_id_journal_ref,
        "supporting_ref": settings.job_id_supporting_ref,
        "match_ref": settings.job_id_match_ref,
        "upload_ref": settings.job_id_upload_ref,
        "pii_erase": settings.job_id_pii_erase,
    }
    return {key: job_id for key, job_id in found.items() if job_id is not None}


@dataclass
class AppContext:
    settings: Settings
    engine: Engine
    compute: ComputeBackend
    coordinator: RunCoordinator
    query: QueryEngine | None = None  # the read path; None when no Spark Connect endpoint is configured
    rates: RateLookup | None = None  # Stage 7c: the narrow FX rate lookup, over the same Spark Connect pool
    calendars: CalendarLookup | None = None  # Stage 8b: the narrow business-calendar lookup, over the same pool
    history: HistoryReader | None = None  # Stage 11a: the engine's tables' commit history, for the writer check
    vault: VaultLookup | None = None  # Stage 11d: the narrow vault lookup, for pii.read only
    tables: TableLookup | None = None  # Stage 15e-2: a registered table's columns, read when it is registered
    memberships: Memberships | None = None  # Stage 13a: people's groups, read with their own tokens
    directory: Directory | None = None  # Stage 13c: the workspace's users, read with the app's own identity
    erp: ErpAdapter | None = None  # Stage 16c: the install's ERP adapter; None when an outside feed writes back
    readiness: list[tuple[str, ReadinessCheck]] = field(default_factory=list)
    credentials: PgCredentialProvider | None = None  # renewed on every instance, whatever the scheduler does
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None
    _refresher: threading.Thread | None = None

    def _erp_tasks(self) -> list[PeriodicTask]:
        """Stage 16c: with an adapter, journals the GL took are sent to the ERP."""
        erp = self.erp
        if erp is None:
            return []
        every = timedelta(seconds=self.settings.poll_interval_s)
        entities = self.settings.erp_entity_ids
        return [PeriodicTask("erp-send", every, lambda: erp_flow.send_posted(erp, self.engine, entities))]

    def start_background(self) -> None:
        if isinstance(self.credentials, LakebaseOAuthProvider):
            self._refresher = threading.Thread(target=self._refresh_credentials, daemon=True, name="pg-credentials")
            self._refresher.start()
        if not self.settings.scheduler_enabled:
            return
        relay = Relay(
            self.engine,
            {**self.coordinator.handlers(), notices.TOPIC: notices.deliver},  # Stage 16d-2: the approvers' email
            instance_id=self.settings.instance_id,
            never_dead_letter=DURABLE_TOPICS,
        )
        journal_every = timedelta(seconds=self.settings.journal_tasks_interval_s)
        scheduler = Scheduler(
            self.engine,
            [
                PeriodicTask("outbox-relay", timedelta(seconds=self.settings.relay_interval_s), relay.run_once),
                PeriodicTask("run-poller", timedelta(seconds=self.settings.poll_interval_s), self.coordinator.poll),
                PeriodicTask(
                    "journal-recurring",
                    journal_every,
                    lambda: journal_tasks.run_recurring(self.engine, rates=self.rates),
                ),
                PeriodicTask("journal-reminders", journal_every, lambda: journal_tasks.run_reminders(self.engine)),
                PeriodicTask("idempotency-purge", timedelta(hours=1), lambda: idempotency.purge_expired(self.engine)),
                PeriodicTask("outbox-purge", timedelta(hours=1), lambda: housekeeping.purge_outbox(self.engine)),
                PeriodicTask(
                    "notifications-purge", timedelta(days=1), lambda: housekeeping.purge_notifications(self.engine)
                ),
                PeriodicTask("close-reminders", journal_every, lambda: close_checklists.run_reminders(self.engine)),
                PeriodicTask(
                    "posting-reconcile",
                    timedelta(seconds=self.settings.poll_interval_s),
                    lambda: journal_posting.reconcile(self.engine),
                ),
                PeriodicTask(
                    "journaling-reconcile",
                    timedelta(seconds=self.settings.poll_interval_s),
                    lambda: ledger_journaling.reconcile(self.engine),
                ),
                PeriodicTask(
                    "supporting-reconcile",
                    timedelta(seconds=self.settings.poll_interval_s),
                    lambda: close_supporting.reconcile(self.engine),
                ),
                PeriodicTask(
                    "matching-reconcile",
                    timedelta(seconds=self.settings.poll_interval_s),
                    lambda: matching_runs.reconcile(self.engine, self.coordinator),
                ),
                *self._erp_tasks(),
                PeriodicTask(  # Stage 16b: journal rules' queued runs (a person's, or a settled matching run's)
                    "journal-rules",
                    timedelta(seconds=self.settings.poll_interval_s),
                    lambda: journal_rules.run_queued(self),
                ),
                PeriodicTask(  # Stage 15e-1: uploads' ingests, and the runs of the match sets that read their rows
                    "upload-reconcile",
                    timedelta(seconds=self.settings.poll_interval_s),
                    lambda: matching_uploads.reconcile(self.engine, self.coordinator),
                ),
                PeriodicTask(
                    "erasure-reconcile",
                    timedelta(seconds=self.settings.poll_interval_s),
                    lambda: pii.reconcile(self.engine),
                ),
                PeriodicTask(  # Stage 13c: who the workspace says is gone, among people with grants of their own
                    "leavers-scan",
                    timedelta(seconds=self.settings.leavers_interval_s),
                    lambda: leavers.scan(self.engine, self.directory),
                ),
            ],
            instance_id=self.settings.instance_id,
        )
        self._thread = threading.Thread(
            target=scheduler.run_forever, args=(self._stop, timedelta(milliseconds=250)), daemon=True
        )
        self._thread.start()

    def stop_background(self) -> None:
        self._stop.set()
        for thread in (self._thread, self._refresher):
            if thread is not None:
                thread.join(timeout=10)

    def _refresh_credentials(self) -> None:
        """Renew this instance's Lakebase token before it expires. Postgres checks it only at login, so a failed
        renewal is retried here while open connections keep working (ADR-0021)."""
        while not self._stop.wait(CREDENTIAL_REFRESH_S):
            try:
                if self.credentials is not None:
                    self.credentials.refresh_if_needed()
            except Exception:
                log.exception("renewing the database credential failed; retrying")


ReadPath = tuple[QueryEngine, RateLookup, CalendarLookup, HistoryReader, VaultLookup, TableLookup, ReadinessCheck]


def read_path(settings: Settings) -> ReadPath:
    """The query engine, the narrow rate, calendar and vault lookups and the engine tables' history over one Spark
    Connect session pool, and a readiness check that holds the server to the Spark version and pinned settings the
    results depend on."""
    from close_platform.query.connect import ConnectSessions
    from close_platform.query.dataframe import DataFrameBackend

    if settings.spark_remote is None or settings.cursor_secret is None:
        raise ValueError("the read path needs CLOSE_SPARK_REMOTE and CLOSE_CURSOR_SECRET")
    sessions = ConnectSessions(
        settings.spark_remote,
        concurrency=settings.query_concurrency,
        timeout_s=float(settings.query_timeout_s),
        acquire_timeout_s=settings.query_slot_wait_s,
    )
    resolver = PathTableResolver(lake_root=settings.lake_root)
    backend = DataFrameBackend(sessions.run, resolver)
    engine = QueryEngine(backend, CursorCodec(settings.cursor_secret.get_secret_value().encode()))

    def check() -> tuple[bool, str]:
        return sessions.readiness(settings.spark_version, PINNED_SPARK_CONF)

    rates, calendars = DataFrameRates(sessions.run, resolver), DataFrameCalendars(sessions.run, resolver)
    vault, tables = DataFrameVault(sessions.run, resolver), DataFrameTables(sessions.run, resolver)
    return engine, rates, calendars, DataFrameHistory(sessions.run, resolver), vault, tables, check


def warehouse_read_path(settings: Settings) -> ReadPath:
    """Stage 10c (ADR-0021): the query engine, the rate, calendar and vault lookups and the engine tables' history on a
    SQL warehouse, for an app on Databricks, and a readiness check that the warehouse exists and the app may use it. The
    check runs no statement, so a probe never starts a stopped warehouse."""
    from close_platform.query.warehouse import (
        Warehouse,
        WarehouseBackend,
        WarehouseCalendars,
        WarehouseHistory,
        WarehouseRates,
        WarehouseTables,
        WarehouseVault,
    )

    if settings.sql_warehouse_id is None or settings.cursor_secret is None:
        raise ValueError("the warehouse read path needs CLOSE_SQL_WAREHOUSE_ID and CLOSE_CURSOR_SECRET")

    def client() -> WorkspaceClient:  # built on first use, with the app's own credentials
        # Stage 12a: the SDK retries a throttled warehouse for 300 s by default, holding the slot and the thread; a
        # query's retries end with its timeout instead.
        budget = settings.query_timeout_s
        return WorkspaceClient(config=Config(retry_timeout_seconds=budget, http_timeout_seconds=budget))

    warehouse = Warehouse(
        client,
        settings.sql_warehouse_id,
        concurrency=settings.query_concurrency,
        timeout_s=float(settings.query_timeout_s),
        slot_wait_s=settings.query_slot_wait_s,
    )
    resolver = resolver_for(settings.lake_root)
    engine = QueryEngine(
        WarehouseBackend(warehouse, resolver), CursorCodec(settings.cursor_secret.get_secret_value().encode())
    )

    def check() -> tuple[bool, str]:
        try:
            found = warehouse.client.warehouses.get(warehouse.warehouse_id)
        except Exception as exc:  # no such warehouse, no permission, or the workspace can't be reached
            return False, f"SQL warehouse {warehouse.warehouse_id}: {type(exc).__name__}"
        state = found.state.value if found.state else "unknown"
        return True, f"SQL warehouse {warehouse.warehouse_id} ({state}; started on demand)"

    rates, calendars = WarehouseRates(warehouse, resolver), WarehouseCalendars(warehouse, resolver)
    vault, tables = WarehouseVault(warehouse, resolver), WarehouseTables(warehouse, resolver)
    return engine, rates, calendars, WarehouseHistory(warehouse, resolver), vault, tables, check


def _workspace_groups(settings: Settings) -> GroupSource | None:
    """Stage 13a: the workspace's identity endpoint for the current user, on the host the app's Databricks client
    uses (the Jobs API emulator locally); None without one, so people hold only their own grants."""
    host = os.environ.get("DATABRICKS_HOST", "").strip()
    if not host or not settings.groups_enabled:
        return None
    return DatabricksGroups(host if "://" in host else f"https://{host}", timeout_s=settings.groups_timeout_s)


def _workspace_directory(settings: Settings) -> Directory | None:
    """Stage 13c: the workspace's users, read with the app's own identity, on the host its Databricks client uses (the
    Jobs API emulator locally); None without one, so only dormant people are found."""
    if not os.environ.get("DATABRICKS_HOST", "").strip() or not settings.leavers_directory_enabled:
        return None
    timeout = settings.groups_timeout_s * 15  # a page of a thousand users, not one person's groups

    def client() -> WorkspaceClient:
        return WorkspaceClient(config=Config(retry_timeout_seconds=int(timeout * 4), http_timeout_seconds=int(timeout)))

    return DatabricksDirectory(client)


def build_context(
    settings: Settings,
    *,
    engine: Engine | None = None,
    compute: ComputeBackend | None = None,
    query: QueryEngine | None = None,
    rates: RateLookup | None = None,
    calendars: CalendarLookup | None = None,
    history: HistoryReader | None = None,
    vault: VaultLookup | None = None,
    tables: TableLookup | None = None,
    groups: GroupSource | None = None,
    directory: Directory | None = None,
    erp: ErpAdapter | None = None,
) -> AppContext:
    credentials = None
    if engine is None:
        credentials = credential_provider()
        engine = make_engine(
            credentials,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_timeout_s=settings.db_pool_wait_s,
        )
    readiness: list[tuple[str, ReadinessCheck]] = []
    job_ids = configured_jobs(settings)
    if compute is None:
        compute = jobs_backend(
            retry_timeout_s=settings.jobs_retry_timeout_s, http_timeout_s=settings.jobs_http_timeout_s
        )
        if job_ids:  # a deployment without jobs (Stage 10a) has no Jobs API dependency to check
            readiness.append(("jobs_api", jobs_readiness(next(iter(job_ids.values())))))
    if query is None and settings.spark_remote:
        query, found_rates, found_calendars, found_history, found_vault, found_tables, spark_ready = read_path(settings)
        rates = rates or found_rates
        calendars = calendars or found_calendars
        history = history or found_history
        vault = vault or found_vault
        tables = tables or found_tables
        readiness.append(("spark_connect", spark_ready))
    elif query is None and settings.sql_warehouse_id:
        query, found_rates, found_calendars, found_history, found_vault, found_tables, warehouse_ready = (
            warehouse_read_path(settings)
        )
        rates = rates or found_rates
        calendars = calendars or found_calendars
        history = history or found_history
        vault = vault or found_vault
        tables = tables or found_tables
        readiness.append(("sql_warehouse", warehouse_ready))
    coordinator = RunCoordinator(
        engine,
        compute,
        env=settings.env,
        actor=settings.instance_id,
        job_ids=job_ids,
        build_params=job_params(settings),
        quarantine=timedelta(seconds=settings.quarantine_s),
        token_window=timedelta(seconds=settings.token_window_s),
    )
    ctx = AppContext(
        settings,
        engine,
        compute,
        coordinator,
        query,
        rates,
        calendars,
        history=history,
        vault=vault,
        tables=tables,
        memberships=Memberships(
            engine, groups or _workspace_groups(settings), ttl_s=settings.groups_ttl_s, stale_s=settings.groups_stale_s
        ),
        directory=directory or _workspace_directory(settings),
        erp=erp or adapter_for(settings),
        credentials=credentials,
    )

    def database() -> tuple[bool, str]:
        with engine.connect() as conn:
            head = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        return head == SCHEMA_HEAD, f"schema at {head}, expected {SCHEMA_HEAD}"

    ctx.readiness = [("database", database), *readiness]
    return ctx
