"""Deploy the app to a Databricks development workspace (Stage 10a, ADR-0021). Bundles and the CLI come with 10d.

    uv run python tools/databricks_dev.py deploy [--app close-dev] [--project close-dev]
    uv run python tools/databricks_dev.py status [--app close-dev]
    uv run python tools/databricks_dev.py verify [--app close-dev] [--keep-running]   (the 10a gate's workspace check)
    uv run python tools/databricks_dev.py start|stop [--app close-dev]
    uv run python tools/databricks_dev.py reset-ledger [--app close-dev] [--catalog close_dev]   (as ``engine`` does)

A running app bills by the hour even when idle, so development happens locally and the app runs only for checks:
``verify`` starts a stopped app for its check and stops it again, and ``stop`` stops it after a deploy.

Authentication is the Databricks SDK's default: DATABRICKS_HOST with a profile or token on a workstation, or, in a
Claude Code cloud session, DATABRICKS_TOKEN=proxy-injected while the session's proxy adds the real token.

``deploy`` does, in order:
1. builds ``dist/app-databricks`` and renders its ``app.yaml`` for the target;
2. uploads it to ``/Workspace/Users/<you>/<app>/`` (replacing what was there);
3. makes sure the app exists with the Lakebase database attached (``CAN_CONNECT_AND_CREATE``), which creates the
   app's Postgres role;
4. creates or updates the migration job (serverless, environment 6, our wheels) and runs it as you: it sets up the
   roles and the ``close`` schema, migrates under ``close_migrator`` and checks the app role's privileges;
5. deploys the app and waits until the ``/readyz`` health check passes (the schema at the app's head).
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import json
import shutil
import sys
import time
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_bytes, token_urlsafe
from typing import Any, Final

REPO: Final = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))  # run as a script: make the repository's `tools` package importable

from tools import build_dist  # noqa: E402

RESULT_PREFIX: Final = "CLOSE_SETUP_RESULT "
VERIFY_PREFIX: Final = "CLOSE_DEV_VERIFY "
# Stage 13a (ADR-0028): user authorization, so the Apps proxy forwards each person's token, which the app reads their
# groups with. These are its default scopes: they read the person's own identity, and no data or compute. They apply
# when an app names no scopes, and can't be named: a workspace refuses them as scopes to set.
USER_API_SCOPES: Final = ("iam.access-control:read", "iam.current-user:read")


def user_authorization() -> dict[str, Any]:
    """What every create and update of the app sets for user authorization (Stage 13a): no scopes of its own, so the
    defaults apply, and the person's token forwarded."""
    return {"forward_user_access_token": True}


ENVIRONMENT_VERSION: Final = "6"  # serverless: Python 3.12.3
MIGRATE_SCRIPT: Final = """\
# Stage 10a migration job entry point (tools/databricks_dev.py writes it; ADR-0021).
import sys

from close_app.lakebase_setup import main

code = main(sys.argv[1:])
if code:
    raise SystemExit(code)
"""


def yaml_scalar(value: str) -> str:
    """A YAML double-quoted scalar: JSON's string syntax is valid YAML."""
    return json.dumps(value)


def render_app_yaml(
    template: str,
    *,
    env: str,
    lakebase_endpoint: str,
    bootstrap_admin_email: str,
    lake_root: str | None = None,
    jobs: Sequence[str] = (),
    read_path: bool = False,
    jobs_identity: str | None = None,
    settings: Sequence[tuple[str, str]] = (),
) -> str:
    """The app.yaml for a target. Stage 10b adds the lake's root and, for each job the app starts, its id from the
    app's job resource (``valueFrom``); without jobs, the app runs without them (ADR-0021). Stage 10c adds the SQL
    warehouse the app reads through and the key that signs its page cursors, each from its resource. Stage 11a adds who
    the jobs commit as, for the writer check (ADR-0024). They follow the template's own entries, as the env list is
    its last block: the template stays a YAML file of its own. Stage 12a adds an install's own settings for the app
    (``CLOSE_<NAME>``), as ``databricks_install.Sizing`` checked them."""
    if not template.endswith("    value: {bootstrap_admin_email}\n"):
        raise ValueError("app.databricks.yaml must end with the env list's last entry")
    engine = "".join(
        [
            *([f"  - name: CLOSE_LAKE_ROOT\n    value: {yaml_scalar(lake_root)}\n"] if lake_root else []),
            *(
                f"  - name: CLOSE_JOB_ID_{key.upper()}\n    valueFrom: {yaml_scalar(job_resource(key))}\n"
                for key in jobs
            ),
            *(
                [
                    f"  - name: CLOSE_SQL_WAREHOUSE_ID\n    valueFrom: {yaml_scalar(WAREHOUSE_RESOURCE)}\n",
                    f"  - name: CLOSE_CURSOR_SECRET\n    valueFrom: {yaml_scalar(CURSOR_RESOURCE)}\n",
                ]
                if read_path
                else []
            ),
            *([f"  - name: CLOSE_JOBS_IDENTITY\n    value: {yaml_scalar(jobs_identity)}\n"] if jobs_identity else []),
            *(f"  - name: CLOSE_{key.upper()}\n    value: {yaml_scalar(value)}\n" for key, value in settings),
        ]
    )
    return (
        template.format(
            env=yaml_scalar(env),
            lakebase_endpoint=yaml_scalar(lakebase_endpoint),
            bootstrap_admin_email=yaml_scalar(bootstrap_admin_email),
        )
        + engine
    )


def job_resource(key: str) -> str:
    """The app resource that gives the app a job's id (Stage 10b)."""
    return f"job-{key.replace('_', '-')}"


def migrate_parameters(
    *,
    endpoint: str,
    host: str,
    database: str,
    app_role: str,
    folder: str,
    reader_roles: Sequence[str] = (),
) -> list[str]:
    """The migration job's arguments. Stage 10b adds the jobs' identities, which read Postgres as
    ``close_ledger_reader``. The engine check adds its own at run time (:func:`verify_engine`)."""
    return [
        "--endpoint", endpoint, "--host", host, "--database", database, "--app-role", app_role,
        "--alembic-ini", f"{folder}/migrations/alembic.ini",
        *(arg for role in reader_roles for arg in ("--reader-role", role)),
    ]  # fmt: skip


def job_dependencies(paths: Iterable[str | None]) -> list[str]:
    """The migration job's libraries: our wheels only (uv build also leaves a .gitignore in the folder)."""
    return sorted(p for p in paths if p is not None and p.endswith(".whl"))


