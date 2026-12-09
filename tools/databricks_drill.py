"""Stage 11c's restore drill on a Databricks install (ADR-0026): the system of record restored to a moment on a Lakebase
branch, the engine's Delta tables restored to the same moment as clones, each checked against its source and timed,
and nothing left behind.

    uv run python tools/databricks_drill.py run [--app close-dev] [--project close-dev] [--catalog close_dev]

It runs as the deploying user (``DATABRICKS_HOST`` and a token, as ``databricks_dev.py``), with the app stopped:

1. The audit chain's head and the key tables' counts, read on the install's database by a one-off job
   (``close_app.drill --head``); the restore point is the moment after that.
2. A branch of the project at that moment, with a one-hour TTL (it removes itself if the drill stops) and an
   endpoint of its own.
3. The branch checked by another one-off job (``close_app.drill --verify SEQ:HASH``): the whole chain verified, the
   head's event in it, and the same counts.
4. The branch deleted.
5. Each engine table cloned at its version from that moment into a scratch schema (``SHALLOW CLONE ... VERSION AS
   OF``), its count checked against the source's at that version, and the scratch schema dropped.

The jobs run from a folder of their own (the current tree's app wheels and the drill's entry point), removed at the
end like the branch and the schema, whatever happens. It prints ``CLOSE_DRILL`` and the outcome: what was restored,
the events lost (none, if the head is there), each phase's seconds, and the time to a usable copy against the RTO.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # run as a script: the repository's `tools` package

from tools import build_dist
from tools import databricks_dev as dev

PREFIX: Final = "CLOSE_DRILL "
RESULT_PREFIX: Final = "CLOSE_DRILL_RESULT "  # close_app.drill.RESULT_PREFIX
RPO_TARGET_S: Final = 2 * 3600  # BlackLine's floor (the roadmap's Stage 11)
RTO_TARGET_S: Final = 24 * 3600
BRANCH_TTL_S: Final = 3600
ENDPOINT_CU: Final = 0.5
DRILL_SCRIPT: Final = """\
# Stage 11c drill entry point (tools/databricks_drill.py uploads it; ADR-0026).
import sys

from close_app.drill import main

code = main(sys.argv[1:])
if code:
    raise SystemExit(code)
"""


@dataclass
class Phases:
    """Each phase's seconds, in order."""

    seconds: dict[str, float] = field(default_factory=dict)
    clock: Callable[[], float] = time.monotonic

    @contextlib.contextmanager
    def timed(self, name: str) -> Iterator[None]:
        started = self.clock()
        try:
            yield
        finally:
            self.seconds[name] = round(self.clock() - started, 1)


def drill_result(logs: str | None) -> dict[str, Any] | None:
    found = [ln for ln in (logs or "").splitlines() if ln.startswith(RESULT_PREFIX)]
    if len(found) != 1:
        return None
    parsed = json.loads(found[0][len(RESULT_PREFIX) :])
    return parsed if isinstance(parsed, dict) else None


def run_check(w: Any, folder: str, wheels: Sequence[str], parameters: Sequence[str], label: str) -> dict[str, Any]:
    """One run of ``close_app.drill`` as a one-off serverless job (no job is left defined); its result line."""
    from databricks.sdk.service.compute import Environment
    from databricks.sdk.service.jobs import JobEnvironment, SparkPythonTask, SubmitTask

    run = w.jobs.submit(
        run_name=f"close drill: {label}",
        environments=[
            JobEnvironment(
                environment_key="drill",
                spec=Environment(environment_version=dev.ENVIRONMENT_VERSION, dependencies=list(wheels)),
            )
        ],
        tasks=[
            SubmitTask(
                task_key="drill",
                environment_key="drill",
                spark_python_task=SparkPythonTask(python_file=f"{folder}/drill.py", parameters=list(parameters)),
            )
        ],
    ).result(timeout=timedelta(minutes=30))
    output = w.jobs.get_run_output(run.tasks[0].run_id)
    result = drill_result(output.logs)
    if result is None:
        trace = (output.error or "") + "\n" + (output.error_trace or "")[-2000:]
        raise RuntimeError(f"the drill's {label} check gave no result: {trace}")
    return result


def branch_at(w: Any, project: str, source: str, moment: datetime, branch_id: str) -> Any:
    """A branch of ``source`` as it was at ``moment``, which removes itself after BRANCH_TTL_S."""
    from databricks.sdk.service.postgres import Branch, BranchSpec
    from google.protobuf.duration_pb2 import Duration  # type: ignore[import-untyped]  # the SDK's own types
    from google.protobuf.timestamp_pb2 import Timestamp  # type: ignore[import-untyped]

    at = Timestamp()
    at.FromDatetime(moment.astimezone(UTC).replace(tzinfo=None))  # protobuf takes naive UTC
    spec = BranchSpec(source_branch=source, source_branch_time=at, ttl=Duration(seconds=BRANCH_TTL_S))
    return w.postgres.create_branch(parent=f"projects/{project}", branch=Branch(spec=spec), branch_id=branch_id).wait()


