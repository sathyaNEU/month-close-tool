"""The pure parts of the dev deploy (Stage 10a, ADR-0021): the rendered app.yaml, the migration job's parameters and
result line, and the Databricks artifact's pyproject."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from tools.build_dist import databricks_pyproject
from tools.databricks_dev import RESULT_PREFIX, job_dependencies, migrate_parameters, render_app_yaml, setup_result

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