# ---------------------------------------------------------------------------------------------- the engine (10b)

BUNDLE: Final = REPO / "engine" / "databricks.yml"
CATALOG_SCHEMAS: Final = ("ops", "ref", "landing", "match", "ledger", "pii")  # the logical schemas (close_contracts)
ENGINE_ENVIRONMENT: Final = "engine"


def engine_jobs() -> list[Any]:
    """The engine's job definitions, as the jobs emulator reads them from the bundle (strictly, so a job the emulator
    would refuse is refused here too)."""
    from close_jobs_emulator.bundle import load_bundle

    return sorted(load_bundle(BUNDLE).values(), key=lambda j: j.key)


def serverless_job(
    job: Any, *, prefix: str, wheels: Sequence[str], overrides: dict[str, str], run_as: str | None = None
) -> Any:
    """A bundle job as a serverless job: environment 6 with our wheels, the same wheel task and arguments, the run
    parameters' defaults overridden for the workspace (the lake root, the Lakebase target), and no retries (Stage 10b).
    Stage 10d: ``run_as`` names the service principal (its application id) the job runs as; without it, the job runs
    as its creator."""
    from databricks.sdk.service.compute import Environment
    from databricks.sdk.service.jobs import (
        JobEnvironment,
        JobParameterDefinition,
        JobRunAs,
        JobSettings,
        PythonWheelTask,
        QueueSettings,
        Task,
    )

    defaults = job.defaults() | {k: v for k, v in overrides.items() if k in job.defaults()}
    return JobSettings(
        run_as=JobRunAs(service_principal_name=run_as) if run_as else None,
        name=f"{prefix}-{job.key.replace('_', '-')}",
        description=f"month-close-tool: the engine's {job.key} job (Stage 10b; engine/databricks.yml)",
        max_concurrent_runs=job.max_concurrent_runs,
        timeout_seconds=job.timeout_seconds,
        queue=QueueSettings(enabled=job.queue_enabled),
        parameters=[JobParameterDefinition(name=p.name, default=defaults[p.name]) for p in job.parameters],
        environments=[
            JobEnvironment(
                environment_key=ENGINE_ENVIRONMENT,
                spec=Environment(environment_version=ENVIRONMENT_VERSION, dependencies=list(wheels)),
            )
        ],
        tasks=[
            Task(
                task_key=job.task.task_key,
                environment_key=ENGINE_ENVIRONMENT,
                max_retries=0,  # retries belong to the control plane: a new attempt, a new fencing token
                python_wheel_task=PythonWheelTask(
                    package_name=job.task.package_name,
                    entry_point=job.task.entry_point,
                    parameters=list(job.task.parameters),
                ),
            )
        ],
    )


def setup_result(logs: str | None) -> dict[str, Any] | None:
    lines = [ln for ln in (logs or "").splitlines() if ln.startswith(RESULT_PREFIX)]
    if len(lines) != 1:
        return None
    parsed = json.loads(lines[0][len(RESULT_PREFIX) :])
    return parsed if isinstance(parsed, dict) else None


def _stage(
    folder_name: str,
    *,
    env: str,
    endpoint: str,
    admin_email: str,
    lake_root: str | None = None,
    jobs: Sequence[str] = (),
    read_path: bool = False,
    jobs_identity: str | None = None,
    settings: Sequence[tuple[str, str]] = (),
) -> Path:
    """The artifact with its app.yaml rendered and the migration entry point added, in dist/stage/<app>."""
    built = build_dist.build_app_databricks()
    staged = REPO / "dist" / "stage" / folder_name
    if staged.exists():
        shutil.rmtree(staged)
    shutil.copytree(built, staged)
    template = (built / "app.yaml").read_text()
    staged.joinpath("app.yaml").write_text(
        render_app_yaml(
            template,
            env=env,
            lakebase_endpoint=endpoint,
            bootstrap_admin_email=admin_email,
            lake_root=lake_root,
            jobs=jobs,
            read_path=read_path,
            jobs_identity=jobs_identity,
            settings=settings,
        )
    )
    staged.joinpath("migrate.py").write_text(MIGRATE_SCRIPT)
    return staged


def _upload(w: Any, staged: Path, folder: str) -> None:
    from databricks.sdk.errors import NotFound
    from databricks.sdk.service.workspace import ImportFormat

    with contextlib.suppress(NotFound):  # a first deploy has nothing to replace
        w.workspace.delete(folder, recursive=True)
    for path in sorted(p for p in staged.rglob("*") if p.is_file()):
        target = f"{folder}/{path.relative_to(staged).as_posix()}"
        w.workspace.mkdirs(target.rsplit("/", 1)[0])
        w.workspace.upload(target, path.read_bytes(), format=ImportFormat.RAW, overwrite=True)


def _lakebase(w: Any, project: str) -> tuple[str, str, str, str]:
    """The project's default branch, its read-write endpoint and host, and its database (ADR-0021: one per install)."""
    branch = w.postgres.get_project(f"projects/{project}").status.default_branch
    endpoint = next(e for e in w.postgres.list_endpoints(parent=branch) if e.name.endswith("/primary"))
    host = endpoint.status.hosts.host
    database = next(iter(w.postgres.list_databases(parent=branch)))
    return branch, endpoint.name, host, database.name


def _ensure_app(w: Any, name: str, branch: str, database: str) -> Any:
    from databricks.sdk.errors import NotFound
    from databricks.sdk.service.apps import App, AppResource, AppResourcePostgres, AppResourcePostgresPostgresPermission

    resource = AppResource(
        name="postgres",
        description="the control-plane database (Lakebase Autoscaling)",
        postgres=AppResourcePostgres(
            branch=branch, database=database, permission=AppResourcePostgresPostgresPermission.CAN_CONNECT_AND_CREATE
        ),
    )
    try:
        app = w.apps.get(name)
    except NotFound:
        print(f"creating the app {name} (its compute starts; a few minutes)...", flush=True)
        return w.apps.create_and_wait(
            App(name=name, description="month-close-tool (Stage 10a dev)", resources=[resource], **user_authorization())
        )
    if not any(r.postgres is not None for r in app.resources or []):
        print(f"attaching the Lakebase database to {name}...", flush=True)
        app = w.apps.update(
            name, App(name=name, description=app.description, resources=[resource], **user_authorization())
        )
    return app