def endpoint_of(w: Any, branch: str) -> tuple[str, str]:
    """The branch's read-write endpoint and its host, created if the branch has none."""
    from databricks.sdk.service.postgres import Endpoint, EndpointSpec, EndpointType
    from google.protobuf.duration_pb2 import Duration

    found = [e for e in w.postgres.list_endpoints(parent=branch) if e.status and e.status.hosts]
    if not found:
        spec = EndpointSpec(
            endpoint_type=EndpointType.ENDPOINT_TYPE_READ_WRITE,
            autoscaling_limit_min_cu=ENDPOINT_CU,
            autoscaling_limit_max_cu=ENDPOINT_CU,
            suspend_timeout_duration=Duration(seconds=300),
        )
        made = w.postgres.create_endpoint(parent=branch, endpoint=Endpoint(spec=spec), endpoint_id="drill").wait()
        found = [made]
    endpoint = found[0]
    return str(endpoint.name), str(endpoint.status.hosts.host)


def version_at(commits: Sequence[Any], moment: datetime) -> int | None:
    """The table's version at ``moment``: its newest commit at or before it (``commits`` newest first)."""
    return next((int(c.version) for c in commits if c.at <= moment), None)


def restore_tables(warehouse: Any, catalog: str, moment: datetime, scratch: str) -> list[dict[str, Any]]:
    """Each engine table cloned at its version from ``moment`` into ``scratch``, and its count checked."""
    from close_contracts.resolver import resolver_for
    from close_contracts.table_schemas import ENGINE_WRITTEN
    from close_platform.query.warehouse import WarehouseHistory

    resolver = resolver_for(f"uc://{catalog}")
    history = WarehouseHistory(warehouse, resolver)
    warehouse.rows(f"CREATE SCHEMA IF NOT EXISTS `{catalog}`.`{scratch}`", {})
    restored: list[dict[str, Any]] = []
    for table in ENGINE_WRITTEN:
        source = resolver.table(table)
        commits = history.newest(table, 1000) or []
        version = version_at(commits, moment)
        if version is None:
            restored.append({"table": table.key, "version": None, "ok": True, "note": "made after the moment"})
            continue
        clone = f"`{catalog}`.`{scratch}`.`{table.schema.value}_{table.name}`"
        # Only a resolver's identifiers, validated names and an integer version are text here.
        warehouse.rows(f"CREATE TABLE {clone} SHALLOW CLONE {source} VERSION AS OF {int(version)}", {})
        cloned = warehouse.rows(f"SELECT count(*) AS n FROM {clone}", {})[0]["n"]  # noqa: S608  # nosec B608
        expected = warehouse.rows(f"SELECT count(*) AS n FROM {source} VERSION AS OF {int(version)}", {})[0]["n"]  # noqa: S608
        restored.append({"table": table.key, "version": version, "rows": cloned, "ok": cloned == expected})
    return restored


def stage_folder(app: str) -> Path:
    """The drill's own folder: the current tree's app wheels and the drill's entry point."""
    built = build_dist.build_app_databricks()
    staged = dev.REPO / "dist" / "stage" / f"{app}-drill"
    if staged.exists():
        for old in sorted(staged.rglob("*"), reverse=True):
            old.unlink() if old.is_file() else old.rmdir()
    (staged / "wheels").mkdir(parents=True)
    (staged / "drill.py").write_text(DRILL_SCRIPT)
    for wheel in (built / "wheels").glob("*.whl"):
        (staged / "wheels" / wheel.name).write_bytes(wheel.read_bytes())
    return staged


