"""The restore drill (Stage 11c, ADR-0026), against a stand-in workspace: the branch at the moment after the head was
read, with a TTL so it removes itself; the branch's endpoint; each engine table cloned at its version from that moment
and counted; and nothing left behind, whatever happens. The drill on the dev workspace runs it for real."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from close_contracts.table_schemas import ENGINE_WRITTEN
from tools import databricks_drill as drill

MOMENT = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)
HEAD = {"seq": 41, "hash": "ab" * 32}
COUNTS = {"journals": 3, "audit_events": 41}


def _endpoint(name: str, host: str) -> Any:
    return SimpleNamespace(name=name, status=SimpleNamespace(hosts=SimpleNamespace(host=host)))


class Op:
    def __init__(self, value: Any = None, error: Exception | None = None) -> None:
        self.value, self.error = value, error

    def wait(self) -> Any:
        if self.error is not None:
            raise self.error
        return self.value

    def result(self, timeout: timedelta | None = None) -> Any:
        return self.wait()


class Postgres:
    def __init__(self, *, branch_endpoints: int = 1) -> None:
        self.made: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.branch_endpoints = branch_endpoints

    def get_project(self, name: str) -> Any:
        return SimpleNamespace(status=SimpleNamespace(default_branch=f"{name}/branches/production"))

    def list_endpoints(self, parent: str) -> Iterator[Any]:
        if parent.endswith("/production"):
            yield _endpoint(f"{parent}/endpoints/primary", "prod.db")
        for _ in range(self.branch_endpoints if not parent.endswith("/production") else 0):
            yield _endpoint(f"{parent}/endpoints/primary", "copy.db")

    def list_databases(self, parent: str) -> Iterator[Any]:
        yield SimpleNamespace(name=f"{parent}/databases/main")

    def get_database(self, name: str) -> Any:
        return SimpleNamespace(status=SimpleNamespace(postgres_database="databricks_postgres"))

    def create_branch(self, *, parent: str, branch: Any, branch_id: str) -> Op:
        self.made.append({"parent": parent, "branch": branch, "branch_id": branch_id})
        return Op(SimpleNamespace(name=f"{parent}/branches/{branch_id}"))

    def create_endpoint(self, *, parent: str, endpoint: Any, endpoint_id: str) -> Op:
        self.made.append({"endpoint": endpoint, "parent": parent})
        return Op(_endpoint(f"{parent}/endpoints/{endpoint_id}", "new.db"))

    def delete_branch(self, *, name: str, purge: bool) -> Op:
        assert purge
        self.deleted.append(name)
        return Op()


class Jobs:
    """One-off runs of close_app.drill: the head on the source, the copy's verdict on the branch."""

    def __init__(self, *, copy: dict[str, Any] | None = None, fail_on: str | None = None) -> None:
        self.copy = copy if copy is not None else {"ok": True, "chain_ok": True, "head_found": True, "counts": COUNTS}
        self.fail_on = fail_on
        self.runs: list[list[str]] = []

    def submit(self, *, run_name: str, environments: Any, tasks: Any) -> Op:
        parameters = tasks[0].spark_python_task.parameters
        self.runs.append(parameters)
        if self.fail_on and self.fail_on in run_name:
            return Op(error=RuntimeError(f"{run_name} failed"))
        return Op(SimpleNamespace(tasks=[SimpleNamespace(run_id=len(self.runs))]))

    def get_run_output(self, run_id: int) -> Any:
        parameters = self.runs[run_id - 1]
        result = {"ok": True, "head": HEAD, "counts": COUNTS} if "--head" in parameters else self.copy
        return SimpleNamespace(logs=f"noise\n{drill.RESULT_PREFIX}{json.dumps(result)}\n", error=None, error_trace=None)


class Workspace:
    def __init__(self) -> None:
        self.deleted: list[str] = []
        self.uploaded: list[str] = []

    def delete(self, path: str, recursive: bool = False) -> None:
        self.deleted.append(path)

    def mkdirs(self, path: str) -> None:
        pass

    def upload(self, path: str, content: bytes, **_: Any) -> None:
        self.uploaded.append(path)

    def list(self, path: str) -> list[Any]:
        return [SimpleNamespace(path=f"{path}/close_app-0.11.0-py3-none-any.whl")]


