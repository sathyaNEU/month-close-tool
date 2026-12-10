"""App settings from the environment (``CLOSE_*``). Database settings are the libpq ``PG*`` variables
(injected by a Lakebase resource in production), and the Jobs API client reads ``DATABRICKS_*`` itself."""

from __future__ import annotations

import socket
from typing import Final, Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from close_contracts.enums import Env
from close_platform.db.credentials import running_in_databricks_app

# Stage 13a: who holds a role through a group, as the database answers it (the effective_roles view, migration 0019),
# counts a membership read within the last 24 hours, so a person's groups never stand longer than that in the app.
GROUPS_STANDING_MAX_S: Final = 86_400.0
GROUPS_TIMEOUT_MAX_S: Final = 30.0  # a request waits at most this long for a person's groups


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLOSE_", extra="ignore", frozen=True)

    env: Env = Env.LOCAL
    instance_id: str = socket.gethostname()
    # Stage 10a (ADR-0021): while no platform_admin exists, the caller whose proxy email this is becomes one, once.
    bootstrap_admin_email: str | None = None
    job_id_smoke: int | None = None  # the app's smoke-job resource; optional until Stage 10b wires the jobs (ADR-0021)
    job_id_post_journals: int | None = None  # Stage 7b; the app's job resource in production
    job_id_journal_ref: int | None = None  # Stage 8a: the journaling stand-in
    job_id_supporting_ref: int | None = None  # Stage 8c-2: the supporting-balances stand-in
    job_id_match_ref: int | None = None  # Stage 15a: the matching stand-in
    job_id_upload_ref: int | None = None  # Stage 15e-1: an uploaded file's rows into the lake
    job_id_pii_erase: int | None = None  # Stage 11d: erases people from the vault
    lake_root: str = "s3a://close-lake/local"
    # Stage 9a: the built UI. None means the copy packaged with the app (close_app/ui_dist), if there is one.
    ui_dir: str | None = None

    scheduler_enabled: bool = True
    relay_interval_s: int = 1
    poll_interval_s: int = 2
    journal_tasks_interval_s: int = 60  # recurring journals and approval reminders (Stage 7)
    quarantine_s: int = 600
    token_window_s: int = 3600

    # Short retry budget: the SDK default (300 s) would stall the poller for minutes during an outage.
    jobs_retry_timeout_s: int = 15
    jobs_http_timeout_s: int = 10

    # Read path (Stage 1b): a Spark Connect endpoint, sc://spark-connect:15002 locally.
    spark_remote: str | None = None
    spark_version: str = "4.1.3"  # the Spark version the read path's server must report
    # Stage 10c (ADR-0021): on Databricks, a SQL warehouse instead, from the app's sql_warehouse resource.
    sql_warehouse_id: str | None = None
    cursor_secret: SecretStr | None = None  # signs page cursors; required with either read path
    # Stage 11a (ADR-0024): who Delta's history says the engine's jobs commit as on Databricks (the install's service
    # principal, or the dev workspace's deploying user), for the writer check. Unset locally, where Delta records no
    # user and the check reads each commit's run metadata instead.
    jobs_identity: str | None = None
    # Stage 11b (ADR-0025): each user's writes, per app instance: this many at once, refilled at this rate; 0 is off.
    write_burst: int = 1000
    writes_per_second: float = 20.0
    query_timeout_s: int = 30
    query_concurrency: int = 4
    # Stage 12a: each instance's capacity, and how long a request waits for it before a 503 with Retry-After.
    db_pool_size: int = 10
    db_max_overflow: int = 10
    db_pool_wait_s: float = 2.0
    query_slot_wait_s: float = 2.0
    worker_threads: int = 40  # the request handlers' thread pool (AnyIO's default is 40)
    # Stage 13a (ADR-0028): people's groups, read with their own forwarded tokens: fresh for this long, standing this
    # long when they can't be read again, and how long a read may take.
    groups_enabled: bool = True
    groups_ttl_s: float = 600.0
    groups_stale_s: float = 86_400.0  # at most GROUPS_STANDING_MAX_S
    groups_timeout_s: float = 2.0
    # Stage 13c (ADR-0029): leavers. People not seen for this many days are dormant; the workspace's users are read
    # this often, with the app's own identity, for those it lists as inactive or not at all.
    leavers_dormant_days: int = 45
    leavers_interval_s: float = 86_400.0
    leavers_directory_enabled: bool = True
    # Stage 16c (ADR-0042): the install's ERP adapter, and the entities whose journals go through it, comma-separated
    # (none listed: every entity's). Without an adapter, an outside feed writes documents back (POST /posting/status).
    erp_adapter: Literal["none", "standin"] = "none"
    erp_url: str | None = None
    erp_entities: str = ""
    erp_timeout_s: float = 10.0

    @property
    def erp_entity_ids(self) -> frozenset[str]:
        return frozenset(e.strip() for e in self.erp_entities.split(",") if e.strip())

    @model_validator(mode="after")
    def _local_only_on_a_workstation(self) -> Settings:
        if self.env == Env.LOCAL and running_in_databricks_app():
            raise ValueError("CLOSE_ENV must name a deployed environment inside a Databricks App")
        if self.spark_remote and self.sql_warehouse_id:
            raise ValueError("the read path is CLOSE_SPARK_REMOTE or CLOSE_SQL_WAREHOUSE_ID, not both")
        if (self.spark_remote or self.sql_warehouse_id) and (
            self.cursor_secret is None or len(self.cursor_secret.get_secret_value()) < 32
        ):
            raise ValueError("CLOSE_CURSOR_SECRET (32+ characters) is required with a read path")
        if not 0 < self.groups_ttl_s <= self.groups_stale_s <= GROUPS_STANDING_MAX_S:
            raise ValueError(
                "CLOSE_GROUPS_TTL_S must be positive and at most CLOSE_GROUPS_STALE_S, which is at most "
                f"{GROUPS_STANDING_MAX_S:.0f} (the window the effective_roles view counts a membership in)"
            )
        if not 1 <= self.leavers_dormant_days <= 3650 or self.leavers_interval_s < 10:
            raise ValueError("CLOSE_LEAVERS_DORMANT_DAYS is 1 to 3650, and CLOSE_LEAVERS_INTERVAL_S at least 10")
        if not 0 < self.groups_timeout_s <= GROUPS_TIMEOUT_MAX_S:
            raise ValueError(f"CLOSE_GROUPS_TIMEOUT_S must be positive and at most {GROUPS_TIMEOUT_MAX_S:.0f}")
        if self.erp_adapter != "none" and not self.erp_url:
            raise ValueError("CLOSE_ERP_URL is required with an ERP adapter")
        if self.erp_adapter == "standin" and self.env != Env.LOCAL:
            raise ValueError("the stand-in ERP is the local stack's only: choose the install's own adapter")
        if not 0 < self.erp_timeout_s <= 120:
            raise ValueError("CLOSE_ERP_TIMEOUT_S must be positive and at most 120")
        return self
