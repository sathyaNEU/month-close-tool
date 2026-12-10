"""Install, check and remove a whole month-close install on a Databricks workspace (Stage 10d, ADR-0021).

    uv run python tools/databricks_install.py plan   --install test
    uv run python tools/databricks_install.py apply  --install test --sample-data
    uv run python tools/databricks_install.py apply  --install acme --lakebase-cu 2:8 --app-size LARGE \
        --app-instances 3 --app-setting db_pool_size=20
    uv run python tools/databricks_install.py verify --install test
    uv run python tools/databricks_install.py remove --install test --confirm close-test

An install's objects take their names from it (``close-<name>``, ``close_<name>``), so two installs never share one:

- the catalog ``close_<name>``: the engine's schemas, the ``ops.evidence`` volume, and ``ops.artifacts``, which holds
  the engine's wheels so the jobs can read them;
- the Lakebase project ``close-<name>`` with its database, and the migration job ``close-<name>-migrate``;
- the jobs' service principal ``close-<name>-jobs``, which the engine's jobs run as. It may write the engine's
  schemas, read its wheels, and read Postgres as ``close_ledger_reader`` only. It is an identity of the account:
  ``remove`` takes it out of the workspace, only an account admin can delete it, and a later install reuses it;
- the engine's jobs ``close-<name>-<job>``, and the app ``close-<name>`` with its resources: the database, the jobs
  it starts, the SQL warehouse, the cursor key and the tables it reads;
- the secret scope ``close-<name>``, which holds the cursor key;
- the secret scope ``close-<name>-pii``, which holds the key that tokenizes personal data where it lands (Stage 11d).
  Only the jobs' service principal may read it; the app never can.

``plan`` lists them, each to create or kept, and changes nothing. ``apply`` creates what is missing and brings the
rest up to date; a second ``apply`` changes nothing new. It runs the migration job (which grants the roles) and the
engine's DDL, writes sample data only if asked, deploys the app behind ``/readyz``, and stops it again. ``verify``
runs 10a's, 10b's and 10c's checks against the install. ``remove`` deletes what ``apply`` created, the app first,
after the install's app name is typed again. The installing admin's identity installs; nothing runs as them
afterwards except the migration job, which only an install or an upgrade runs.

How big an install runs is an option of ``plan`` and ``apply`` (Stage 12a): Lakebase's autoscaling range, the app's
size and instance count, and the app's capacity settings. The defaults are the dev workspace's (Lakebase fixed at
1 CU, one app instance of the workspace's default size). ``Sizing`` refuses a size whose app instances could open more
connections than Lakebase accepts at that range.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import build_dist
from tools import databricks_dev as dev

REPO: Final = Path(__file__).resolve().parents[1]
NAME_RE: Final = re.compile(r"^[a-z][a-z0-9]{1,15}$")
ARTIFACTS: Final = "artifacts"  # ops.artifacts: the engine's wheels, readable by the jobs' service principal
SCHEMA_WRITES: Final = ("USE_SCHEMA", "CREATE_TABLE", "SELECT", "MODIFY")  # the jobs' privileges in each schema
PG_VERSION: Final = 17
SUSPEND_AFTER_S: Final = 300  # the endpoint suspends after five idle minutes (compute stays off)
HISTORY_S: Final = 7 * 86400  # Stage 11c: point-in-time restore to any second of the last 7 days
SNAPSHOT_HOUR: Final = 3  # Stage 11c: a daily snapshot at 03:00 UTC...
SNAPSHOT_KEPT_S: Final = 30 * 86400  # ...kept 30 days


# ---------------------------------------------------------------------------------------------- sizing (Stage 12a)

# Lakebase's documented limits: an autoscaling range from 0.5 to 64 CU, at most 16 CU wide. A range's connection limit
# is the table's for the smaller of its top and 8 times its bottom (CU, connections).
LAKEBASE_MIN_CU: Final = 0.5
LAKEBASE_MAX_CU: Final = 64.0
LAKEBASE_MAX_SPREAD_CU: Final = 16.0
LAKEBASE_CONNECTIONS: Final = ((0.5, 105), (1.0, 218), (2.0, 443), (4.0, 894), (8.0, 1795), (16.0, 3597), (24.0, 3993))
OTHER_CONNECTIONS: Final = 20  # the migration job, the engine's ledger reads and an administrator's session
APP_SIZES: Final = ("MEDIUM", "LARGE", "XLARGE")
MAX_APP_INSTANCES: Final = 5  # a workspace's default quota for one app
# The app's settings an install may set, each a field of close_app.settings.Settings (CLOSE_<NAME>), with its type.
TUNABLES: Final[dict[str, type[int] | type[float]]] = {
    "db_pool_size": int,
    "db_max_overflow": int,
    "db_pool_wait_s": float,
    "query_slot_wait_s": float,
    "query_concurrency": int,
    "query_timeout_s": int,
    "worker_threads": int,
    "write_burst": int,
    "writes_per_second": float,
    # Stage 13: how long a person's groups are fresh and may stand, and after how many days without a request a
    # grantee is dormant. A company's policy may want them shorter or longer.
    "groups_ttl_s": float,
    "groups_stale_s": float,
    "leavers_dormant_days": int,
}
MAY_BE_ZERO: Final = frozenset({"write_burst", "writes_per_second"})  # 0 turns the write limit off
APP_POOL: Final = {"db_pool_size": 10, "db_max_overflow": 10}  # the app's own defaults, held to Settings by a test


def shown(path: str) -> str:
    """A workspace path as the logs show it: a user's folder without the user's name, since gate reports quote these
    logs and are committed."""
    return re.sub(r"^/Workspace/Users/[^/]+/", "/Workspace/Users/<the deploying user>/", path)


def identity_windows(settings: dict[str, str]) -> None:
    """Stage 13: the app's own rules for the windows an install may set, checked before anything is made: a person's
    groups are fresh at most as long as they may stand, which is at most a day; a grantee is dormant after 1 to 3,650
    days."""
    from close_app.settings import GROUPS_STANDING_MAX_S

    ttl = float(settings.get("groups_ttl_s", 600))
    stale = float(settings.get("groups_stale_s", GROUPS_STANDING_MAX_S))
    if not ttl <= stale <= GROUPS_STANDING_MAX_S:
        raise ValueError(
            f"groups_ttl_s ({ttl:g}) is at most groups_stale_s ({stale:g}), which is at most "
            f"{GROUPS_STANDING_MAX_S:g}: the database counts a person's groups for a day"
        )
    if not 1 <= int(settings.get("leavers_dormant_days", 45)) <= 3650:
        raise ValueError("leavers_dormant_days is 1 to 3650")


def lakebase_connections(min_cu: float, max_cu: float) -> int:
    """The connection limit of an autoscaling range; a size between two of the table's rows gets the lower one's."""
    size = min(max_cu, 8 * min_cu)
    return max(n for cu, n in LAKEBASE_CONNECTIONS if cu <= size)


@dataclass(frozen=True)
class Sizing:
    """How big an install runs. The defaults are the dev workspace's."""

    lakebase_min_cu: float = 1.0
    lakebase_max_cu: float = 1.0
    app_size: str | None = None  # None: the workspace's default (MEDIUM)
    app_instances: int | None = None  # None: one, as an app without horizontal scaling runs
    settings: tuple[tuple[str, str], ...] = ()  # (name, value) of TUNABLES, in the order given

    def __post_init__(self) -> None:
        low, high = self.lakebase_min_cu, self.lakebase_max_cu
        if not LAKEBASE_MIN_CU <= low <= high <= LAKEBASE_MAX_CU:
            raise ValueError(f"Lakebase's range runs from {LAKEBASE_MIN_CU} to {LAKEBASE_MAX_CU} CU, not {low}:{high}")
        if high - low > LAKEBASE_MAX_SPREAD_CU:
            raise ValueError(f"Lakebase's range is at most {LAKEBASE_MAX_SPREAD_CU:g} CU wide, not {high - low:g}")
        if self.app_size is not None and self.app_size not in APP_SIZES:
            raise ValueError(f"an app's size is one of {', '.join(APP_SIZES)}, not {self.app_size!r}")
        if self.app_instances is not None and not 1 <= self.app_instances <= MAX_APP_INSTANCES:
            raise ValueError(f"an app runs 1 to {MAX_APP_INSTANCES} instances, not {self.app_instances}")
        names = [key for key, _ in self.settings]
        if len(set(names)) != len(names):
            raise ValueError("each app setting is given once")
        for key, value in self.settings:
            kind = TUNABLES.get(key)
            if kind is None:
                raise ValueError(f"{key} is not an app setting an install sets; these are: {', '.join(TUNABLES)}")
            try:
                parsed = kind(value)
            except ValueError:
                raise ValueError(
                    f"{key} is a whole number{'' if kind is int else ' or a decimal'}, not {value!r}"
                ) from None
            if parsed < 0 or (parsed == 0 and key not in MAY_BE_ZERO):
                raise ValueError(f"{key} must be more than 0, not {value!r}")
        identity_windows(dict(self.settings))
        limit = lakebase_connections(low, high) - OTHER_CONNECTIONS
        if self.connections() > limit:
            raise ValueError(
                f"{self.instances()} app instance(s) may open {self.connections()} connections, more than the {limit} "
                f"Lakebase leaves them at {low:g}:{high:g} CU: a larger range, or smaller pools"
            )

    def instances(self) -> int:
        return self.app_instances or 1

    def connections(self) -> int:
        """The most connections the app's instances may open together: each instance's pool and its overflow."""
        given = {**{k: str(v) for k, v in APP_POOL.items()}, **dict(self.settings)}
        return self.instances() * (int(given["db_pool_size"]) + int(given["db_max_overflow"]))

    def line(self) -> str:
        settings = "".join(f", {key}={value}" for key, value in self.settings)
        return (
            f"sizing: Lakebase {self.lakebase_min_cu:g}:{self.lakebase_max_cu:g} CU "
            f"({lakebase_connections(self.lakebase_min_cu, self.lakebase_max_cu)} connections), "
            f"app {self.app_size or 'MEDIUM (the default)'} x {self.instances()} "
            f"({self.connections()} connections at most){settings}"
        )