def _migration_job(w: Any, name: str, folder: str, parameters: list[str]) -> int:
    from databricks.sdk.service.compute import Environment
    from databricks.sdk.service.jobs import JobEnvironment, JobSettings, SparkPythonTask, Task

    wheels = job_dependencies(o.path for o in w.workspace.list(f"{folder}/wheels"))
    settings = JobSettings(
        name=f"{name}-migrate",
        description="month-close-tool: Lakebase roles, schema and migrations (Stage 10a, ADR-0021)",
        max_concurrent_runs=1,
        environments=[
            JobEnvironment(
                environment_key="setup",
                spec=Environment(environment_version=ENVIRONMENT_VERSION, dependencies=wheels),
            )
        ],
        tasks=[
            Task(
                task_key="migrate",
                environment_key="setup",
                spark_python_task=SparkPythonTask(python_file=f"{folder}/migrate.py", parameters=parameters),
            )
        ],
    )
    existing = [j for j in w.jobs.list(name=settings.name) if j.settings and j.settings.name == settings.name]
    if existing:
        w.jobs.reset(existing[0].job_id, settings)
        return int(existing[0].job_id)
    return int(w.jobs.create(**settings.as_shallow_dict()).job_id)


def _run_migration(w: Any, job_id: int, extra: Sequence[str] = ()) -> dict[str, Any]:
    """Run the migration job (idempotent) and return its result line; ``extra`` arguments follow the job's own."""
    if extra:
        task = w.jobs.get(job_id).settings.tasks[0]
        run = w.jobs.run_now_and_wait(job_id, python_params=[*task.spark_python_task.parameters, *extra])
    else:
        run = w.jobs.run_now_and_wait(job_id)
    task = run.tasks[0]
    output = w.jobs.get_run_output(task.run_id)
    result = setup_result(output.logs)
    state = run.state.result_state.value if run.state and run.state.result_state else None
    if state != "SUCCESS" or result is None or not result.get("ok"):
        message = (output.error or "") + "\n" + (output.error_trace or "")[-3000:] + "\n" + (output.logs or "")[-3000:]
        raise SystemExit(f"the migration job ended {state}; checks: {result}\n{message}")
    return result


# ---------------------------------------------------------------------------------------------- the engine (10b)

ENGINE_PREFIX: Final = "CLOSE_DEV_ENGINE "
JOB_RESULT_PREFIX: Final = "CLOSE_JOB_RESULT "  # close_engine.jobs.RESULT_PREFIX
APP_JOBS: Final = ("smoke", "post_journals", "journal_ref", "supporting_ref", "pii_erase")  # the jobs the app starts
SEED_ENTITY: Final = "US01"  # the sample entity the dev workspace's engine check journals
SMOKE_ROWS: Final = 100


def _ensure_catalog(w: Any, catalog: str) -> None:
    """The install's catalog, the engine's schemas in it, and the evidence volume (Stage 10b)."""
    from databricks.sdk.errors import InvalidState, NotFound
    from databricks.sdk.service.catalog import VolumeType

    try:
        w.catalogs.get(catalog)
    except NotFound:
        print(f"creating the catalog {catalog}...", flush=True)
        try:
            w.catalogs.create(name=catalog, comment="month-close-tool: the engine's tables (Stage 10b)")
        except InvalidState:  # a metastore without a storage root: Default Storage takes SQL (or the UI), not the API
            _create_catalog_with_sql(w, catalog)
    have = {x.name for x in w.schemas.list(catalog_name=catalog)}
    for schema in CATALOG_SCHEMAS:
        if schema not in have:
            w.schemas.create(name=schema, catalog_name=catalog)
    if "evidence" not in {v.name for v in w.volumes.list(catalog_name=catalog, schema_name="ops")}:
        w.volumes.create(catalog_name=catalog, schema_name="ops", name="evidence", volume_type=VolumeType.MANAGED)


def _create_catalog_with_sql(w: Any, catalog: str) -> None:
    """``CREATE CATALOG`` on a serverless SQL warehouse, which uses the account's Default Storage when the metastore
    has no storage root (the API refuses then). The warehouse is stopped again if it was stopped."""
    warehouse = _serverless_warehouse(w)
    was_running = warehouse.state is not None and warehouse.state.value == "RUNNING"
    try:
        done = w.statement_execution.execute_statement(
            warehouse_id=warehouse.id,
            statement=f"CREATE CATALOG IF NOT EXISTS `{catalog}` COMMENT 'month-close-tool: the engine tables'",
            wait_timeout="50s",
        )
        deadline = time.monotonic() + 600  # a cold warehouse can take longer than one wait: finish before stopping it
        while done.status and done.status.state and done.status.state.value in {"PENDING", "RUNNING"}:
            if time.monotonic() > deadline:
                w.statement_execution.cancel_execution(done.statement_id)
                break
            time.sleep(5)
            done = w.statement_execution.get_statement(done.statement_id)
    finally:
        if not was_running:
            w.warehouses.stop(warehouse.id)
    state = done.status.state.value if done.status and done.status.state else None
    if state != "SUCCEEDED":
        error = done.status.error.message if done.status and done.status.error else ""
        raise SystemExit(f"CREATE CATALOG {catalog} ended {state}: {error}")


def _upsert_job(w: Any, settings: Any) -> int:
    existing = [j for j in w.jobs.list(name=settings.name) if j.settings and j.settings.name == settings.name]
    if existing:
        w.jobs.reset(existing[0].job_id, settings)
        return int(existing[0].job_id)
    return int(w.jobs.create(**settings.as_shallow_dict()).job_id)


def _engine_job_ids(w: Any, app_name: str) -> dict[str, int]:
    ids = {}
    for job in engine_jobs():
        name = f"{app_name}-{job.key.replace('_', '-')}"
        found = [j for j in w.jobs.list(name=name) if j.settings and j.settings.name == name]
        if found and found[0].job_id is not None:
            ids[job.key] = int(found[0].job_id)
    return ids


def run_parameters(lease: str, token: int, **extra: str) -> dict[str, str]:
    """A run's contract parameters, as the control plane would give them (close_app.context.job_params). The checks
    use their own ``verify:`` leases, with tokens from the clock, so they never fence out the app's own runs."""
    return {
        "run_id": uuid.uuid4().hex,
        "attempt": "1",
        "lease_resource": lease,
        "fencing_token": str(token),
        "requested_at": datetime.now(UTC).isoformat(),
        "request_id": "none",
        **extra,
    }


