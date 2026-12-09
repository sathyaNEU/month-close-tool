"""The pure parts of the dev deploy (Stage 10a, ADR-0021): the rendered app.yaml, the migration job's parameters and
result line, and the Databricks artifact's pyproject."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import yaml

from tools.build_dist import databricks_pyproject
from tools.databricks_dev import (
    APP_JOBS,
    CURSOR_RESOURCE,
    JOB_RESULT_PREFIX,
    RESULT_PREFIX,
    WAREHOUSE_RESOURCE,
    engine_jobs,
    job_dependencies,
    job_result,
    migrate_parameters,
    read_path_resources,
    render_app_yaml,
    run_parameters,
    serverless_job,
    setup_result,
    table_resource,
)

TEMPLATE = Path(__file__).resolve().parents[2] / "services" / "app" / "app.databricks.yaml"
ENDPOINT = "projects/close-dev/branches/production/endpoints/primary"


def test_the_app_yaml_renders_every_value_quoted() -> None:
    rendered = render_app_yaml(
        TEMPLATE.read_text(), env="dev", lakebase_endpoint=ENDPOINT, bootstrap_admin_email='a"b@example.com'
    )
    assert f"value: {json.dumps(ENDPOINT)}" in rendered
    assert r'value: "a\"b@example.com"' in rendered  # a quote can't end the scalar early
    assert "health_check:" in rendered
    assert "path: /readyz" in rendered
    assert "{" not in rendered.replace('["python", "-m", "close_app"]', "")


def test_the_migration_job_gets_its_endpoint_role_and_migrations() -> None:
    parameters = migrate_parameters(
        endpoint=ENDPOINT, host="ep-x.database.us-west-2.cloud.databricks.com", database="databricks_postgres",
        app_role="6b215d2b-f099-4bdb-900a-60837201ecec", folder="/Workspace/Users/u@example.com/close-dev",
    )  # fmt: skip
    assert parameters[parameters.index("--app-role") + 1] == "6b215d2b-f099-4bdb-900a-60837201ecec"
    assert parameters[-1] == "/Workspace/Users/u@example.com/close-dev/migrations/alembic.ini"


def test_the_setup_result_is_one_line_or_nothing() -> None:
    line = RESULT_PREFIX + json.dumps({"checks": {"a": True}, "ok": True})
    assert setup_result(f"noise\n{line}\nmore") == {"checks": {"a": True}, "ok": True}
    assert setup_result(None) is None
    assert setup_result(f"{line}\n{line}") is None  # ambiguous


def test_the_databricks_pyproject_pins_everything_and_sources_our_wheels(tmp_path: Path) -> None:
    requirements = (
        "alembic==1.20.0 \\\n    --hash=sha256:aa\n"
        "cffi==2.1.1 ; platform_python_implementation != 'PyPy' \\\n    --hash=sha256:bb\n"
    )
    wheels = [tmp_path / "close_app-0.1.0-py3-none-any.whl", tmp_path / "close_platform-0.1.0-py3-none-any.whl"]
    project = tomllib.loads(databricks_pyproject(requirements, wheels))
    assert project["project"]["requires-python"] == "==3.12.*"
    assert project["project"]["dependencies"] == [
        "alembic==1.20.0",
        "cffi==2.1.1 ; platform_python_implementation != 'PyPy'",
        "close-app",
        "close-platform",
    ]
    assert project["tool"]["uv"]["sources"]["close-app"] == {"path": "wheels/close_app-0.1.0-py3-none-any.whl"}
    assert project["tool"]["uv"]["package"] is False


def test_the_migration_job_installs_our_wheels_and_nothing_else() -> None:
    folder = "/Workspace/Users/u@example.com/close-dev/wheels"
    listed = [f"{folder}/close_platform-0.1.0-py3-none-any.whl", f"{folder}/.gitignore", None,
              f"{folder}/close_app-0.1.0-py3-none-any.whl"]  # fmt: skip
    assert job_dependencies(listed) == [
        f"{folder}/close_app-0.1.0-py3-none-any.whl",
        f"{folder}/close_platform-0.1.0-py3-none-any.whl",
    ]


def test_every_engine_job_becomes_a_serverless_wheel_job_without_retries() -> None:
    jobs = {j.key: j for j in engine_jobs()}
    assert {"smoke", "ddl_apply", "datagen", "post_journals", "journal_ref", "supporting_ref"} <= set(jobs)
    wheels = ["/Workspace/Users/me/close-dev/engine/close_engine-0.1.0-py3-none-any.whl"]
    overrides = {"root_uri": "uc://close_dev", "lakebase_endpoint": "projects/p/branches/b/endpoints/e", "rows": "9"}
    for key, job in jobs.items():
        settings = serverless_job(job, prefix="close-dev", wheels=wheels, overrides=overrides)
        assert settings.name == f"close-dev-{key.replace('_', '-')}"
        [environment] = settings.environments
        assert (environment.spec.environment_version, environment.spec.dependencies) == ("6", wheels)
        [task] = settings.tasks
        assert (task.environment_key, task.max_retries) == ("engine", 0)
        assert (task.python_wheel_task.package_name, task.python_wheel_task.entry_point) == ("close_engine",
                                                                                            "close-job")  # fmt: skip
        assert task.python_wheel_task.parameters == list(job.task.parameters)  # {{job.parameters.x}} stay references
        assert task.python_wheel_task.parameters[0] == key  # close-job dispatches on the job's kind
        defaults = {p.name: p.default for p in settings.parameters}
        assert defaults["root_uri"] == "uc://close_dev"  # every job takes the catalog root
        assert "lakebase_endpoint" not in defaults or defaults["lakebase_endpoint"] == overrides["lakebase_endpoint"]
    reader_jobs = {k for k, j in jobs.items() if "lakebase_endpoint" in j.defaults()}
    assert reader_jobs == {"journal_ref", "post_journals"}  # the jobs that read Postgres take the Lakebase target


def test_the_app_yaml_gives_the_app_its_lake_root_and_job_ids_from_its_resources() -> None:
    plain = render_app_yaml(TEMPLATE.read_text(), env="dev", lakebase_endpoint=ENDPOINT, bootstrap_admin_email="a@b")
    assert "CLOSE_JOB_ID" not in plain  # 10a: an app without jobs
    rendered = render_app_yaml(
        TEMPLATE.read_text(), env="dev", lakebase_endpoint=ENDPOINT, bootstrap_admin_email="a@b",
        lake_root="uc://close_dev", jobs=APP_JOBS,
    )  # fmt: skip
    assert '  - name: CLOSE_LAKE_ROOT\n    value: "uc://close_dev"\n' in rendered
    assert '  - name: CLOSE_JOB_ID_JOURNAL_REF\n    valueFrom: "job-journal-ref"\n' in rendered
    assert rendered.count("valueFrom:") == len(APP_JOBS) == 5  # Stage 11d: the erase job
    assert '  - name: CLOSE_JOB_ID_PII_ERASE\n    valueFrom: "job-pii-erase"\n' in rendered
    assert "{" not in rendered.replace('["python", "-m", "close_app"]', "")


def test_the_migration_job_grants_the_jobs_identity_the_reader_role() -> None:
    parameters = migrate_parameters(
        endpoint=ENDPOINT, host="h", database="d", app_role="sp", folder="/f", reader_roles=["deployer@example.com"]
    )
    assert parameters[parameters.index("--reader-role") + 1] == "deployer@example.com"
    assert not any("journaling" in p for p in parameters)  # the engine check opens its run itself, at run time


def test_a_check_runs_on_its_own_lease_and_reads_one_result_line() -> None:
    params = run_parameters("verify:smoke", 1_765_000_000, rows="100")
    assert (params["lease_resource"], params["fencing_token"], params["rows"]) == ("verify:smoke", "1765000000", "100")
    assert len(params["run_id"]) == 32
    assert params["requested_at"].endswith("+00:00")
    assert job_result(f"noise\n{JOB_RESULT_PREFIX}{json.dumps({'ok': True})}\n") == {"ok": True}
    assert job_result("no result") is None


def test_the_app_reads_through_its_warehouse_with_its_cursor_key_from_their_resources() -> None:
    """Stage 10c: two more entries from resources, and the template stays YAML of its own."""
    rendered = render_app_yaml(
        TEMPLATE.read_text(), env="dev", lakebase_endpoint=ENDPOINT, bootstrap_admin_email="a@b",
        lake_root="uc://close_dev", jobs=APP_JOBS, read_path=True,
    )  # fmt: skip
    env = {e["name"]: e for e in yaml.safe_load(rendered)["env"]}
    assert env["CLOSE_SQL_WAREHOUSE_ID"] == {"name": "CLOSE_SQL_WAREHOUSE_ID", "valueFrom": WAREHOUSE_RESOURCE}
    assert env["CLOSE_CURSOR_SECRET"] == {"name": "CLOSE_CURSOR_SECRET", "valueFrom": CURSOR_RESOURCE}
    assert "value" not in env["CLOSE_CURSOR_SECRET"]  # the key is never in the file
    assert yaml.safe_load(TEMPLATE.read_text())["command"] == ["python", "-m", "close_app"]


def test_the_app_knows_who_the_jobs_commit_as_for_the_writer_check() -> None:
    """Stage 11a: the jobs' identity is a plain value (an application id or a user name, no secret), after the rest."""
    rendered = render_app_yaml(
        TEMPLATE.read_text(), env="dev", lakebase_endpoint=ENDPOINT, bootstrap_admin_email="a@b",
        lake_root="uc://close_dev", jobs=APP_JOBS, read_path=True, jobs_identity="0b8a2f3c-app-id",
    )  # fmt: skip
    env = {e["name"]: e for e in yaml.safe_load(rendered)["env"]}
    assert env["CLOSE_JOBS_IDENTITY"] == {"name": "CLOSE_JOBS_IDENTITY", "value": "0b8a2f3c-app-id"}
    assert list(env)[-1] == "CLOSE_JOBS_IDENTITY"
    plain = render_app_yaml(TEMPLATE.read_text(), env="dev", lakebase_endpoint=ENDPOINT, bootstrap_admin_email="a@b")
    assert "CLOSE_JOBS_IDENTITY" not in plain  # no jobs, nothing to check


def test_the_app_may_use_its_warehouse_read_its_key_and_select_the_tables_it_serves_and_nothing_else() -> None:
    from close_platform.query.warehouse import READ_TABLES

    resources = read_path_resources("close-dev", "close_dev", "abc123")
    by_name = {r.name: r for r in resources}
    assert by_name[WAREHOUSE_RESOURCE].sql_warehouse.id == "abc123"
    assert by_name[WAREHOUSE_RESOURCE].sql_warehouse.permission.value == "CAN_USE"
    secret = by_name[CURSOR_RESOURCE].secret
    assert (secret.scope, secret.key, secret.permission.value) == ("close-dev", "cursor-secret", "READ")
    tables = [r.uc_securable for r in resources if r.uc_securable is not None]
    assert sorted(t.securable_full_name for t in tables) == sorted(f"close_dev.{t.key}" for t in READ_TABLES)
    assert {(t.securable_type.value, t.permission.value) for t in tables} == {("TABLE", "SELECT")}  # never MODIFY
    assert "close_dev.ref.fx_rates" in {t.securable_full_name for t in tables}
    assert table_resource(READ_TABLES[0]).startswith("table-")
    assert len(by_name) == len(resources)  # every resource name is its own