@dataclass
class Drill:
    """One drill on one install: ``w`` a workspace client, ``warehouse`` a ``Warehouse`` on its SQL warehouse."""

    w: Any
    warehouse: Any
    app: str
    project: str
    catalog: str
    stage: Callable[[], Path]
    now: Callable[[], datetime] = field(default=lambda: datetime.now(tz=UTC))
    phases: Phases = field(default_factory=Phases)

    def run(self) -> dict[str, Any]:
        from databricks.sdk.errors import NotFound

        stamp = self.now().strftime("%Y%m%d%H%M%S")
        folder = f"/Workspace/Users/{self.w.current_user.me().user_name}/{self.app}-drill-{stamp}"
        scratch = f"drill_{stamp}"
        outcome: dict[str, Any] = {"app": self.app, "project": self.project, "catalog": self.catalog}
        branch: str | None = None
        try:
            with self.phases.timed("stage"):
                dev._upload(self.w, self.stage(), folder)
                wheels = dev.job_dependencies(o.path for o in self.w.workspace.list(f"{folder}/wheels"))
            source, endpoint, host, database = dev._lakebase(self.w, self.project)
            name = str(self.w.postgres.get_database(database).status.postgres_database)
            with self.phases.timed("read the head"):
                target = ["--endpoint", endpoint, "--host", host, "--database", name]
                before = run_check(self.w, folder, wheels, [*target, "--head"], "head")
            moment = self.now()  # the restore point: just after the head was read
            outcome["restore_point"] = moment.isoformat()
            with self.phases.timed("branch"):
                branch = str(branch_at(self.w, self.project, source, moment, f"drill-{stamp}").name)
            with self.phases.timed("endpoint"):
                copy_endpoint, copy_host = endpoint_of(self.w, branch)
            with self.phases.timed("verify the copy"):
                position = f"{before['head']['seq']}:{before['head']['hash']}"
                copy_target = ["--endpoint", copy_endpoint, "--host", copy_host, "--database", name]
                copy = run_check(self.w, folder, wheels, [*copy_target, "--verify", position], "copy")
            outcome["lakebase"] = {
                "head_seq": before["head"]["seq"],
                "chain_ok": copy["chain_ok"],
                "head_found": copy["head_found"],
                "events_lost": 0 if copy["head_found"] else None,
                "counts_match": copy["counts"] == before["counts"],
                "counts": copy["counts"],
            }
            with self.phases.timed("delete the branch"):
                self.w.postgres.delete_branch(name=branch, purge=True).wait()
                branch = None
            with self.phases.timed("restore the lake"):
                tables = restore_tables(self.warehouse, self.catalog, moment, scratch)
            outcome["delta"] = {"tables": len(tables), "ok": all(t["ok"] for t in tables), "restored": tables}
        finally:  # nothing of the drill stays, whatever happened
            left = []
            if branch is not None:
                try:
                    self.w.postgres.delete_branch(name=branch, purge=True).wait()
                except Exception:  # its TTL removes it within the hour; say so
                    left.append(f"branch {branch}")
            try:
                self.warehouse.rows(f"DROP SCHEMA IF EXISTS `{self.catalog}`.`{scratch}` CASCADE", {})
            except Exception:
                left.append(f"schema {self.catalog}.{scratch}")
            with contextlib.suppress(NotFound):
                self.w.workspace.delete(folder, recursive=True)
            outcome["seconds"] = dict(self.phases.seconds)
            outcome["left_behind"] = left
        return judged(outcome, self.phases.seconds)


def judged(outcome: dict[str, Any], seconds: dict[str, float]) -> dict[str, Any]:
    """The drill's verdict: the copy whole and current, the lake's clones right, within the RTO, nothing left."""
    restore_s = round(sum(seconds.get(k, 0.0) for k in ("branch", "endpoint", "verify the copy")), 1)
    base, lake = outcome.get("lakebase", {}), outcome.get("delta", {})
    whole = bool(base.get("chain_ok") and base.get("head_found") and base.get("counts_match"))
    return outcome | {
        "to_a_usable_copy_s": restore_s,
        "rto_target_s": RTO_TARGET_S,
        "rpo_target_s": RPO_TARGET_S,
        "ok": whole and bool(lake.get("ok")) and restore_s < RTO_TARGET_S and not outcome.get("left_behind"),
    }


def drill(app: str, project: str, catalog: str) -> int:
    from databricks.sdk import WorkspaceClient

    from close_platform.query.warehouse import Warehouse

    w = WorkspaceClient()
    found = [wh for wh in w.warehouses.list() if wh.enable_serverless_compute]
    if not found or found[0].id is None:
        raise SystemExit("no serverless SQL warehouse to restore the lake's tables with")
    was_running = found[0].state is not None and found[0].state.value == "RUNNING"
    try:
        warehouse = Warehouse(w, found[0].id, concurrency=2, timeout_s=50)
        outcome = Drill(w, warehouse, app, project, catalog, stage=lambda: stage_folder(app)).run()
    finally:
        if not was_running:  # compute stays off: the drill leaves the warehouse as it found it
            w.warehouses.stop(found[0].id)
    print(PREFIX + json.dumps(outcome, sort_keys=True), flush=True)
    return 0 if outcome["ok"] else 1


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="databricks_drill.py")
    parser.add_argument("command", choices=["run"])
    parser.add_argument("--app", default="close-dev")
    parser.add_argument("--project", default="close-dev", help="the Lakebase project")
    parser.add_argument("--catalog", default="close_dev")
    args = parser.parse_args(argv)
    return drill(args.app, args.project, args.catalog)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