def parse_sizing(
    lakebase_cu: str | None, app_size: str | None, app_instances: int | None, app_settings: Sequence[str]
) -> Sizing:
    """The command line's sizing: ``--lakebase-cu LOW:HIGH`` (or one size), ``--app-setting NAME=VALUE`` each."""
    low = high = 1.0
    if lakebase_cu is not None:
        parts = lakebase_cu.split(":")
        try:
            low, high = (float(parts[0]), float(parts[-1])) if len(parts) <= 2 else (0.0, -1.0)
        except ValueError:
            raise ValueError(f"--lakebase-cu is LOW:HIGH in CU, such as 2:8, not {lakebase_cu!r}") from None
    settings: list[tuple[str, str]] = []
    for given in app_settings:
        key, sep, value = given.partition("=")
        if not sep:
            raise ValueError(f"--app-setting is NAME=VALUE, not {given!r}")
        settings.append((key.strip(), value.strip()))
    return Sizing(low, high, app_size.upper() if app_size else None, app_instances, tuple(settings))


@dataclass(frozen=True)
class Names:
    """Every name of one install, from the install's own."""

    install: str

    def __post_init__(self) -> None:
        if not NAME_RE.fullmatch(self.install):
            raise ValueError(f"an install's name is 2 to 16 lowercase letters and digits, not {self.install!r}")

    @property
    def app(self) -> str:
        return f"close-{self.install}"

    @property
    def catalog(self) -> str:
        return f"close_{self.install}"

    @property
    def project(self) -> str:
        return f"close-{self.install}"

    @property
    def jobs_principal(self) -> str:
        return f"close-{self.install}-jobs"

    @property
    def scope(self) -> str:
        return self.app

    @property
    def pii_scope(self) -> str:
        return dev.pii_scope(self.app)

    @property
    def migration_job(self) -> str:
        return f"{self.app}-migrate"

    def engine_job(self, key: str) -> str:
        return f"{self.app}-{key.replace('_', '-')}"


