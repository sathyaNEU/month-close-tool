"""The installer's names, plan, grants and removal guard (Stage 10d), against a stand-in workspace. The dev
workspace's clean install (``close-test``) holds the rest to the real thing."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from databricks.sdk.errors import NotFound

from tools import databricks_dev as dev
from tools.databricks_install import (
    RUN_AS_ROLE,
    SCHEMA_WRITES,
    Item,
    Names,
    _allow_run_as,
    _grant_checker,
    _grant_jobs,
    _personal_data_read,
    _upsert_run_as,
    backups_of,
    inventory,
    pii_guard,
    remove,
)


class Recorder:
    """Records every call; ``answers`` gives a method's return value, or raises it when it is an exception."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        def call(*args: Any, **kwargs: Any) -> Any:
            self.calls.append((name, args, kwargs))
            found = self.answers.get(name)
            if isinstance(found, Exception):
                raise found
            return found(*args, **kwargs) if callable(found) else found

        return call


def workspace(*, empty: bool) -> SimpleNamespace:
    names = Names("test")
    missing = NotFound("no such thing")
    jobs = [] if empty else [
        SimpleNamespace(job_id=i, settings=SimpleNamespace(name=n))
        for i, n in enumerate([names.migration_job, *(names.engine_job(j.key) for j in dev.engine_jobs())])
    ]  # fmt: skip
    return SimpleNamespace(
        catalogs=Recorder(get=missing if empty else {}),
        schemas=Recorder(list=lambda **_: [] if empty else [SimpleNamespace(name=s) for s in dev.CATALOG_SCHEMAS]),
        volumes=Recorder(
            list=lambda **_: [] if empty else [SimpleNamespace(name=v) for v in ("evidence", "artifacts")]
        ),
        postgres=Recorder(get_project=missing if empty else SimpleNamespace(delete_time=None)),
        service_principals=Recorder(
            list=lambda **_: [] if empty else [SimpleNamespace(application_id="sp-1", id=7)],
            get=missing if empty else {},
        ),
        apps=Recorder(get=missing if empty else {}),
        jobs=Recorder(list=lambda: jobs),
        secrets=Recorder(
            list_scopes=lambda: [] if empty else [SimpleNamespace(name=n) for n in (names.scope, names.pii_scope)]
        ),
    )


def test_every_name_of_an_install_comes_from_its_own() -> None:
    names = Names("test")
    assert (names.app, names.catalog, names.project) == ("close-test", "close_test", "close-test")
    assert (names.jobs_principal, names.scope, names.migration_job) == (
        "close-test-jobs",
        "close-test",
        "close-test-migrate",
    )
    assert names.engine_job("journal_ref") == "close-test-journal-ref"
    assert names.pii_scope == "close-test-pii"  # Stage 11d: not the app's scope, which the app reads
    for bad in ("Test", "t", "close-test", "a" * 17, "1test", "te_st"):
        with pytest.raises(ValueError, match="lowercase letters and digits"):
            Names(bad)


def test_the_plan_lists_every_object_of_an_install_and_what_the_workspace_has() -> None:
    names = Names("test")
    fresh = inventory(workspace(empty=True), names)
    assert all(not item.present for item in fresh)
    kinds = [item.kind for item in fresh]
    assert kinds.count("schema") == len(dev.CATALOG_SCHEMAS)
    assert kinds.count("job") == 1 + len(dev.engine_jobs())  # the migration job and the engine's
    assert {"catalog", "volume", "lakebase project", "service principal", "app", "secret scope"} <= set(kinds)
    installed = inventory(workspace(empty=False), names)
    assert all(item.present for item in installed)
    assert Item("app", "close-test", False).line() == "create  app                  close-test"
    assert Item("app", "close-test", True).line().startswith("keep  ")


def test_the_jobs_may_write_the_engines_schemas_read_their_wheels_and_use_the_database_and_nothing_more() -> None:
    w = SimpleNamespace(grants=Recorder(), permissions=Recorder())
    _grant_jobs(w, Names("test"), "sp-1")
    grants = {
        (args[0], args[1]): sorted(p.value for c in kw["changes"] for p in c.add) for _, args, kw in w.grants.calls
    }
    assert grants[("catalog", "close_test")] == ["USE_CATALOG"]  # no CREATE SCHEMA, no ownership
    for schema in dev.CATALOG_SCHEMAS:
        assert grants[("schema", f"close_test.{schema}")] == sorted(SCHEMA_WRITES)
    assert grants[("volume", "close_test.ops.artifacts")] == ["READ_VOLUME"]
    assert grants[("volume", "close_test.ops.evidence")] == ["READ_VOLUME", "WRITE_VOLUME"]
    assert {c.principal for _, _, kw in w.grants.calls for c in kw["changes"]} == {"sp-1"}
    ((_, args, kw),) = w.permissions.calls
    assert args == ("database-projects", "close-test")
    assert [(a.service_principal_name, a.permission_level.value) for a in kw["access_control_list"]] == [
        ("sp-1", "CAN_USE")
    ]