def job_result(logs: str | None) -> dict[str, Any] | None:
    lines = [ln for ln in (logs or "").splitlines() if ln.startswith(JOB_RESULT_PREFIX)]
    if len(lines) != 1:
        return None
    parsed = json.loads(lines[0][len(JOB_RESULT_PREFIX) :])
    return parsed if isinstance(parsed, dict) else None


def _run_job(w: Any, job_id: int, parameters: dict[str, str]) -> dict[str, Any]:
    """Run a job and wait; its state and its result line (or the error's tail). A run that fails is reported, not
    raised, so a check can say which job failed and why."""
    from databricks.sdk.errors import OperationFailed

    started = w.jobs.run_now(job_id, job_parameters=parameters)
    try:
        with contextlib.suppress(OperationFailed):  # read the run either way, below
            started.result()
        run = w.jobs.get_run(started.run_id)
        task = run.tasks[0]
        output = w.jobs.get_run_output(task.run_id)
    except Exception as exc:  # the run started: say which, so whatever waits on it can still settle it
        return {"state": None, "result": None, "job_run": started.run_id, "error": f"{type(exc).__name__}: {exc}"}
    state = run.state.result_state.value if run.state and run.state.result_state else None
    out: dict[str, Any] = {"state": state, "result": job_result(output.logs), "job_run": started.run_id}
    if state != "SUCCESS":
        out["error"] = ((output.error or "") + " " + (output.error_trace or "")[-1500:]).strip()
    return out


def engine(app_name: str, project: str, catalog: str, *, jobs_only: bool = False, keep_data: bool = False) -> int:
    """Stage 10b: the catalog, the engine's jobs on serverless, the jobs' Lakebase access and the sample snapshot (the
    migration job again), the tables and the sample data, then the app redeployed with its jobs. ``keep_data`` leaves
    the catalog's tables and sample data as they are, for a change to the app alone (a migration and a deployment)."""
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.service.apps import App, AppResource, AppResourceJob, AppResourceJobJobPermission

    w = WorkspaceClient()
    me = w.current_user.me()
    if not me.user_name:
        raise SystemExit("deploy as a user: in dev the jobs run as the deploying user")
    folder = f"/Workspace/Users/{me.user_name}/{app_name}"
    _, endpoint, host, database = _lakebase(w, project)
    found = w.postgres.get_database(database).status
    if found is None or not found.postgres_database:
        raise SystemExit(f"{database} reports no Postgres database name")
    database_name = str(found.postgres_database)
    _ensure_catalog(w, catalog)
    built = build_dist.build_engine_databricks()
    engine_folder = f"{folder}-engine"  # beside the app's folder, which each app upload replaces
    print(f"uploading {built.relative_to(REPO)}...", flush=True)
    _upload(w, built, engine_folder)
    wheels = sorted(f"{engine_folder}/wheels/{p.name}" for p in (built / "wheels").glob("*.whl"))
    pins = json.loads((built / "dependencies.json").read_text())
    overrides = {
        "pii_scope": pii_scope(app_name),  # Stage 11d: datagen reads the key from it
        "root_uri": f"uc://{catalog}",
        "lakebase_endpoint": endpoint,
        "lakebase_host": host,
        "lakebase_database": database_name,
    }
    ids = {
        job.key: _upsert_job(w, serverless_job(job, prefix=app_name, wheels=[*wheels, *pins], overrides=overrides))
        for job in engine_jobs()
    }
    print("jobs:", json.dumps(ids, sort_keys=True), flush=True)
    if jobs_only:  # the engine's code and its jobs only: no migration, setup jobs or app deployment
        return 0
    app = w.apps.get(app_name)
    if not app.service_principal_client_id:
        raise SystemExit(f"{app_name} has no service principal yet: deploy it first")
    # The app's new artifact first: the migration job runs its wheels, which know the jobs' reader role.
    staged = _stage(app_name, env="dev", endpoint=endpoint, admin_email=me.user_name, lake_root=f"uc://{catalog}",
                    jobs=APP_JOBS, read_path=reads_through_a_warehouse(app),
                    jobs_identity=me.user_name)  # fmt: skip  # the dev workspace's jobs run as the deploying user
    _upload(w, staged, folder)
    parameters = migrate_parameters(
        endpoint=endpoint, host=host, database=database_name, app_role=app.service_principal_client_id,
        folder=folder, reader_roles=[me.user_name],
    )  # fmt: skip
    migration = _migration_job(w, app_name, folder, parameters)
    print("migration (the jobs' reader role):", _run_migration(w, migration), flush=True)
    clock = int(time.time())
    ensure_pii_key(w, pii_scope(app_name))  # before datagen; the dev workspace's jobs run as its creator
    for key, lease, extra in (
        ()
        if keep_data
        else (
            ("ddl_apply", "ddl:lake", {}),
            ("datagen", "datagen:lake", {"profile": "tiny", "seed": "11"}),
        )
    ):
        print(f"running {key}...", flush=True)
        outcome = _run_job(w, ids[key], run_parameters(lease, clock, **extra))
        if outcome["state"] != "SUCCESS":
            raise SystemExit(f"{key} ended {outcome['state']}: {outcome.get('error')}")
        print(f"{key}:", json.dumps(outcome["result"], sort_keys=True)[:600], flush=True)
    if not keep_data:  # a new sample: the ledger written from the last one, and its pin, go with it
        print("the sample ledger afresh:", json.dumps(reset_sample_ledger(w, app_name, catalog)), flush=True)
    resources = [r for r in app.resources or [] if r.job is None] + [
        AppResource(
            name=job_resource(key),
            description=f"the {key} job",
            job=AppResourceJob(id=str(ids[key]), permission=AppResourceJobJobPermission.CAN_MANAGE_RUN),
        )
        for key in APP_JOBS
    ]
    w.apps.update(
        app_name, App(name=app_name, description=app.description, resources=resources, **user_authorization())
    )
    return _redeploy(w, app_name, folder)


def _pending(app: Any) -> bool:
    """Whether a deployment is in progress: a new one pending, or the active one redeploying after a start."""

    def state(d: Any) -> str | None:
        return d.status.state.value if d and d.status and d.status.state else None

    return "IN_PROGRESS" in (state(app.pending_deployment), state(app.active_deployment))