class Warehouse:
    """DESCRIBE HISTORY with a version before the moment and one after; counts that match unless told otherwise."""

    def __init__(self, *, mismatch: str | None = None) -> None:
        self.statements: list[str] = []
        self.mismatch = mismatch

    def rows(self, text: str, params: dict[str, Any], **_: Any) -> list[dict[str, Any]]:
        self.statements.append(text)
        if text.startswith("DESCRIBE HISTORY"):
            if "timing_classifications" in text:  # made after the moment
                return [{"version": 0, "timestamp": MOMENT + timedelta(minutes=5), "operation": "CREATE TABLE"}]
            return [
                {"version": 7, "timestamp": MOMENT + timedelta(minutes=1), "operation": "MERGE"},
                {"version": 6, "timestamp": MOMENT - timedelta(minutes=1), "operation": "MERGE"},
                {"version": 0, "timestamp": MOMENT - timedelta(days=1), "operation": "CREATE TABLE"},
            ]
        if text.startswith("SELECT count(*)"):
            wrong = self.mismatch is not None and self.mismatch in text and "VERSION AS OF" in text
            return [{"n": 6 if wrong else 5}]
        return []


def client(postgres: Postgres, jobs: Jobs, workspace: Workspace) -> Any:
    return SimpleNamespace(
        postgres=postgres, jobs=jobs, workspace=workspace,
        current_user=SimpleNamespace(me=lambda: SimpleNamespace(user_name="deployer@example.com")),
    )  # fmt: skip


def run(tmp_path: Path, w: Any, warehouse: Warehouse) -> dict[str, Any]:
    clock = iter([MOMENT - timedelta(seconds=1), MOMENT])
    staged = tmp_path / "staged"
    (staged / "wheels").mkdir(parents=True, exist_ok=True)
    (staged / "drill.py").write_text(drill.DRILL_SCRIPT)
    one = drill.Drill(
        w, warehouse, "close-dev", "close-dev", "close_dev", stage=lambda: staged, now=lambda: next(clock)
    )
    return one.run()


def test_a_branch_is_made_at_the_moment_and_removes_itself_within_the_hour() -> None:
    postgres = Postgres()
    made = drill.branch_at(client(postgres, Jobs(), Workspace()), "close-dev", "projects/close-dev/branches/production",
                           MOMENT, "drill-x")  # fmt: skip
    (call,) = postgres.made
    spec = call["branch"].spec
    assert (call["parent"], call["branch_id"], spec.source_branch) == (
        "projects/close-dev", "drill-x", "projects/close-dev/branches/production"
    )  # fmt: skip
    assert spec.source_branch_time.ToDatetime() == MOMENT.replace(tzinfo=None)  # protobuf's naive UTC
    assert spec.ttl.seconds == drill.BRANCH_TTL_S == 3600
    assert made.name == "projects/close-dev/branches/drill-x"


def test_a_branch_keeps_the_endpoint_it_was_made_with_or_gets_one() -> None:
    kept = Postgres(branch_endpoints=1)
    assert drill.endpoint_of(client(kept, Jobs(), Workspace()), "projects/p/branches/b") == (
        "projects/p/branches/b/endpoints/primary", "copy.db"
    )  # fmt: skip
    assert kept.made == []
    bare = Postgres(branch_endpoints=0)
    assert drill.endpoint_of(client(bare, Jobs(), Workspace()), "projects/p/branches/b")[1] == "new.db"
    (made,) = bare.made
    assert (made["endpoint"].spec.autoscaling_limit_max_cu, made["endpoint"].spec.suspend_timeout_duration.seconds) == (
        drill.ENDPOINT_CU, 300
    )  # fmt: skip