@dataclass(frozen=True)
class Item:
    """One object of an install, and whether the workspace has it."""

    kind: str
    name: str
    present: bool

    def line(self) -> str:
        return f"{'keep  ' if self.present else 'create'}  {self.kind:<20} {self.name}"


def _exists(call: Any) -> bool:
    from databricks.sdk.errors import NotFound, ResourceDoesNotExist

    try:
        call()
    except (NotFound, ResourceDoesNotExist):
        return False
    return True


def inventory(w: Any, names: Names) -> list[Item]:
    """What the install consists of, and which of it the workspace has. Reads only."""
    catalog = _exists(lambda: w.catalogs.get(names.catalog))
    schemas = {s.name for s in w.schemas.list(catalog_name=names.catalog)} if catalog else set()
    volumes = (
        {v.name for v in w.volumes.list(catalog_name=names.catalog, schema_name="ops")} if "ops" in schemas else set()
    )
    principal = _principal(w, names.jobs_principal)
    jobs = {j.settings.name for j in w.jobs.list() if j.settings and j.settings.name.startswith(names.app + "-")}
    scopes = {s.name for s in w.secrets.list_scopes()}
    return [
        Item("catalog", names.catalog, catalog),
        *(Item("schema", f"{names.catalog}.{s}", s in schemas) for s in dev.CATALOG_SCHEMAS),
        *(Item("volume", f"{names.catalog}.ops.{v}", v in volumes) for v in ("evidence", ARTIFACTS)),
        Item("lakebase project", names.project, _project_exists(w, names)),
        Item("service principal", names.jobs_principal, principal is not None),
        Item("app", names.app, _exists(lambda: w.apps.get(names.app))),
        Item("job", names.migration_job, names.migration_job in jobs),
        *(Item("job", names.engine_job(j.key), names.engine_job(j.key) in jobs) for j in dev.engine_jobs()),
        Item("secret scope", names.scope, names.scope in scopes),
        Item("secret scope", names.pii_scope, names.pii_scope in scopes),
    ]


def _principal(w: Any, display_name: str) -> Any | None:
    """The service principal of that name, confirmed one by one: the directory's list still shows a principal for a
    while after it is deleted."""
    for listed in w.service_principals.list(filter=f'displayName eq "{display_name}"'):
        if _exists(lambda listed=listed: w.service_principals.get(listed.id)):
            return listed
    return None


def _project_exists(w: Any, names: Names) -> bool:
    """A project that is deleted but not yet purged still answers, with its deletion time; it counts as gone."""
    from databricks.sdk.errors import NotFound

    try:
        project = w.postgres.get_project(f"projects/{names.project}")
    except NotFound:
        return False
    return project.delete_time is None


def plan(w: Any, names: Names, sizing: Sizing | None = None) -> int:
    for item in inventory(w, names):
        print(item.line(), flush=True)
    print((sizing or Sizing()).line(), flush=True)
    return 0


# ---------------------------------------------------------------------------------------------- apply


def _ensure_project(w: Any, names: Names, sizing: Sizing) -> tuple[str, str, str, str]:
    """The install's Lakebase project, created with its default branch, endpoint and database; its endpoint suspends
    when idle and autoscales in the sizing's range. Returns the branch, the endpoint's name and host, and the
    database's resource name."""
    from databricks.sdk.service.postgres import Project, ProjectDefaultEndpointSettings, ProjectSpec
    from google.protobuf.duration_pb2 import Duration  # type: ignore[import-untyped]  # the SDK's own duration type

    if not _project_exists(w, names):
        print(f"creating the Lakebase project {names.project} (a few minutes)...", flush=True)
        spec = ProjectSpec(
            display_name=f"month-close-tool {names.install}",
            pg_version=PG_VERSION,
            default_endpoint_settings=ProjectDefaultEndpointSettings(
                autoscaling_limit_min_cu=sizing.lakebase_min_cu,
                autoscaling_limit_max_cu=sizing.lakebase_max_cu,
                suspend_timeout_duration=Duration(seconds=SUSPEND_AFTER_S),
            ),
            history_retention_duration=Duration(seconds=HISTORY_S),
        )
        w.postgres.create_project(Project(spec=spec), names.project).wait()
    found = dev._lakebase(w, names.project)
    ensure_backups(w, f"projects/{names.project}", found[0])
    ensure_lakebase_range(w, found[1], sizing)
    return found