def _redeploy(w: Any, app_name: str, folder: str) -> int:
    """Deploy the uploaded folder behind the /readyz health check. A stopped app's compute is started first, as a
    deployment needs it; its previous deployment may fail its health check meanwhile (an older schema head)."""
    from databricks.sdk.errors import OperationFailed
    from databricks.sdk.service.apps import AppDeployment

    if _compute(w.apps.get(app_name)) != "ACTIVE":
        print(f"starting {app_name}'s compute for the deployment...", flush=True)
        with contextlib.suppress(OperationFailed):
            w.apps.start_and_wait(app_name)
    deadline = time.monotonic() + 1500  # a start redeploys the previous deployment, and only one deploys at a time
    while _pending(w.apps.get(app_name)) and time.monotonic() < deadline:
        time.sleep(15)
    print("redeploying the app with its jobs (waits for the /readyz health check)...", flush=True)
    deployment = w.apps.deploy_and_wait(app_name, AppDeployment(source_code_path=folder))
    code = status(app_name, deployment=deployment)
    print(f"{app_name} is running and bills by the hour while it does: `databricks_dev.py stop` when you are done")
    return code


def ledger_tables() -> tuple[Any, ...]:
    """The lake's tables the journaling job writes an entity's ledger to (``close_engine.jobs.journal_reference``)."""
    from close_contracts.tables import Tables

    return (Tables.LEDGER_SUBLEDGER_LINES, Tables.LEDGER_GL_ROLLUP_LINES)


APPEND_ONLY: Final = "delta.appendOnly"


def delete_entity_ledger(rows: Any, catalog: str, entity_id: str) -> dict[str, int]:
    """Delete ``entity_id``'s rows from the ledger's tables in ``catalog``, with ``rows`` a statement runner (a SQL
    warehouse's ``Warehouse.rows``). Returns how many rows each table lost.

    The ledger's tables are append-only (the engine's control: no run rewrites a written ledger). Each is opened for
    this one delete and closed again whatever happens, then read back: a table left open stops the reset. Each step is
    a commit in the table's history, by whoever runs this."""
    from close_contracts.resolver import resolver_for

    resolver = resolver_for(f"uc://{catalog}")
    deleted: dict[str, int] = {}
    for table in ledger_tables():  # a resolver's identifier is the only text here; the entity is a parameter
        name = resolver.table(table)
        rows(f"ALTER TABLE {name} SET TBLPROPERTIES ('{APPEND_ONLY}' = 'false')", {})
        try:
            found = rows(f"DELETE FROM {name} WHERE entity_id = :e", {"e": entity_id})  # noqa: S608
        finally:
            rows(f"ALTER TABLE {name} SET TBLPROPERTIES ('{APPEND_ONLY}' = 'true')", {})
        closed = rows(f"SHOW TBLPROPERTIES {name} ('{APPEND_ONLY}')", {})
        if not closed or str(closed[0].get("value")).lower() != "true":
            raise SystemExit(f"{name} is no longer append-only: set {APPEND_ONLY} = true on it now")
        deleted[table.key] = int(found[0]["num_affected_rows"]) if found else 0
    return deleted


def reset_sample_ledger(w: Any, app_name: str, catalog: str) -> dict[str, Any]:
    """The sample entity's ledger afresh, after the sample data was generated again (Stage 13c's gate: 11d's tokenized
    sample no longer matched the deploy check's pin, so its journaling job refused it). First the pin, by the migration
    job, which forgets only a pin the check's own run wrote; then the entity's rows of the ledger in the catalog, on
    the serverless SQL warehouse, stopped again if it was stopped."""
    from close_platform.query.warehouse import Warehouse

    found = [j.job_id for j in w.jobs.list(name=f"{app_name}-migrate") if j.settings and j.job_id is not None]
    if not found:
        raise SystemExit(f"no {app_name}-migrate job: deploy first")
    pin = _run_migration(w, int(found[0]), ["--reset-journaling-check", SEED_ENTITY])["journaling_check_reset"]
    if "refused" in pin:
        raise SystemExit(f"{SEED_ENTITY}'s ledger is kept: {pin['refused']}")
    warehouse = _serverless_warehouse(w)
    was_running = warehouse.state is not None and warehouse.state.value == "RUNNING"
    try:
        lake = delete_entity_ledger(Warehouse(w, warehouse.id, concurrency=1, timeout_s=50).rows, catalog, SEED_ENTITY)
    finally:
        if not was_running:
            w.warehouses.stop(warehouse.id)
    return {"pin": pin, "lake": lake}