def test_each_engine_table_is_cloned_at_its_version_from_the_moment_and_counted() -> None:
    warehouse = Warehouse(mismatch="journal_lines")
    tables = drill.restore_tables(warehouse, "close_dev", MOMENT, "drill_x")
    assert len(tables) == len(ENGINE_WRITTEN) == 14
    by = {t["table"]: t for t in tables}
    assert by["ledger.subledger_lines"] == {"table": "ledger.subledger_lines", "version": 6, "rows": 5, "ok": True}
    assert by["ledger.journal_lines"]["ok"] is False  # its clone's count differs from its source's
    assert by["match.timing_classifications"]["version"] is None  # made after the moment: nothing to restore
    clones = [s for s in warehouse.statements if "SHALLOW CLONE" in s]
    assert len(clones) == 13
    assert all(s.endswith("VERSION AS OF 6") for s in clones)
    assert warehouse.statements[0] == "CREATE SCHEMA IF NOT EXISTS `close_dev`.`drill_x`"


def test_a_drill_restores_checks_and_leaves_nothing_behind(tmp_path: Path) -> None:
    postgres, jobs, workspace, warehouse = Postgres(), Jobs(), Workspace(), Warehouse()
    outcome = run(tmp_path, client(postgres, jobs, workspace), warehouse)
    assert outcome["ok"] is True, outcome
    assert outcome["restore_point"] == MOMENT.isoformat()  # just after the head was read
    assert outcome["lakebase"]["events_lost"] == 0
    assert outcome["lakebase"]["counts_match"] is True
    assert (outcome["delta"]["tables"], outcome["delta"]["ok"], outcome["left_behind"]) == (14, True, [])
    head_run, copy_run = jobs.runs
    assert head_run[-1] == "--head"
    assert head_run[1] == "projects/close-dev/branches/production/endpoints/primary"
    assert copy_run[-2:] == ["--verify", f"41:{'ab' * 32}"]
    assert copy_run[1].startswith("projects/close-dev/branches/drill-")  # the copy, not the source
    assert postgres.deleted == ["projects/close-dev/branches/drill-20261209145959"]
    assert warehouse.statements[-1] == "DROP SCHEMA IF EXISTS `close_dev`.`drill_20261209145959` CASCADE"
    assert workspace.deleted[-1] == "/Workspace/Users/deployer@example.com/close-dev-drill-20261209145959"
    assert set(outcome["seconds"]) >= {"stage", "read the head", "branch", "endpoint", "verify the copy"}


def test_a_drill_that_fails_halfway_still_deletes_its_branch_its_schema_and_its_folder(tmp_path: Path) -> None:
    postgres, jobs, workspace, warehouse = Postgres(), Jobs(fail_on="copy"), Workspace(), Warehouse()
    with pytest.raises(RuntimeError, match="copy failed"):
        run(tmp_path, client(postgres, jobs, workspace), warehouse)
    assert postgres.deleted == ["projects/close-dev/branches/drill-20261209145959"]
    assert warehouse.statements[-1].startswith("DROP SCHEMA IF EXISTS")
    assert workspace.deleted == [
        "/Workspace/Users/deployer@example.com/close-dev-drill-20261209145959",  # replaced by the upload
        "/Workspace/Users/deployer@example.com/close-dev-drill-20261209145959",  # and removed at the end
    ]


def test_a_copy_without_the_head_or_with_other_counts_fails_the_drill(tmp_path: Path) -> None:
    lost = {"ok": False, "chain_ok": True, "head_found": False, "counts": COUNTS}
    assert run(tmp_path, client(Postgres(), Jobs(copy=lost), Workspace()), Warehouse())["ok"] is False
    other = {"ok": True, "chain_ok": True, "head_found": True, "counts": {**COUNTS, "journals": 2}}
    outcome = run(tmp_path, client(Postgres(), Jobs(copy=other), Workspace()), Warehouse())
    assert (outcome["ok"], outcome["lakebase"]["counts_match"]) == (False, False)


def test_the_drill_runs_as_a_script() -> None:
    """The gate runs ``python tools/databricks_drill.py run``: as a script, so the repository's ``tools`` package must
    be importable without the test runner's path."""
    import subprocess
    import sys
    from pathlib import Path

    tool = Path(__file__).resolve().parents[1] / "databricks_drill.py"
    done = subprocess.run([sys.executable, str(tool), "--help"], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    assert "run" in done.stdout