def ensure_lakebase_range(w: Any, endpoint: str, sizing: Sizing) -> bool:
    """Stage 12a: the read-write endpoint autoscales in the sizing's range; an install made with another range is
    brought to it. True when it changed."""
    from databricks.sdk.common.types.fieldmask import FieldMask
    from databricks.sdk.service.postgres import Endpoint, EndpointSpec, EndpointType

    status = w.postgres.get_endpoint(endpoint).status
    wanted = (sizing.lakebase_min_cu, sizing.lakebase_max_cu)
    if status is not None and (status.autoscaling_limit_min_cu, status.autoscaling_limit_max_cu) == wanted:
        return False
    print(f"Lakebase autoscales from {wanted[0]:g} to {wanted[1]:g} CU...", flush=True)
    spec = EndpointSpec(  # the mask updates the range alone
        EndpointType.ENDPOINT_TYPE_READ_WRITE, autoscaling_limit_min_cu=wanted[0], autoscaling_limit_max_cu=wanted[1]
    )
    mask = FieldMask(field_mask=["spec.autoscaling_limit_min_cu", "spec.autoscaling_limit_max_cu"])  # type: ignore[no-untyped-call]
    w.postgres.update_endpoint(endpoint, Endpoint(name=endpoint, spec=spec), update_mask=mask).wait()
    return True


BACKUPS_PREFIX: Final = "CLOSE_BACKUPS "


def backups_of(w: Any, project: str, branch: str) -> dict[str, Any]:
    """What the install keeps to restore from: the project's history window and the branch's snapshot cadences."""
    spec = w.postgres.get_project(project).spec
    kept = spec.history_retention_duration if spec is not None else None
    schedule = w.postgres.get_snapshot_schedule(f"{branch}/snapshot-schedule").schedule or []
    return {
        "history_s": kept.seconds if kept is not None else None,
        "snapshots": [c.as_dict() for c in schedule],
    }


def ensure_backups(w: Any, project: str, branch: str) -> None:
    """Stage 11c (ADR-0026): the project keeps HISTORY_S of history to restore any second of, and its default branch
    takes a daily snapshot kept SNAPSHOT_KEPT_S. Each is set if it differs; a workspace that refuses one is said so,
    and the install goes on (``verify`` reports what is kept)."""
    from databricks.sdk.common.types.fieldmask import FieldMask
    from databricks.sdk.errors.base import DatabricksError
    from databricks.sdk.service.postgres import DailySchedule, Project, ProjectSpec, ScheduleCadence, SnapshotSchedule
    from google.protobuf.duration_pb2 import Duration

    now = backups_of(w, project, branch)
    kept_for = Duration(seconds=SNAPSHOT_KEPT_S)
    daily = ScheduleCadence(retention=kept_for, daily_schedule=DailySchedule(hour=SNAPSHOT_HOUR))
    try:
        if now["history_s"] != HISTORY_S:
            print(f"keeping {HISTORY_S // 86400} days of Lakebase history to restore from...", flush=True)
            spec = ProjectSpec(history_retention_duration=Duration(seconds=HISTORY_S))
            mask = FieldMask(field_mask=["spec.history_retention_duration"])  # type: ignore[no-untyped-call]
            w.postgres.update_project(project, Project(spec=spec), update_mask=mask).wait()
    except DatabricksError as refused:
        print(f"WARNING: the workspace keeps its own history window ({refused})", flush=True)
    try:
        if now["snapshots"] != [daily.as_dict()]:
            print(
                f"a daily snapshot at {SNAPSHOT_HOUR:02d}:00 UTC, kept {SNAPSHOT_KEPT_S // 86400} days...", flush=True
            )
            name = f"{branch}/snapshot-schedule"
            mask = FieldMask(field_mask=["schedule"])  # type: ignore[no-untyped-call]
            w.postgres.update_snapshot_schedule(name, SnapshotSchedule(name=name, schedule=[daily]), mask).wait()
    except DatabricksError as refused:
        print(f"WARNING: the workspace takes no snapshot schedule ({refused})", flush=True)


def expected_backups() -> dict[str, Any]:
    """What ``ensure_backups`` asks for, as ``backups_of`` reads it back."""
    from databricks.sdk.service.postgres import DailySchedule, ScheduleCadence
    from google.protobuf.duration_pb2 import Duration

    daily = ScheduleCadence(
        retention=Duration(seconds=SNAPSHOT_KEPT_S), daily_schedule=DailySchedule(hour=SNAPSHOT_HOUR)
    )
    return {"history_s": HISTORY_S, "snapshots": [daily.as_dict()]}


WORKSPACE_ACCESS: Final = "workspace-access"  # what a job's identity needs; no cluster creation, no SQL access


