"""How big an install runs (Stage 12a): Lakebase's autoscaling range, the app's size, instances and capacity settings,
checked against Lakebase's documented limits before anything is made, against a stand-in workspace."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from databricks.sdk.service.apps import ComputeSize

from close_app.settings import Settings
from tools.databricks_dev import render_app_yaml
from tools.databricks_install import (
    APP_POOL,
    OTHER_CONNECTIONS,
    TUNABLES,
    Names,
    Sizing,
    _update_app,
    app_compute,
    compute_changes,
    ensure_lakebase_range,
    lakebase_connections,
    parse_sizing,
)

TEMPLATE = Path(__file__).resolve().parents[2] / "services" / "app" / "app.databricks.yaml"
ENDPOINT = "projects/close-acme/branches/production/endpoints/primary"


def test_the_default_is_the_dev_workspaces_size() -> None:
    small = Sizing()
    assert (small.lakebase_min_cu, small.lakebase_max_cu, small.app_size, small.app_instances) == (1.0, 1.0, None, None)
    assert small.connections() == 20  # one instance: a pool of 10 and 10 more at a peak
    assert small.line() == (
        "sizing: Lakebase 1:1 CU (218 connections), app MEDIUM (the default) x 1 (20 connections at most)"
    )


@pytest.mark.parametrize(
    ("low", "high", "connections"),
    [
        (0.5, 0.5, 105),
        (1, 1, 218),
        (3, 3, 443),  # between two of the table's sizes: the lower one's
        (2, 8, 1795),  # the top, which is below 8x the bottom
        (0.5, 16, 894),  # 8x the bottom (4 CU), which is below the top
        (24, 40, 3993),
    ],
)
def test_a_ranges_connection_limit_follows_lakebases_table(low: float, high: float, connections: int) -> None:
    assert lakebase_connections(low, high) == connections


@pytest.mark.parametrize(
    ("given", "refusal"),
    [
        ({"lakebase_min_cu": 0.25}, "runs from 0.5 to 64.0 CU"),
        ({"lakebase_min_cu": 4, "lakebase_max_cu": 2}, "runs from 0.5 to 64.0 CU"),
        ({"lakebase_max_cu": 65}, "runs from 0.5 to 64.0 CU"),
        ({"lakebase_min_cu": 1, "lakebase_max_cu": 18}, "at most 16 CU wide, not 17"),
        ({"app_size": "HUGE"}, "one of MEDIUM, LARGE, XLARGE"),
        ({"app_instances": 0}, "1 to 5 instances, not 0"),
        ({"app_instances": 6}, "1 to 5 instances, not 6"),
        ({"settings": (("pool", "5"),)}, "pool is not an app setting an install sets"),
        ({"settings": (("db_pool_size", "5"), ("db_pool_size", "6"))}, "each app setting is given once"),
        ({"settings": (("db_pool_size", "ten"),)}, "db_pool_size is a whole number, not 'ten'"),
        ({"settings": (("db_pool_wait_s", "soon"),)}, "db_pool_wait_s is a whole number or a decimal, not 'soon'"),
        ({"settings": (("worker_threads", "0"),)}, "worker_threads must be more than 0"),
        ({"settings": (("query_slot_wait_s", "-1"),)}, "query_slot_wait_s must be more than 0"),
    ],
)
def test_a_sizing_outside_the_documented_limits_is_refused_before_anything_is_made(
    given: dict[str, Any], refusal: str
) -> None:
    with pytest.raises(ValueError, match=refusal.replace("(", r"\(").replace(")", r"\)")):
        Sizing(**given)


def test_the_app_instances_pools_must_fit_in_lakebases_connections_with_room_for_the_jobs() -> None:
    # 0.5 CU accepts 105: 85 once the jobs and an administrator have theirs; four instances of 20 fit, five don't
    assert Sizing(0.5, 0.5, app_instances=4).connections() == 80
    with pytest.raises(ValueError, match="5 app instance\\(s\\) may open 100 connections, more than the 85"):
        Sizing(0.5, 0.5, app_instances=5)
    big = Sizing(2, 8, "LARGE", 5, (("db_pool_size", "40"), ("db_max_overflow", "20")))
    assert big.connections() == 300 <= lakebase_connections(2, 8) - OTHER_CONNECTIONS
    assert Sizing(settings=(("write_burst", "0"), ("writes_per_second", "0"))).settings  # 0 turns the limit off


def test_the_command_line_gives_the_sizing() -> None:
    assert parse_sizing("2:8", "large", 3, ["db_pool_size=20", " worker_threads = 60 "]) == Sizing(
        2.0, 8.0, "LARGE", 3, (("db_pool_size", "20"), ("worker_threads", "60"))
    )
    assert parse_sizing("4", None, None, []) == Sizing(4.0, 4.0)
    assert parse_sizing(None, None, None, []) == Sizing()
    for wrong in ("a:b", "1:2:3"):
        with pytest.raises(ValueError, match=r"LOW:HIGH|runs from"):
            parse_sizing(wrong, None, None, [])
    with pytest.raises(ValueError, match="NAME=VALUE"):
        parse_sizing(None, None, None, ["db_pool_size"])


def test_an_install_sets_only_the_apps_own_settings_with_their_types_and_defaults() -> None:
    fields = Settings.model_fields
    assert {key: fields[key].annotation for key in TUNABLES} == TUNABLES
    assert {key: fields[key].default for key in APP_POOL} == APP_POOL


def test_the_app_yaml_carries_an_installs_settings_after_the_templates_own() -> None:
    rendered = render_app_yaml(
        TEMPLATE.read_text(), env="prod", lakebase_endpoint=ENDPOINT, bootstrap_admin_email="a@b",
        settings=(("db_pool_size", "40"), ("query_slot_wait_s", "1.5")),
    )  # fmt: skip
    assert rendered.endswith(
        '  - name: CLOSE_DB_POOL_SIZE\n    value: "40"\n  - name: CLOSE_QUERY_SLOT_WAIT_S\n    value: "1.5"\n'
    )
    assert "CLOSE_DB_" not in render_app_yaml(
        TEMPLATE.read_text(), env="dev", lakebase_endpoint=ENDPOINT, bootstrap_admin_email="a@b"
    )


class _Endpoints:
    def __init__(self, low: float, high: float) -> None:
        self.range = (low, high)
        self.updates: list[tuple[str, Any, list[str]]] = []

    def get_endpoint(self, name: str) -> Any:
        low, high = self.range
        return SimpleNamespace(status=SimpleNamespace(autoscaling_limit_min_cu=low, autoscaling_limit_max_cu=high))

    def update_endpoint(self, name: str, endpoint: Any, update_mask: Any) -> Any:
        self.updates.append((name, endpoint, list(update_mask.paths)))
        self.range = (endpoint.spec.autoscaling_limit_min_cu, endpoint.spec.autoscaling_limit_max_cu)
        return SimpleNamespace(wait=lambda: None)


def test_lakebase_is_brought_to_the_sizings_range_and_left_alone_once_there(capsys: pytest.CaptureFixture[str]) -> None:
    endpoints = _Endpoints(1.0, 1.0)
    w = SimpleNamespace(postgres=endpoints)
    assert ensure_lakebase_range(w, ENDPOINT, Sizing(2, 8)) is True
    ((name, endpoint, mask),) = endpoints.updates
    assert (name, endpoint.name) == (ENDPOINT, ENDPOINT)
    assert mask == ["spec.autoscaling_limit_min_cu", "spec.autoscaling_limit_max_cu"]  # the range, and nothing else
    assert "Lakebase autoscales from 2 to 8 CU" in capsys.readouterr().out
    assert ensure_lakebase_range(w, ENDPOINT, Sizing(2, 8)) is False
    assert len(endpoints.updates) == 1


def test_the_apps_size_and_instances_are_the_sizings_or_left_as_the_app_has_them() -> None:
    app = SimpleNamespace(compute_size=ComputeSize.MEDIUM, compute_min_instances=None, compute_max_instances=None)
    assert app_compute(app, Sizing(), ComputeSize) == {"compute_size": ComputeSize.MEDIUM}
    assert app_compute(app, Sizing(app_size="LARGE", app_instances=3), ComputeSize) == {
        "compute_size": ComputeSize.LARGE,
        "compute_min_instances": 3,
        "compute_max_instances": 3,
    }
    scaled = SimpleNamespace(compute_size=ComputeSize.LARGE, compute_min_instances=2, compute_max_instances=2)
    assert app_compute(scaled, Sizing(), ComputeSize) == {  # a later apply without sizing keeps what was set
        "compute_size": ComputeSize.LARGE,
        "compute_min_instances": 2,
        "compute_max_instances": 2,
    }


def test_only_a_change_of_size_or_instances_is_sent_and_both_bounds_go_together() -> None:
    app = SimpleNamespace(compute_size=ComputeSize.MEDIUM, compute_min_instances=None, compute_max_instances=None)
    assert compute_changes(app, app_compute(app, Sizing(), ComputeSize)) == {}  # the default changes nothing
    assert compute_changes(app, app_compute(app, Sizing(app_size="LARGE"), ComputeSize)) == {
        "compute_size": ComputeSize.LARGE
    }
    scaled = SimpleNamespace(compute_size=ComputeSize.MEDIUM, compute_min_instances=2, compute_max_instances=3)
    assert compute_changes(
        scaled, {"compute_size": ComputeSize.MEDIUM, "compute_min_instances": 2, "compute_max_instances": 2}
    ) == {
        "compute_min_instances": 2,
        "compute_max_instances": 2,
    }


class _Apps:
    def __init__(self) -> None:
        self.patched: list[Any] = []
        self.updates: list[tuple[str, str, Any]] = []

    def update(self, name: str, app: Any) -> Any:
        self.patched.append(app)
        return app

    def create_update_and_wait(self, app_name: str, update_mask: str, *, app: Any) -> Any:
        self.updates.append((app_name, update_mask, app))
        return app


@pytest.mark.parametrize(
    ("sizing", "update"),
    [
        (Sizing(), None),  # a fresh install at the default size: nothing to resize
        (
            Sizing(app_size="LARGE", app_instances=2),
            ("compute_max_instances,compute_min_instances,compute_size", ComputeSize.LARGE, 2),
        ),
    ],
)
def test_the_apps_update_carries_no_size_and_a_resize_goes_through_the_update_operation(
    sizing: Sizing, update: tuple[str, ComputeSize, int] | None
) -> None:
    """The workspace refused the size in the app's update (December 2026: "Compute size updates are not supported in
    this update API"), and Gate 10d's clean install failed on it: the size and instances go through the app's update
    operation, and only when they change."""
    from tools import databricks_dev as dev

    apps = _Apps()
    w = SimpleNamespace(apps=apps)
    app = SimpleNamespace(
        description="d", resources=[], compute_size=ComputeSize.MEDIUM, compute_min_instances=None,
        compute_max_instances=None,
    )  # fmt: skip
    _update_app(w, Names("test"), app=app, ids=dict.fromkeys(dev.APP_JOBS, 7), warehouse_id="wh", sizing=sizing)
    (patched,) = apps.patched
    assert (patched.compute_size, patched.compute_min_instances, patched.compute_max_instances) == (None, None, None)
    assert patched.forward_user_access_token is True
    if update is None:
        assert apps.updates == []
    else:
        ((name, mask, resized),) = apps.updates
        assert (name, mask) == (Names("test").app, update[0])
        assert (resized.compute_size, resized.compute_min_instances, resized.compute_max_instances) == (
            update[1], update[2], update[2],
        )  # fmt: skip
        assert resized.resources is None  # the operation changes only what its mask names


@pytest.mark.parametrize(
    ("given", "refused"),
    [
        ({"groups_ttl_s": "300", "groups_stale_s": "3600", "leavers_dormant_days": "30"}, None),
        ({"leavers_dormant_days": "90"}, None),
        ({"groups_ttl_s": "7200", "groups_stale_s": "3600"}, "groups_ttl_s"),
        ({"groups_stale_s": "172800"}, "at most 86400"),
        ({"leavers_dormant_days": "4000"}, "leavers_dormant_days"),
    ],
    ids=["shorter", "longer-dormancy", "fresh-past-standing", "standing-past-a-day", "dormancy-too-long"],
)
def test_an_install_may_set_the_identity_windows_within_the_apps_own_rules(
    given: dict[str, str], refused: str | None
) -> None:
    """Stage 13: groups fresh and standing, and dormancy, are a company's to set; the app's rules are checked before
    anything is made, as the app itself would refuse them at its start."""
    settings = [f"{key}={value}" for key, value in given.items()]
    if refused is None:
        assert dict(parse_sizing(None, None, None, settings).settings) == given
    else:
        with pytest.raises(ValueError, match=refused):
            parse_sizing(None, None, None, settings)