def test_the_writer_check_may_read_the_engines_history_and_the_installer_the_reference_data_too() -> None:
    """Stage 11a: SELECT on the engine's schemas (which DESCRIBE HISTORY needs) for the app and the installer, who
    holds the install to the writer check; nothing to write, and nothing of the landing data."""
    w = SimpleNamespace(grants=Recorder())
    dev.grant_history(w, "close_test", "app-sp")
    _grant_checker(w, Names("test"), "installer@example.com")
    grants = {
        (args[1], c.principal): sorted(p.value for p in c.add) for _, args, kw in w.grants.calls for c in kw["changes"]
    }
    assert grants == {
        ("close_test.ledger", "app-sp"): ["SELECT", "USE_SCHEMA"],
        ("close_test.match", "app-sp"): ["SELECT", "USE_SCHEMA"],
        ("close_test.ref", "installer@example.com"): ["SELECT"],
        ("close_test.ledger", "installer@example.com"): ["SELECT", "USE_SCHEMA"],
        ("close_test.match", "installer@example.com"): ["SELECT", "USE_SCHEMA"],
    }
    assert {args[0] for _, args, _ in w.grants.calls} == {"schema"}


def test_removing_an_install_needs_its_name_typed_again() -> None:
    with pytest.raises(SystemExit, match="--confirm close-test"):
        remove(workspace(empty=False), Names("test"), confirm="close-dev")


def test_the_engines_jobs_run_as_the_installs_service_principal() -> None:
    job = next(j for j in dev.engine_jobs() if j.key == "journal_ref")
    settings = dev.serverless_job(job, prefix="close-test", wheels=[], overrides={}, run_as="sp-1")
    assert settings.run_as.service_principal_name == "sp-1"
    assert dev.serverless_job(job, prefix="close-dev", wheels=[], overrides={}).run_as is None  # dev: the creator


def test_the_installer_may_set_its_jobs_run_as_and_the_principals_other_holders_stay() -> None:
    from databricks.sdk.service.iam import GrantRule

    others = [GrantRule(role="roles/servicePrincipal.manager", principals=["users/owner@example.com"]),
              GrantRule(role=RUN_AS_ROLE, principals=["groups/ops"])]  # fmt: skip
    proxy = Recorder(get_rule_set=SimpleNamespace(grant_rules=others, etag="e-1"))
    w = SimpleNamespace(config=SimpleNamespace(account_id="acct"), account_access_control_proxy=proxy)
    _allow_run_as(w, "sp-1", "admin@example.com")
    name = "accounts/acct/servicePrincipals/sp-1/ruleSets/default"
    (_, _, update) = proxy.calls[-1]
    assert update["name"] == name
    assert update["rule_set"].etag == "e-1"  # the update applies to the rule set as read
    rules = {r.role: r.principals for r in update["rule_set"].grant_rules}
    assert rules == {"roles/servicePrincipal.manager": ["users/owner@example.com"],
                     RUN_AS_ROLE: ["groups/ops", "users/admin@example.com"]}  # fmt: skip
    held = Recorder(
        get_rule_set=SimpleNamespace(
            grant_rules=[GrantRule(role=RUN_AS_ROLE, principals=["users/admin@example.com"])], etag="e-2"
        )
    )
    _allow_run_as(
        SimpleNamespace(config=SimpleNamespace(account_id="acct"), account_access_control_proxy=held),
        "sp-1",
        "admin@example.com",
    )
    assert [c[0] for c in held.calls] == ["get_rule_set"]  # already held: nothing written