def _ensure_principal(w: Any, names: Names) -> str:
    """The jobs' service principal, with workspace access as its only entitlement (a job's identity needs it); its
    application id."""
    from databricks.sdk.service.iam import ComplexValue, Patch, PatchOp, PatchSchema

    found = _principal(w, names.jobs_principal)
    if found is None:
        print(f"creating the jobs' service principal {names.jobs_principal}...", flush=True)
        found = w.service_principals.create(
            display_name=names.jobs_principal, active=True, entitlements=[ComplexValue(value=WORKSPACE_ACCESS)]
        )
    elif WORKSPACE_ACCESS not in {e.value for e in found.entitlements or []}:
        w.service_principals.patch(
            found.id,
            operations=[Patch(op=PatchOp.ADD, path="entitlements", value=[{"value": WORKSPACE_ACCESS}])],
            schemas=[PatchSchema.URN_IETF_PARAMS_SCIM_API_MESSAGES_2_0_PATCH_OP],
        )
    return str(found.application_id)


RUN_AS_ROLE: Final = "roles/servicePrincipal.user"


def _allow_run_as(w: Any, application_id: str, user_name: str) -> None:
    """Let the installing user make jobs run as the service principal: Databricks requires its servicePrincipal.user
    role of whoever creates or updates such a job. The rule set is the principal's own, kept by the account."""
    from databricks.sdk.service.iam import GrantRule, RuleSetUpdateRequest

    name = f"accounts/{w.config.account_id}/servicePrincipals/{application_id}/ruleSets/default"
    current = w.account_access_control_proxy.get_rule_set(name=name, etag="")
    rules = list(current.grant_rules or [])
    member = f"users/{user_name}"
    holders = {p for r in rules if r.role == RUN_AS_ROLE for p in r.principals or []}
    if member in holders:
        return
    rules = [r for r in rules if r.role != RUN_AS_ROLE] + [
        GrantRule(role=RUN_AS_ROLE, principals=sorted({*holders, member}))
    ]
    w.account_access_control_proxy.update_rule_set(
        name=name, rule_set=RuleSetUpdateRequest(name=name, etag=current.etag, grant_rules=rules)
    )


RUN_AS_WAIT_S: Final = 900  # a new run-as role took over three minutes to reach the Jobs service in the dev workspace


def _upsert_run_as(w: Any, settings: Any, *, wait_s: float = RUN_AS_WAIT_S, pause_s: float = 20) -> int:
    """Create or update a job that runs as the install's service principal, waiting while the installer's new run-as
    role reaches the Jobs service (it refuses the job until then)."""
    from databricks.sdk.errors import PermissionDenied

    deadline = time.monotonic() + wait_s
    while True:
        try:
            return dev._upsert_job(w, settings)
        except PermissionDenied as exc:
            if "servicePrincipal.user" not in str(exc) or time.monotonic() > deadline:
                raise
            print("waiting for the run-as role to reach the Jobs service...", flush=True)
            time.sleep(pause_s)


def _ensure_postgres_role(w: Any, branch: str, application_id: str) -> None:
    """The service principal's Lakebase role, which logs in with its own OAuth tokens. The migration job then makes
    it a member of close_ledger_reader, and of nothing else."""
    from databricks.sdk.service.postgres import Role, RoleAuthMethod, RoleIdentityType, RoleRoleSpec

    have = {r.status.postgres_role for r in w.postgres.list_roles(parent=branch) if r.status}
    if application_id not in have:
        spec = RoleRoleSpec(
            postgres_role=application_id,
            identity_type=RoleIdentityType.SERVICE_PRINCIPAL,
            auth_method=RoleAuthMethod.LAKEBASE_OAUTH_V1,
        )
        w.postgres.create_role(parent=branch, role=Role(spec=spec)).wait()


def _grant_jobs(w: Any, names: Names, application_id: str) -> None:
    """The jobs' privileges: write the engine's schemas, read the wheels, read and write evidence, and use (mint
    tokens for) the Lakebase project. Nothing on the catalog beyond USE CATALOG."""
    from databricks.sdk.service.catalog import PermissionsChange, Privilege
    from databricks.sdk.service.iam import AccessControlRequest, PermissionLevel

    def grant(kind: str, full_name: str, *privileges: str) -> None:
        change = PermissionsChange(principal=application_id, add=[Privilege(p) for p in privileges])
        w.grants.update(kind, full_name, changes=[change])

    grant("catalog", names.catalog, "USE_CATALOG")
    for schema in dev.CATALOG_SCHEMAS:
        grant("schema", f"{names.catalog}.{schema}", *SCHEMA_WRITES)
    grant("volume", f"{names.catalog}.ops.{ARTIFACTS}", "READ_VOLUME")
    grant("volume", f"{names.catalog}.ops.evidence", "READ_VOLUME", "WRITE_VOLUME")
    w.permissions.update(
        "database-projects",
        names.project,
        access_control_list=[
            AccessControlRequest(service_principal_name=application_id, permission_level=PermissionLevel.CAN_USE)
        ],
    )


def _grant_checker(w: Any, names: Names, user_name: str) -> None:
    """The installing user may read the install's reference data (rates, calendars, entities), which ``verify``
    compares with the app's lookups, and the engine's tables' history, which ``verify`` holds to the writer check
    (Stage 11a: ``DESCRIBE HISTORY`` needs SELECT). Not the landing data: the jobs own those tables."""
    from databricks.sdk.service.catalog import PermissionsChange, Privilege

    change = PermissionsChange(principal=user_name, add=[Privilege.SELECT])
    w.grants.update("schema", f"{names.catalog}.ref", changes=[change])
    dev.grant_history(w, names.catalog, user_name)


