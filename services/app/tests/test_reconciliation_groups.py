"""A reconciliation of an account group (Stage 17d-1, ADR-0047).

- **The GL balance** of a profile with a group is the sum of its account's and its group's: closing, activity and
  lines. The reconciliation names its group, prepares within its allowance as any other, and a later version of the
  profile never changes a group a reconciliation was generated with.
- **Checks:** every account of a group is in the chart.
"""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import PERIOD, PREPARER, activate, open_period, set_up
from sqlalchemy import Engine
from test_ledger import rollup
from test_reconciliations import PEOPLE, act, detail, done, generate, gl

from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import ReconProfile, ReconProfiles
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
PROFILES = ReconProfiles(
    profiles_id="group_reconciliations",
    name="Account groups",
    profiles=(
        ReconProfile(profile_id="psp", name="Payment providers", account="1110", group=("1120", "1130"),
                     tolerance_minor={"USD": 100}, **PEOPLE),
        ReconProfile(profile_id="cash", name="Cash", account="1010", **PEOPLE),
    ),
)  # fmt: skip


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> None:
    set_up(engine)
    open_period(engine)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(
        lake,
        rollup(PERIOD, "1110", "DR", 10_000),
        rollup(PERIOD, "1120", "DR", 3_000),
        rollup(PERIOD, "1130", "CR", 500),
        rollup(PERIOD, "1010", "DR", 70_000),
    )


def test_a_groups_gl_balance_is_the_sum_of_its_accounts(client: TestClient, ready: None) -> None:
    generate(client)
    read = done(client, "psp", "refresh", PREPARER)
    assert (read["gl_minor"], read["gl_lines"]) == (10_000 + 3_000 - 500, 3)
    assert read["group_accounts"] == ["1120", "1130"]
    assert done(client, "cash", "refresh", PREPARER)["gl_minor"] == 70_000  # no group: its account alone
    done(client, "psp", "support", PREPARER, supporting_minor=12_450, note="the providers' reports")
    assert done(client, "psp", "prepare", PREPARER)["status"] == "prepared"  # 50 unexplained, within 100
    refreshed = next(e for e in detail(client, "psp")["history"] if e["action"] == "refresh")["detail"]
    assert refreshed["gl_minor"] == 12_500
    assert act(client, "cash", "prepare", PREPARER).status_code == 409  # not supported yet: groups change nothing else


def test_a_groups_accounts_are_in_the_chart(client: TestClient, engine: Engine) -> None:
    set_up(engine)
    assign(engine, "author", "config_author", "GLOBAL")
    author = {"X-Forwarded-User": "author", "X-Forwarded-Email": "a@x"}
    spec: dict[str, Any] = PROFILES.model_dump(mode="json")
    unknown = spec | {"profiles": [spec["profiles"][0] | {"group": ["1120", "0001"]}, *spec["profiles"][1:]]}
    r = client.post(
        "/api/v1/reconciliation-profiles",
        json={"effective_from": "2026-06-01", "spec": unknown},
        headers=author | {"Idempotency-Key": "k-group-unknown"},
    )
    assert (r.status_code, [(i["code"], i["path"]) for i in r.json()["issues"]]) == (
        422,
        [("unknown_account", "/profiles/0/group/1")],
    )