def verify_engine(app_name: str, catalog: str) -> int:
    """The 10b gate's workspace check: each job the app starts runs on serverless with the parameters the control
    plane gives, against the catalog and the jobs' Lakebase login, and the app has each job as a resource. One line
    for the gate. Serverless jobs stop when they end; the app isn't started.

    The journaling job reads its snapshot only while its run is in progress, so the check does what the control plane
    does around it, with the app's own code in the migration job: it opens a journaling run for the sample entity on
    the sample snapshot, runs the job as that run, and settles the run from the job's (reconciled, pinning the entity
    the first time, as the app's first run would; or refused or failed, with why)."""
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    ids = _engine_job_ids(w, app_name)
    missing = sorted((set(APP_JOBS) | {"ddl_apply"}) - set(ids))
    if missing:
        raise SystemExit(f"jobs missing: {missing}; run `databricks_dev.py engine` first")
    found = [j.job_id for j in w.jobs.list(name=f"{app_name}-migrate") if j.settings and j.job_id is not None]
    if not found:
        raise SystemExit(f"no {app_name}-migrate job: deploy first")
    migration = int(found[0])
    clock = int(time.time())
    lake = f"verify:ledger-{SEED_ENTITY}"
    runs = {
        "ddl_apply": _run_job(w, ids["ddl_apply"], run_parameters("ddl:lake", clock)),
        "smoke": _run_job(w, ids["smoke"], run_parameters("verify:smoke", clock, rows=str(SMOKE_ROWS))),
    }
    opened = _run_migration(w, migration, ["--open-journaling-check", SEED_ENTITY])["journaling_check"]
    settled: dict[str, Any] = {}
    if "refused" in opened:
        runs["journal_ref"] = {"state": None, "result": {"refused": f"not opened: {opened['refused']}"}}
    else:
        try:
            runs["journal_ref"] = _run_job(
                w, ids["journal_ref"],
                run_parameters(lake, clock, run_id=opened["journaling_run_id"], entity_id=SEED_ENTITY,
                               snapshot_hash=opened["snapshot_hash"], pinned_inputs=opened["pinned_inputs"]),
            )  # fmt: skip
        finally:  # settled even if the job couldn't be started (no job run: failed), so the entity isn't held up
            job_run = (runs.get("journal_ref") or {}).get("job_run") or 0
            arguments = ["--settle-journaling-check", opened["journaling_run_id"], "--job-run", str(job_run)]
            settled = _run_migration(w, migration, arguments)["journaling_check"]
    runs["post_journals"] = _run_job(w, ids["post_journals"], run_parameters(lake, clock + 1, entity_id=SEED_ENTITY))
    runs["supporting_ref"] = _run_job(
        w, ids["supporting_ref"],
        run_parameters(f"verify:supporting-{SEED_ENTITY}", clock, entity_id=SEED_ENTITY, through="2026-10"),
    )  # fmt: skip
    app = w.apps.get(app_name)
    attached = {
        r.name: r.job.permission.value
        for r in app.resources or []
        if r.job is not None and r.job.permission is not None
    }
    results = {k: v["result"] or {} for k, v in runs.items()}
    checks = {
        "ddl_apply": runs["ddl_apply"]["state"] == "SUCCESS" and bool(results["ddl_apply"].get("ok")),
        "smoke": runs["smoke"]["state"] == "SUCCESS" and results["smoke"].get("fenced") is False
        and results["smoke"].get("rows") == SMOKE_ROWS,
        "journal_ref": runs["journal_ref"]["state"] == "SUCCESS" and "refused" not in results["journal_ref"]
        and int(results["journal_ref"].get("lines", 0)) > 0 and settled.get("status") == "reconciled",
        "post_journals": runs["post_journals"]["state"] == "SUCCESS",
        "supporting_ref": runs["supporting_ref"]["state"] == "SUCCESS"
        and bool(results["supporting_ref"].get("balances")),
        "app_job_resources": all(attached.get(job_resource(k)) == "CAN_MANAGE_RUN" for k in APP_JOBS),
    }  # fmt: skip
    report = {
        "ok": all(checks.values()),
        "checks": checks,
        "catalog": catalog,
        "journaling_run": {"opened": opened, "settled": settled},
        "results": {k: {"state": v["state"], "result": _brief(v["result"]), "error": v.get("error", "")[:400]}
                    for k, v in runs.items()},
    }  # fmt: skip
    sys.stdout.write(ENGINE_PREFIX + json.dumps(report, sort_keys=True, default=str) + "\n")
    return 0 if report["ok"] else 1


def _brief(result: dict[str, Any] | None) -> dict[str, Any] | None:
    """A job result without its long parts (balances, digests of every table), for the gate's one line."""
    if result is None:
        return None
    keep = ("ok", "status", "refused", "events", "lines", "lines_written", "rollups_written", "journals", "written",
            "applied", "already", "inputs_digest", "rows", "fenced", "table", "spark_master")  # fmt: skip
    return {k: result[k] for k in keep if k in result} | (
        {"balances": len(result["balances"])} if isinstance(result.get("balances"), list) else {}
    )


# ---------------------------------------------------------------------------------------------- the read path (10c)

WAREHOUSE_RESOURCE: Final = "sql-warehouse"  # the app's SQL warehouse resource, CLOSE_SQL_WAREHOUSE_ID's source
CURSOR_RESOURCE: Final = "cursor-secret"  # the app's secret resource, CLOSE_CURSOR_SECRET's source
CURSOR_KEY: Final = "cursor-secret"  # the key in the app's secret scope, named after the app


def reads_through_a_warehouse(app: Any) -> bool:
    """Whether the app has its read path's warehouse (Stage 10c), so a redeploy keeps it."""
    return any(r.name == WAREHOUSE_RESOURCE and r.sql_warehouse is not None for r in app.resources or [])


def table_resource(table: Any) -> str:
    """The app resource that lets the app read one table (``table-ledger-journal-lines``)."""
    key: str = table.key
    return "table-" + key.replace(".", "-").replace("_", "-")


def read_path_resources(app_name: str, catalog: str, warehouse_id: str) -> list[Any]:
    """What the app reads with (Stage 10c): the warehouse (CAN_USE), the cursor key (READ), and SELECT on each table it
    serves, and nothing else in the catalog."""
    from databricks.sdk.service.apps import (
        AppResource,
        AppResourceSecret,
        AppResourceSecretSecretPermission,
        AppResourceSqlWarehouse,
        AppResourceSqlWarehouseSqlWarehousePermission,
        AppResourceUcSecurable,
        AppResourceUcSecurableUcSecurablePermission,
        AppResourceUcSecurableUcSecurableType,
    )

    from close_platform.query.warehouse import READ_TABLES

    return [
        AppResource(
            name=WAREHOUSE_RESOURCE,
            description="the SQL warehouse the app reads the catalog through",
            sql_warehouse=AppResourceSqlWarehouse(
                id=warehouse_id, permission=AppResourceSqlWarehouseSqlWarehousePermission.CAN_USE
            ),
        ),
        AppResource(
            name=CURSOR_RESOURCE,
            description="the key that signs the read path's page cursors",
            secret=AppResourceSecret(scope=app_name, key=CURSOR_KEY, permission=AppResourceSecretSecretPermission.READ),
        ),
        *(
            AppResource(
                name=table_resource(table),
                description=f"the read path reads {table.key}",
                uc_securable=AppResourceUcSecurable(
                    securable_full_name=f"{catalog}.{table.key}",
                    securable_type=AppResourceUcSecurableUcSecurableType.TABLE,
                    permission=AppResourceUcSecurableUcSecurablePermission.SELECT,
                ),
            )
            for table in READ_TABLES
        ),
    ]


def _serverless_warehouse(w: Any) -> Any:
    found = next((x for x in w.warehouses.list() if x.enable_serverless_compute), None)
    if found is None:
        raise SystemExit("no serverless SQL warehouse in the workspace")
    return found


def pii_scope(app_name: str) -> str:
    """The secret scope of an install's personal-data key (Stage 11d): its own, so the app, which reads the cursor
    key's scope, can never read it."""
    return f"{app_name}-pii"


def ensure_pii_key(w: Any, scope: str, readers: Sequence[str] = ()) -> bool:
    """The key that tokenizes personal data where it lands (Stage 11d, ADR-0027), made once in its own scope and
    never changed: a new key would give every value a new token. ``readers`` (the jobs' service principal) get READ on
    the scope; its creator manages it; nobody else, the app included, may read it. The value is never printed, written
    to a file or read back here. Returns whether the key was made now."""
    from databricks.sdk.service.workspace import AclPermission

    from close_engine.pii_key import KEY_NAME

    if scope not in {x.name for x in w.secrets.list_scopes()}:
        w.secrets.create_scope(scope=scope)
    made = KEY_NAME not in {x.key for x in w.secrets.list_secrets(scope)}
    if made:
        w.secrets.put_secret(scope, KEY_NAME, string_value=base64.b64encode(token_bytes(32)).decode("ascii"))
    for principal in readers:
        w.secrets.put_acl(scope, principal, AclPermission.READ)
    return made