def _upload_wheels(w: Any, names: Names, built: Path) -> list[str]:
    """The engine's wheels in the artifacts volume, where the jobs' service principal can read them."""
    target = f"/Volumes/{names.catalog}/ops/{ARTIFACTS}/engine"
    paths = []
    for wheel in sorted((built / "wheels").glob("*.whl")):
        with wheel.open("rb") as handle:
            w.files.upload(f"{target}/{wheel.name}", handle, overwrite=True)
        paths.append(f"{target}/{wheel.name}")
    return paths


def _ensure_jobs_identity(w: Any, names: Names, branch: str, user_name: str) -> str:
    """The jobs' service principal with its run-as role for the installer, its Lakebase role and its grants, and
    the installer's read of the reference data; the principal's application id."""
    principal = _ensure_principal(w, names)
    _allow_run_as(w, principal, user_name)
    _ensure_postgres_role(w, branch, principal)
    _grant_jobs(w, names, principal)
    _grant_checker(w, names, user_name)
    return principal


def apply(
    w: Any, names: Names, *, sample_data: bool = False, keep_running: bool = False, sizing: Sizing | None = None
) -> int:
    """Create what the install lacks and bring the rest up to date (see the module notes)."""
    from databricks.sdk.service.catalog import VolumeType

    me = w.current_user.me()
    if not me.user_name:
        raise SystemExit("install as a user: the install's first admin is the installing user's email")
    folder = f"/Workspace/Users/{me.user_name}/{names.app}"
    dev._ensure_catalog(w, names.catalog)
    if ARTIFACTS not in {v.name for v in w.volumes.list(catalog_name=names.catalog, schema_name="ops")}:
        w.volumes.create(catalog_name=names.catalog, schema_name="ops", name=ARTIFACTS, volume_type=VolumeType.MANAGED)
    sizing = sizing or Sizing()
    print(sizing.line(), flush=True)
    branch, endpoint, host, database = _ensure_project(w, names, sizing)
    found = w.postgres.get_database(database).status
    if found is None or not found.postgres_database:
        raise SystemExit(f"{database} reports no Postgres database name")
    database_name = str(found.postgres_database)
    principal = _ensure_jobs_identity(w, names, branch, me.user_name)
    app = dev._ensure_app(w, names.app, branch, database)
    if not app.service_principal_client_id:
        raise SystemExit(f"{names.app} has no service principal yet")
    staged = dev._stage(names.app, env="dev", endpoint=endpoint, admin_email=me.user_name,
                        lake_root=f"uc://{names.catalog}", jobs=dev.APP_JOBS, read_path=True,
                        jobs_identity=principal, settings=sizing.settings)  # fmt: skip
    print(f"uploading the app to {shown(folder)}...", flush=True)
    dev._upload(w, staged, folder)
    parameters = dev.migrate_parameters(
        endpoint=endpoint, host=host, database=database_name, app_role=app.service_principal_client_id,
        folder=folder, reader_roles=[principal],
    )  # fmt: skip
    migration = dev._migration_job(w, names.app, folder, parameters)
    print("migration:", json.dumps(dev._run_migration(w, migration)["checks"], sort_keys=True), flush=True)
    built = build_dist.build_engine_databricks()
    wheels = _upload_wheels(w, names, built)
    pins = json.loads((built / "dependencies.json").read_text())
    overrides = {"root_uri": f"uc://{names.catalog}", "lakebase_endpoint": endpoint, "lakebase_host": host,
                 "lakebase_database": database_name, "pii_scope": names.pii_scope}  # fmt: skip
    if dev.ensure_pii_key(w, names.pii_scope, readers=[principal]):  # before any job could land data
        print(f"made the personal-data key in {names.pii_scope}: the jobs may read it, the app may not", flush=True)
    ids = {
        job.key: _upsert_run_as(
            w, dev.serverless_job(job, prefix=names.app, wheels=[*wheels, *pins], overrides=overrides, run_as=principal)
        )
        for job in dev.engine_jobs()
    }
    clock = int(time.time())
    steps: list[tuple[str, str, dict[str, str]]] = [("ddl_apply", "ddl:lake", {})]
    if sample_data:  # never in a customer's install: generated data (rule 14)
        steps.append(("datagen", "datagen:lake", {"profile": "tiny", "seed": "11"}))
    for key, lease, extra in steps:
        print(f"running {key}...", flush=True)
        outcome = dev._run_job(w, ids[key], dev.run_parameters(lease, clock, **extra))
        if outcome["state"] != "SUCCESS":
            raise SystemExit(f"{key} ended {outcome['state']}: {outcome.get('error')}")
    warehouse = dev._serverless_warehouse(w)
    dev._ensure_cursor_secret(w, names.scope)
    dev._grant_use(w, names.catalog, app.service_principal_client_id)
    dev.grant_history(w, names.catalog, app.service_principal_client_id)
    _update_app(w, names, app=app, ids=ids, warehouse_id=warehouse.id, sizing=sizing)
    code = dev._redeploy(w, names.app, folder)
    if not keep_running:
        w.apps.stop_and_wait(names.app)
        print(f"{names.app} stopped again", flush=True)
    return code


