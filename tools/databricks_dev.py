"""Deploy the app to a Databricks development workspace (Stage 10a, ADR-0021). Bundles and the CLI come with 10d.

    uv run python tools/databricks_dev.py deploy [--app close-dev] [--project close-dev]
    uv run python tools/databricks_dev.py status [--app close-dev]
    uv run python tools/databricks_dev.py verify [--app close-dev] [--keep-running]   (the 10a gate's workspace check)
    uv run python tools/databricks_dev.py start|stop [--app close-dev]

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
import contextlib
import json
import shutil
import sys
import time
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, Final

REPO: Final = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))  # run as a script: make the repository's `tools` package importable

from tools import build_dist  # noqa: E402

RESULT_PREFIX: Final = "CLOSE_SETUP_RESULT "
VERIFY_PREFIX: Final = "CLOSE_DEV_VERIFY "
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


def render_app_yaml(template: str, *, env: str, lakebase_endpoint: str, bootstrap_admin_email: str) -> str:
    return template.format(
        env=yaml_scalar(env),
        lakebase_endpoint=yaml_scalar(lakebase_endpoint),
        bootstrap_admin_email=yaml_scalar(bootstrap_admin_email),
    )


def migrate_parameters(*, endpoint: str, host: str, database: str, app_role: str, folder: str) -> list[str]:
    return [
        "--endpoint", endpoint, "--host", host, "--database", database, "--app-role", app_role,
        "--alembic-ini", f"{folder}/migrations/alembic.ini",
    ]  # fmt: skip


def job_dependencies(paths: Iterable[str | None]) -> list[str]:
    """The migration job's libraries: our wheels only (uv build also leaves a .gitignore in the folder)."""
    return sorted(p for p in paths if p is not None and p.endswith(".whl"))


def setup_result(logs: str | None) -> dict[str, Any] | None:
    lines = [ln for ln in (logs or "").splitlines() if ln.startswith(RESULT_PREFIX)]
    if len(lines) != 1:
        return None
    parsed = json.loads(lines[0][len(RESULT_PREFIX) :])
    return parsed if isinstance(parsed, dict) else None


def _stage(folder_name: str, *, env: str, endpoint: str, admin_email: str) -> Path:
    """The artifact with its app.yaml rendered and the migration entry point added, in dist/stage/<app>."""
    built = build_dist.build_app_databricks()
    staged = REPO / "dist" / "stage" / folder_name
    if staged.exists():
        shutil.rmtree(staged)
    shutil.copytree(built, staged)
    template = (built / "app.yaml").read_text()
    staged.joinpath("app.yaml").write_text(
        render_app_yaml(template, env=env, lakebase_endpoint=endpoint, bootstrap_admin_email=admin_email)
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
            App(name=name, description="month-close-tool (Stage 10a dev)", resources=[resource])
        )
    if not any(r.postgres is not None for r in app.resources or []):
        print(f"attaching the Lakebase database to {name}...", flush=True)
        app = w.apps.update(name, App(name=name, description=app.description, resources=[resource]))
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


def _run_migration(w: Any, job_id: int) -> dict[str, Any]:
    run = w.jobs.run_now_and_wait(job_id)
    task = run.tasks[0]
    output = w.jobs.get_run_output(task.run_id)
    result = setup_result(output.logs)
    state = run.state.result_state.value if run.state and run.state.result_state else None
    if state != "SUCCESS" or result is None or not result.get("ok"):
        message = (output.error or "") + "\n" + (output.error_trace or "")[-3000:] + "\n" + (output.logs or "")[-3000:]
        raise SystemExit(f"the migration job ended {state}; checks: {result}\n{message}")
    return result


def deploy(app_name: str, project: str) -> int:
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.service.apps import AppDeployment

    w = WorkspaceClient()
    me = w.current_user.me()
    if not me.user_name:
        raise SystemExit("deploy as a user: the dev target's first admin is the deploying user's email")
    folder = f"/Workspace/Users/{me.user_name}/{app_name}"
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
    checks = _run_migration(w, jobs[0].job_id)["checks"]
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
    report = {"ok": ok, "checks": checks, "app": state, "deployment": deployed, "database_resources": resources}
    sys.stdout.write(VERIFY_PREFIX + json.dumps(report, sort_keys=True) + "\n")
    return 0 if ok else 1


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
    parser.add_argument("command", choices=["deploy", "status", "verify", "start", "stop"])
    parser.add_argument("--app", default="close-dev")
    parser.add_argument("--project", default="close-dev", help="the Lakebase Autoscaling project")
    parser.add_argument("--keep-running", action="store_true", help="verify: leave a stopped app running afterwards")
    args = parser.parse_args(argv)
    if args.command == "deploy":
        return deploy(args.app, args.project)
    if args.command in ("start", "stop"):
        return start_or_stop(args.app, args.command)
    return status(args.app) if args.command == "status" else verify(args.app, keep_running=args.keep_running)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