def test_a_job_waits_for_the_run_as_role_to_reach_the_jobs_service_and_nothing_else() -> None:
    from databricks.sdk.errors import PermissionDenied

    refusal = PermissionDenied("The user creating or updating the job must have 'servicePrincipal.user' role")
    answers = [refusal, refusal, 42]

    def create(**_: Any) -> Any:
        found = answers.pop(0)
        if isinstance(found, Exception):
            raise found
        return SimpleNamespace(job_id=found)

    w = SimpleNamespace(jobs=Recorder(list=lambda **_: [], create=create))
    settings = SimpleNamespace(name="close-test-smoke", as_shallow_dict=lambda: {"name": "close-test-smoke"})
    assert _upsert_run_as(w, settings, wait_s=5, pause_s=0) == 42
    other = SimpleNamespace(jobs=Recorder(list=lambda **_: [], create=PermissionDenied("no CAN_MANAGE")))
    with pytest.raises(PermissionDenied, match="CAN_MANAGE"):  # any other refusal at once
        _upsert_run_as(other, settings, wait_s=5, pause_s=0)


def test_a_deleted_project_and_a_listed_but_deleted_principal_count_as_gone() -> None:
    w = workspace(empty=False)
    w.postgres = Recorder(get_project=SimpleNamespace(delete_time="2026-12-09T12:24:00Z"))  # deleted, not purged
    w.service_principals = Recorder(list=lambda **_: [SimpleNamespace(id=7)], get=NotFound("deleted"))  # list lags
    found = {item.kind: item.present for item in inventory(w, Names("test"))}
    assert found["lakebase project"] is False
    assert found["service principal"] is False


class _Backups:
    """A Lakebase project's history window and its branch's snapshot schedule, as the workspace keeps them."""

    def __init__(self, history_s: int | None, snapshots: list[Any], refuse_history: bool = False) -> None:
        from google.protobuf.duration_pb2 import Duration  # type: ignore[import-untyped]  # the SDK's own type

        self.spec = SimpleNamespace(history_retention_duration=Duration(seconds=history_s) if history_s else None)
        self.snapshots, self.refuse_history = snapshots, refuse_history
        self.calls: list[str] = []

    def get_project(self, name: str) -> Any:
        return SimpleNamespace(spec=self.spec)

    def get_snapshot_schedule(self, name: str) -> Any:
        return SimpleNamespace(schedule=self.snapshots)

    def update_project(self, name: str, project: Any, update_mask: Any) -> Any:
        from databricks.sdk.errors import InvalidParameterValue

        if self.refuse_history:
            raise InvalidParameterValue("history retention is limited on this plan")
        self.calls.append(f"history {project.spec.history_retention_duration.seconds} ({update_mask.ToJsonString()})")
        self.spec = project.spec
        return SimpleNamespace(wait=lambda: None)

    def update_snapshot_schedule(self, name: str, schedule: Any, update_mask: Any) -> Any:
        self.calls.append(f"snapshots {name} ({update_mask.ToJsonString()})")
        self.snapshots = schedule.schedule
        return SimpleNamespace(wait=lambda: None)


def test_an_install_keeps_a_week_of_history_and_a_month_of_daily_snapshots(capsys: pytest.CaptureFixture[str]) -> None:
    """Stage 11c: what a restore can reach back to, set on install and read back by verify; a workspace that refuses
    one is said so, and the install goes on."""
    from tools.databricks_install import ensure_backups, expected_backups

    branch = "projects/close-test/branches/production"
    fresh = _Backups(None, [])
    w = SimpleNamespace(postgres=fresh)
    ensure_backups(w, "projects/close-test", branch)
    assert fresh.calls == [
        "history 604800 (spec.history_retention_duration)",
        f"snapshots {branch}/snapshot-schedule (schedule)",
    ]
    assert backups_of(w, "projects/close-test", branch) == expected_backups()
    (cadence,) = expected_backups()["snapshots"]
    assert (cadence["retention"], cadence["daily_schedule"]) == ("2592000s", {"hour": 3})  # 30 days, at 03:00 UTC
    ensure_backups(w, "projects/close-test", branch)  # already so: nothing to change
    assert len(fresh.calls) == 2
    limited = _Backups(86400, [], refuse_history=True)
    ensure_backups(SimpleNamespace(postgres=limited), "projects/close-test", branch)
    assert limited.calls == [f"snapshots {branch}/snapshot-schedule (schedule)"]
    assert "WARNING: the workspace keeps its own history window" in capsys.readouterr().out
    assert backups_of(SimpleNamespace(postgres=limited), "projects/close-test", branch) != expected_backups()