def _update_app(w: Any, names: Names, *, app: Any, ids: dict[str, int], warehouse_id: str, sizing: Sizing) -> None:
    """The app's resources (its database, the jobs it starts and the read path's) and its size."""
    from databricks.sdk.service.apps import App, AppResource, AppResourceJob, AppResourceJobJobPermission, ComputeSize

    resources = dev.within_the_apps_limit(
        [
            *(r for r in app.resources or [] if r.postgres is not None),
            *(
                AppResource(
                    name=dev.job_resource(key),
                    description=f"the {key} job",
                    job=AppResourceJob(id=str(ids[key]), permission=AppResourceJobJobPermission.CAN_MANAGE_RUN),
                )
                for key in dev.APP_JOBS
            ),
            *dev.read_path_resources(names.scope, names.catalog, warehouse_id),
        ]
    )
    w.apps.update(  # no size or instances: this update refuses them (a change of the Apps API, December 2026)
        names.app, App(name=names.app, description=app.description, resources=resources, **dev.user_authorization())
    )
    changes = compute_changes(app, app_compute(app, sizing, ComputeSize))
    if changes:  # the app's update operation sets them, and only when they change
        described = ", ".join(f"{key} {getattr(value, 'value', value)}" for key, value in sorted(changes.items()))
        print(f"resizing the app {names.app}: {described}...", flush=True)
        w.apps.create_update_and_wait(names.app, ",".join(sorted(changes)), app=App(name=names.app, **changes))


def compute_changes(app: Any, wanted: dict[str, Any]) -> dict[str, Any]:
    """Of the size and instance count ``wanted``, those the app doesn't have yet; both instance bounds when either
    changes, as the update operation takes them together."""
    changed = {key: value for key, value in wanted.items() if getattr(app, key, None) != value}
    bounds = ("compute_min_instances", "compute_max_instances")
    if any(key in changed for key in bounds):
        changed |= {key: wanted[key] for key in bounds if key in wanted}
    return changed


def app_compute(app: Any, sizing: Sizing, sizes: Any) -> dict[str, Any]:
    """The app's size and instance count: the sizing's, or what the app has when the sizing leaves them to the
    workspace, so an apply without sizing changes neither."""
    size = sizes(sizing.app_size) if sizing.app_size else app.compute_size
    if sizing.app_instances is not None:
        low = high = sizing.app_instances
    else:
        low, high = app.compute_min_instances, app.compute_max_instances
    found = {"compute_size": size, "compute_min_instances": low, "compute_max_instances": high}
    return {key: value for key, value in found.items() if value is not None}


# ---------------------------------------------------------------------------------------------- verify and remove


PII_PREFIX: Final = "CLOSE_PII "


def pii_guard(w: Any, names: Names, jobs: str | None, app: str | None) -> dict[str, bool]:
    """Stage 11d: the personal-data key is in its own scope, the jobs' service principal may read it, the app's may
    not, and the vault is there."""
    from close_engine.pii_key import KEY_NAME

    acls = {a.principal: (a.permission.value if a.permission else None) for a in w.secrets.list_acls(names.pii_scope)}
    return {
        "key": KEY_NAME in {s.key for s in w.secrets.list_secrets(names.pii_scope)},
        "jobs_read": jobs is not None and acls.get(jobs) == "READ",
        "app_cannot": app is not None and app not in acls,
        "vault": bool(w.tables.exists(f"{names.catalog}.pii.vault").table_exists),
    }


PERSONAL_DATA: Final = ("landing.orders", "pii.vault")  # what the read path's vault check reads (Stage 11d)


def _personal_data_read(w: Any, names: Names, user_name: str, *, allow: bool) -> None:
    """Give the checking user read of the tables the vault check reads, or take it back. The installer grants them
    no personal data (ADR-0027); ``verify --check-personal-data`` does for its one check, on an install with sample
    data, and takes it back afterwards."""
    from databricks.sdk.service.catalog import PermissionsChange, Privilege

    def change(*privileges: Any) -> list[Any]:
        key = "add" if allow else "remove"
        return [PermissionsChange(principal=user_name, **{key: list(privileges)})]

    for table in PERSONAL_DATA:
        schema = table.split(".", 1)[0]
        w.grants.update("schema", f"{names.catalog}.{schema}", changes=change(Privilege.USE_SCHEMA))
        w.grants.update("table", f"{names.catalog}.{table}", changes=change(Privilege.SELECT))


def verify(w: Any, names: Names, *, personal_data: bool = False) -> int:
    """10a's, 10b's and 10c's checks against the install, and that its jobs run as its service principal. With
    ``personal_data`` (an install with sample data), also that a landed token is revealed through the warehouse: the
    checking user may read the two tables that takes while the check runs, and no longer."""
    principal = _principal(w, names.jobs_principal)
    run_as = {
        j.settings.name: (j.settings.run_as.service_principal_name if j.settings.run_as else None)
        for j in (w.jobs.get(j.job_id) for j in w.jobs.list() if j.settings and j.settings.name.startswith(names.app))
        if j.settings and j.settings.name != names.migration_job
    }
    as_principal = bool(run_as) and principal is not None and set(run_as.values()) == {principal.application_id}
    print(f"the engine's {len(run_as)} jobs run as {names.jobs_principal}: {as_principal}", flush=True)
    branch = w.postgres.get_project(f"projects/{names.project}").status.default_branch
    kept = backups_of(w, f"projects/{names.project}", branch)
    backed_up = kept == expected_backups()
    print(BACKUPS_PREFIX + json.dumps(kept | {"ok": backed_up}, sort_keys=True), flush=True)
    guard = pii_guard(w, names, principal.application_id if principal else None,
                      w.apps.get(names.app).service_principal_client_id)  # fmt: skip
    print(PII_PREFIX + json.dumps(guard | {"ok": all(guard.values())}, sort_keys=True), flush=True)
    user_name = w.current_user.me().user_name
    codes = [dev.verify(names.app), dev.verify_engine(names.app, names.catalog)]
    if personal_data:
        _personal_data_read(w, names, user_name, allow=True)
    try:
        codes.append(
            subprocess.run(
                [sys.executable, "-m", "pytest", "libs/platform/tests/test_workspace_read_path.py", "-q", "-rP",
                 "-p", "no:cacheprovider"],  # -rP: the writer check's counts, for the gate
                cwd=REPO,
                env={**os.environ, "CLOSE_WORKSPACE_CHECK": "1", "CLOSE_CATALOG": names.catalog,
                     "CLOSE_APP_NAME": names.app,
                     "CLOSE_JOBS_IDENTITY": principal.application_id if principal and principal.application_id else "",
                     "CLOSE_PERSONAL_DATA_CHECK": "1" if personal_data else "0"},
                check=False,
            ).returncode
        )  # fmt: skip
    finally:
        if personal_data:
            _personal_data_read(w, names, user_name, allow=False)
    return 0 if as_principal and backed_up and all(guard.values()) and not any(codes) else 1