def _ensure_cursor_secret(w: Any, scope: str) -> None:
    """The key that signs page cursors, created once in a secret scope named after the app. Its value is never
    printed, written to a file or read back here."""
    if scope not in {x.name for x in w.secrets.list_scopes()}:
        w.secrets.create_scope(scope=scope)
    if CURSOR_KEY not in {x.key for x in w.secrets.list_secrets(scope)}:
        w.secrets.put_secret(scope, CURSOR_KEY, string_value=token_urlsafe(48))


def _grant_use(w: Any, catalog: str, principal: str) -> None:
    """USE CATALOG and USE SCHEMA for the schemas the app reads: what SELECT on a table needs besides itself."""
    from databricks.sdk.service.catalog import PermissionsChange, Privilege

    from close_platform.query.warehouse import READ_TABLES

    w.grants.update("catalog", catalog, changes=[PermissionsChange(principal=principal, add=[Privilege.USE_CATALOG])])
    for schema in sorted({t.key.split(".", 1)[0] for t in READ_TABLES}):
        w.grants.update(
            "schema",
            f"{catalog}.{schema}",
            changes=[PermissionsChange(principal=principal, add=[Privilege.USE_SCHEMA])],
        )


HISTORY_SCHEMAS: Final = ("ledger", "match")
"""The engine's schemas, whose tables' history the writer check reads (Stage 11a, ADR-0024)."""


def grant_history(w: Any, catalog: str, principal: str) -> None:
    """SELECT on the engine's schemas, which ``DESCRIBE HISTORY`` on their tables needs: the writer check reads who
    committed to every engine table, the tables made later included (Stage 11a). The app reads rows only of the tables
    its read path serves."""
    from databricks.sdk.service.catalog import PermissionsChange, Privilege

    change = PermissionsChange(principal=principal, add=[Privilege.USE_SCHEMA, Privilege.SELECT])
    for schema in HISTORY_SCHEMAS:
        w.grants.update("schema", f"{catalog}.{schema}", changes=[change])


def read_path(app_name: str, project: str, catalog: str, *, keep_running: bool = False) -> int:
    """Stage 10c: the app reads the catalog through a SQL warehouse. The cursor key, what the app may read, its
    app.yaml with the warehouse and the key, and a deployment behind /readyz, which checks the warehouse. The app is
    stopped again afterwards unless ``keep_running``."""
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.service.apps import App

    w = WorkspaceClient()
    me = w.current_user.me()
    if not me.user_name:
        raise SystemExit("deploy as a user: the dev target's first admin is the deploying user's email")
    app = w.apps.get(app_name)
    if not app.service_principal_client_id or not any(r.job is not None for r in app.resources or []):
        raise SystemExit(f"{app_name} has no engine yet: run `databricks_dev.py engine` first")
    folder = f"/Workspace/Users/{me.user_name}/{app_name}"
    warehouse = _serverless_warehouse(w)
    _ensure_cursor_secret(w, app_name)
    _grant_use(w, catalog, app.service_principal_client_id)
    grant_history(w, catalog, app.service_principal_client_id)
    _, endpoint, _, _ = _lakebase(w, project)
    staged = _stage(app_name, env="dev", endpoint=endpoint, admin_email=me.user_name, lake_root=f"uc://{catalog}",
                    jobs=APP_JOBS, read_path=True, jobs_identity=me.user_name)  # fmt: skip
    _upload(w, staged, folder)
    kept = [r for r in app.resources or [] if r.sql_warehouse is None and r.secret is None and r.uc_securable is None]
    resources = [*kept, *read_path_resources(app_name, catalog, warehouse.id)]
    w.apps.update(
        app_name, App(name=app_name, description=app.description, resources=resources, **user_authorization())
    )
    print(f"{app_name} reads {catalog} through the SQL warehouse {warehouse.id}; redeploying...", flush=True)
    code = _redeploy(w, app_name, folder)
    if not keep_running:
        w.apps.stop_and_wait(app_name)
        print(f"{app_name} stopped again", flush=True)
    return code


def deploy(app_name: str, project: str) -> int:
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.service.apps import AppDeployment

    w = WorkspaceClient()
    me = w.current_user.me()
    if not me.user_name:
        raise SystemExit("deploy as a user: the dev target's first admin is the deploying user's email")
    folder = f"/Workspace/Users/{me.user_name}/{app_name}"
    existing = next((a for a in w.apps.list() if a.name == app_name), None)
    if existing is not None and any(r.job is not None for r in existing.resources or []):
        raise SystemExit(f"{app_name} runs the engine's jobs: `engine` redeploys it with them (`deploy` is 10a's)")
    branch, endpoint, host, database = _lakebase(w, project)
    found = w.postgres.get_database(database).status
    if found is None or not found.postgres_database:
        raise SystemExit(f"{database} reports no Postgres database name")
    database_name = found.postgres_database
    staged = _stage(app_name, env="dev", endpoint=endpoint, admin_email=me.user_name)
    print(f"uploading {staged.relative_to(REPO)} to the workspace...", flush=True)
    _upload(w, staged, folder)
    app = _ensure_app(w, app_name, branch, database)
    parameters = migrate_parameters(
        endpoint=endpoint, host=host, database=database_name, app_role=app.service_principal_client_id, folder=folder
    )
    job_id = _migration_job(w, app_name, folder, parameters)
    print(f"running the migration job {job_id}...", flush=True)
    result = _run_migration(w, job_id)
    print("migration checks:", json.dumps(result["checks"], indent=2, sort_keys=True), flush=True)
    print("deploying the app (waits for the /readyz health check)...", flush=True)
    deployment = w.apps.deploy_and_wait(app_name, AppDeployment(source_code_path=folder))
    code = status(app_name, deployment=deployment)
    print(f"{app_name} is running and bills by the hour while it does: `databricks_dev.py stop` when you are done")
    return code