def _secrets(scopes: list[str], keys: list[str], acls: dict[str, str]) -> Recorder:
    from databricks.sdk.service.workspace import AclPermission

    return Recorder(
        list_scopes=lambda: [SimpleNamespace(name=n) for n in scopes],
        list_secrets=lambda _scope: [SimpleNamespace(key=k) for k in keys],
        list_acls=lambda _scope: [SimpleNamespace(principal=p, permission=AclPermission(v)) for p, v in acls.items()],
    )


def test_the_personal_data_key_is_made_once_in_its_own_scope_for_the_jobs_to_read(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Stage 11d: 32 random bytes, base64, put once and never changed; READ for the jobs' service principal."""
    import base64

    w = SimpleNamespace(secrets=_secrets([], [], {}))
    assert dev.ensure_pii_key(w, "close-test-pii", readers=["sp-1"]) is True
    calls = {name: (args, kw) for name, args, kw in w.secrets.calls}
    assert calls["create_scope"] == ((), {"scope": "close-test-pii"})
    (scope, key), put = calls["put_secret"]
    value = base64.b64decode(put["string_value"], validate=True)
    assert (scope, key, len(value)) == ("close-test-pii", "pii-key", 32)
    assert [(a[0], a[1], a[2].value) for n, a, _ in w.secrets.calls if n == "put_acl"] == [
        ("close-test-pii", "sp-1", "READ")
    ]
    assert put["string_value"] not in capsys.readouterr().out
    again = SimpleNamespace(secrets=_secrets(["close-test-pii"], ["pii-key"], {}))
    assert dev.ensure_pii_key(again, "close-test-pii") is False
    assert [n for n, _, _ in again.secrets.calls if n in {"create_scope", "put_secret"}] == []  # never a new key


def test_verify_holds_the_key_to_the_jobs_and_away_from_the_app() -> None:
    names = Names("test")
    tables = Recorder(exists=SimpleNamespace(table_exists=True))
    good = SimpleNamespace(
        secrets=_secrets([names.pii_scope], ["pii-key"], {"me": "MANAGE", "sp-1": "READ"}), tables=tables
    )
    assert pii_guard(good, names, "sp-1", "app-sp") == {
        "key": True,
        "jobs_read": True,
        "app_cannot": True,
        "vault": True,
    }
    leaky = SimpleNamespace(
        secrets=_secrets([names.pii_scope], ["pii-key"], {"sp-1": "READ", "app-sp": "READ"}), tables=tables
    )
    assert pii_guard(leaky, names, "sp-1", "app-sp")["app_cannot"] is False
    keyless = SimpleNamespace(secrets=_secrets([names.pii_scope], [], {}), tables=tables)
    assert pii_guard(keyless, names, "sp-1", "app-sp") == {
        "key": False,
        "jobs_read": False,
        "app_cannot": True,
        "vault": True,
    }


def test_verify_lets_the_checking_user_read_personal_data_for_its_check_only() -> None:
    """Stage 11d: the installer grants the installing user no personal data (ADR-0027). ``verify
    --check-personal-data`` gives them read of the two tables its vault check reads, then takes it back."""
    names = Names("test")
    grants = Recorder()
    w = SimpleNamespace(grants=grants)
    _personal_data_read(w, names, "me@example.com", allow=True)
    _personal_data_read(w, names, "me@example.com", allow=False)

    def seen(call: tuple[str, tuple[Any, ...], dict[str, Any]]) -> tuple[str, str, str, list[str], list[str]]:
        _, (kind, full_name), kwargs = call
        (change,) = kwargs["changes"]
        added = [p.value for p in change.add or []]
        removed = [p.value for p in change.remove or []]
        return kind, full_name, change.principal, added, removed

    given = [seen(c) for c in grants.calls]
    assert given == [
        ("schema", "close_test.landing", "me@example.com", ["USE_SCHEMA"], []),
        ("table", "close_test.landing.orders", "me@example.com", ["SELECT"], []),
        ("schema", "close_test.pii", "me@example.com", ["USE_SCHEMA"], []),
        ("table", "close_test.pii.vault", "me@example.com", ["SELECT"], []),
        ("schema", "close_test.landing", "me@example.com", [], ["USE_SCHEMA"]),
        ("table", "close_test.landing.orders", "me@example.com", [], ["SELECT"]),
        ("schema", "close_test.pii", "me@example.com", [], ["USE_SCHEMA"]),
        ("table", "close_test.pii.vault", "me@example.com", [], ["SELECT"]),
    ]