def remove(w: Any, names: Names, *, confirm: str) -> int:
    """Delete everything the install consists of, the app first. ``confirm`` must be the install's app name."""
    from databricks.sdk.errors import NotFound

    if confirm != names.app:
        raise SystemExit(f"type the install's app name to remove it: --confirm {names.app}")
    me = w.current_user.me()
    folder = f"/Workspace/Users/{me.user_name}/{names.app}"

    def gone(what: str, call: Any) -> None:
        try:
            call()
            print(f"removed {what}", flush=True)
        except NotFound:
            print(f"{what}: already gone", flush=True)

    gone(f"the app {names.app}", lambda: w.apps.delete(names.app))
    for job in [j for j in w.jobs.list() if j.settings and j.settings.name.startswith(names.app + "-")]:
        gone(f"the job {job.settings.name}", lambda job=job: w.jobs.delete(job.job_id))
    gone(f"the secret scope {names.scope}", lambda: w.secrets.delete_scope(names.scope))
    gone(f"the secret scope {names.pii_scope}", lambda: w.secrets.delete_scope(names.pii_scope))
    gone(f"the catalog {names.catalog}", lambda: w.catalogs.delete(names.catalog, force=True))
    gone(  # purged, not kept for undeleting: the name is free again at once, as removing the catalog frees its own
        f"the Lakebase project {names.project}",
        lambda: w.postgres.delete_project(f"projects/{names.project}", purge=True).wait(),
    )
    principal = _principal(w, names.jobs_principal)
    if principal is not None:  # the workspace lets it go; the identity is the account's (ADR-0021)
        gone(f"the service principal {names.jobs_principal} from the workspace",
             lambda: w.service_principals.delete(principal.id))  # fmt: skip
        print(f"{names.jobs_principal} stays an identity of the account: an account admin can delete it, and a "
              "later install reuses it", flush=True)  # fmt: skip
    gone(f"the folder {shown(folder)}", lambda: w.workspace.delete(folder, recursive=True))
    left = [i for i in inventory(w, names) if i.present and i.kind != "service principal"]
    for item in left:
        print(f"still there: {item.kind} {item.name}", flush=True)
    return 1 if left else 0


def main(argv: list[str]) -> int:
    from databricks.sdk import WorkspaceClient

    parser = argparse.ArgumentParser(prog="databricks_install.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["plan", "apply", "verify", "remove"])
    parser.add_argument("--install", required=True, help="the install's name: close-<name>, close_<name>")
    parser.add_argument("--sample-data", action="store_true", help="apply: write the tiny sample profile (not real)")
    parser.add_argument("--keep-running", action="store_true", help="apply: leave the app running afterwards")
    parser.add_argument(
        "--check-personal-data",
        action="store_true",
        help="verify, on an install with sample data: also reveal a landed token through the warehouse (the checking "
        "user reads the landing orders and the vault for that check only)",
    )
    parser.add_argument("--confirm", default="", help="remove: the install's app name, typed again")
    sizing = parser.add_argument_group("sizing (plan and apply; Stage 12a)")
    sizing.add_argument("--lakebase-cu", help="Lakebase's autoscaling range in CU, LOW:HIGH (default 1:1)")
    sizing.add_argument("--app-size", choices=[s.lower() for s in APP_SIZES], help="the app's compute size")
    sizing.add_argument("--app-instances", type=int, help=f"how many app instances run, 1 to {MAX_APP_INSTANCES}")
    sizing.add_argument(
        "--app-setting", action="append", default=[], metavar="NAME=VALUE", help=f"one of: {', '.join(TUNABLES)}"
    )
    args = parser.parse_args(argv)
    names = Names(args.install)
    try:
        size = parse_sizing(args.lakebase_cu, args.app_size, args.app_instances, args.app_setting)
    except ValueError as refused:
        parser.error(str(refused))
    w = WorkspaceClient()
    if args.command == "plan":
        return plan(w, names, size)
    if args.command == "apply":
        return apply(w, names, sample_data=args.sample_data, keep_running=args.keep_running, sizing=size)
    if args.command == "verify":
        return verify(w, names, personal_data=args.check_personal_data)
    return remove(w, names, confirm=args.confirm)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