def status(app_name: str, deployment: Any | None = None) -> int:
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    app = w.apps.get(app_name)
    if deployment is not None and deployment.status is not None and deployment.status.state is not None:
        print("deployment:", deployment.status.state.value, "-", (deployment.status.message or "")[:300])
    state = app.app_status.state.value if app.app_status and app.app_status.state else None
    compute = app.compute_status.state.value if app.compute_status and app.compute_status.state else None
    print("app:", state, "| compute:", compute)
    print("url:", app.url)
    return 0 if state == "RUNNING" else 1


def _compute(app: Any) -> str | None:
    return app.compute_status.state.value if app.compute_status and app.compute_status.state else None


def _app_state(app: Any) -> str | None:
    return app.app_status.state.value if app.app_status and app.app_status.state else None


def _wait_running(w: Any, app_name: str, timeout_s: float = 600) -> Any:
    """After a start the platform redeploys the active deployment behind its health check: wait for RUNNING."""
    deadline = time.monotonic() + timeout_s
    app = w.apps.get(app_name)
    while _app_state(app) != "RUNNING" and time.monotonic() < deadline:
        time.sleep(10)
        app = w.apps.get(app_name)
    return app


def verify(app_name: str, *, keep_running: bool = False) -> int:
    """Run the migration job again (idempotent: it changes nothing on a migrated database) for its checks, and report
    them with the app's state and its active deployment, as one line for the gate. A stopped app is started for the
    check and stopped again afterwards, unless ``keep_running``."""
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    jobs = [
        j for j in w.jobs.list(name=f"{app_name}-migrate") if j.settings and j.settings.name == f"{app_name}-migrate"
    ]
    if not jobs or jobs[0].job_id is None:
        raise SystemExit(f"no {app_name}-migrate job: deploy first")
    migration = _run_migration(w, jobs[0].job_id)
    checks = migration["checks"]
    checks |= identity_checks(w, w.apps.get(app_name))
    started = _compute(w.apps.get(app_name)) != "ACTIVE"
    if started:
        print(f"starting {app_name} for the check (it is stopped again afterwards)...", flush=True)
        w.apps.start_and_wait(app_name)
    try:
        app = _wait_running(w, app_name)
        state = _app_state(app)
        active = app.active_deployment
        deployed = active.status.state.value if active and active.status and active.status.state else None
        resources = sorted(r.name for r in app.resources or [] if r.postgres is not None)
    finally:
        if started and not keep_running:
            w.apps.stop_and_wait(app_name)
            print(f"{app_name} stopped again", flush=True)
    ok = all(checks.values()) and state == "RUNNING" and deployed == "SUCCEEDED" and resources == ["postgres"]
    report = {"ok": ok, "checks": checks, "app": state, "deployment": deployed, "database_resources": resources,
              "memberships_read": migration.get("memberships_read"),
              "directory": migration.get("directory")}  # fmt: skip  # Stage 13c
    sys.stdout.write(VERIFY_PREFIX + json.dumps(report, sort_keys=True) + "\n")
    return 0 if ok else 1


def identity_checks(w: Any, app: Any) -> dict[str, bool]:
    """Stage 13a: the app has user authorization on, with its default scopes, and the workspace's identity endpoint,
    read as the person running this, answers with their groups as the app reads them. That the proxy forwards a
    signed-in person's token can't be seen from the API. Whether a
    signed-in person's groups were read through the app is the migration job's ``memberships_read``: that needs
    someone to sign in through a browser."""
    from close_app.groups import ME_PATH, GroupsUnavailableError, identity_from

    scopes = set(app.effective_user_api_scopes or app.user_api_scopes or [])
    try:
        found = identity_from(w.api_client.do("GET", ME_PATH), ME_PATH)
        me = w.current_user.me().user_name or ""
        answered = found.user_name.casefold() == me.casefold() and bool(found.groups)
    except GroupsUnavailableError:
        answered = False
    return {
        "user authorization is on, with its default scopes": set(USER_API_SCOPES) <= scopes
        and app.forward_user_access_token is not False,
        "the identity endpoint gives a person's groups as the app reads them": answered,
    }


def start_or_stop(app_name: str, command: str) -> int:
    from databricks.sdk import WorkspaceClient

    w = WorkspaceClient()
    if command == "start":
        w.apps.start_and_wait(app_name)
        app = _wait_running(w, app_name)
    else:
        app = w.apps.stop_and_wait(app_name)
    print(f"{app_name}: app {_app_state(app)}, compute {_compute(app)}")
    return 0


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="databricks_dev.py")
    parser.add_argument(
        "command",
        choices=[
            "deploy", "status", "verify", "start", "stop", "engine", "verify-engine", "redeploy", "read-path",
            "reset-ledger",
        ],
    )  # fmt: skip
    parser.add_argument(
        "--catalog", default="close_dev", help="engine, verify-engine, read-path, reset-ledger: the catalog"
    )
    parser.add_argument("--jobs-only", action="store_true", help="engine: update the engine's code and jobs only")
    parser.add_argument(
        "--keep-data",
        action="store_true",
        help="engine: keep the catalog's tables and sample data (no ddl_apply, datagen)",
    )
    parser.add_argument("--app", default="close-dev")
    parser.add_argument("--project", default="close-dev", help="the Lakebase Autoscaling project")
    parser.add_argument("--keep-running", action="store_true", help="verify, read-path: leave the app running")
    args = parser.parse_args(argv)
    if args.command == "deploy":
        return deploy(args.app, args.project)
    if args.command == "engine":
        return engine(args.app, args.project, args.catalog, jobs_only=args.jobs_only, keep_data=args.keep_data)
    if args.command == "verify-engine":
        return verify_engine(args.app, args.catalog)
    if args.command == "reset-ledger":  # the sample ledger afresh, as `engine` does after a new sample
        from databricks.sdk import WorkspaceClient

        print("the sample ledger afresh:", json.dumps(reset_sample_ledger(WorkspaceClient(), args.app, args.catalog)))
        return 0
    if args.command == "read-path":
        return read_path(args.app, args.project, args.catalog, keep_running=args.keep_running)
    if args.command == "redeploy":  # the folder already uploaded, deployed again (after an interrupted `engine`)
        from databricks.sdk import WorkspaceClient

        w = WorkspaceClient()
        return _redeploy(w, args.app, f"/Workspace/Users/{w.current_user.me().user_name}/{args.app}")
    if args.command in ("start", "stop"):
        return start_or_stop(args.app, args.command)
    return status(args.app) if args.command == "status" else verify(args.app, keep_running=args.keep_running)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
