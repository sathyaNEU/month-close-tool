"""A reconciliation's percentage tolerance, and certification by its matching (Stage 17a, ADR-0045).

- **The allowance** is the larger of the amount and the percentage of the GL balance: the reconciliation shows it and
  which gives it, and preparing is refused past it with both in the reason.
- **The matched rule** certifies a reconciliation supported by a match set when the match set's latest run in the
  entity settled after the period's end, the difference is within the allowance, and no item still open from the
  period's end is older than the profile's limit. It refuses when the run came before the period ended or an item
  is too old, and the refresh's history says why.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import CONTROLLER, PERIOD, PREPARER, activate, h, open_period, set_up
from sqlalchemy import Engine, text
from test_ledger import rollup
from test_matching_results import readable
from test_reconciliations import PEOPLE, RC, gl
from test_reconciliations_matching import ITEMS, MS, matching_run

from close_app import api_models
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import MatchingSupport, ReconProfile, ReconProfiles
from close_contracts.queryable import MATCH_ITEMS
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
FROM_MATCHING = {"supporting": "match_set", "matching": MatchingSupport(match_set_id=MS, side="a")}
PROFILES = ReconProfiles(
    profiles_id="allowance_reconciliations",
    name="Allowances and matching certification",
    profiles=(
        ReconProfile(profile_id="cash", name="Cash", account="1010", tolerance_minor={"USD": 100}, tolerance_bps=100,
                     **PEOPLE),
        ReconProfile(profile_id="clearing", name="PSP clearing", account="1110", auto_certify="matched",
                     **FROM_MATCHING, **PEOPLE),
        ReconProfile(profile_id="strict", name="PSP receivable", account="1120", auto_certify="matched",
                     stale_after_days=20, **FROM_MATCHING, **PEOPLE),
    ),
)  # fmt: skip
OPEN_AT_END = 1_000 + 2_000 + 50  # the side's USD items open at the period's end (test_reconciliations_matching)


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> ReferenceBackend:
    set_up(engine)
    open_period(engine, period=PERIOD)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(
        lake,
        rollup(PERIOD, "1010", "DR", 1_000_000),
        rollup(PERIOD, "1110", "DR", OPEN_AT_END),
        rollup(PERIOD, "1120", "DR", OPEN_AT_END),
    )
    lake.load(MATCH_ITEMS.key, readable(MATCH_ITEMS, ITEMS))
    return lake


def _generate(client: TestClient) -> None:
    assert client.post(RC, json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER)).status_code == 201


def _post(client: TestClient, profile_id: str, verb: str, body: Any = None) -> Any:
    return client.post(f"{RC}/US01/{PERIOD}/{profile_id}:{verb}", json=body, headers=h(PREPARER))


def _refresh(client: TestClient, profile_id: str) -> dict[str, Any]:
    r = _post(client, profile_id, "refresh")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = described(api_models.Reconciliation, r.json())
    return out


def _last_attempt(client: TestClient, profile_id: str) -> dict[str, Any]:
    """The auto-certification evidence of the reconciliation's latest refresh."""
    detail = client.get(f"{RC}/US01/{PERIOD}/{profile_id}", headers=h(PREPARER)).json()
    refreshes = [e for e in detail["history"] if e["action"] == "refresh"]
    found: dict[str, Any] = refreshes[-1]["detail"]["auto_certification"]
    return found


def _settled_on(engine: Engine, when: str) -> None:
    """A run of the match set in US01 that settled at ``when``."""
    matching_run(engine)
    with engine.begin() as tx:
        tx.execute(text("UPDATE matching_runs SET settled_at = CAST(:at AS timestamptz) WHERE match_set_id = :ms"),
                   {"at": when, "ms": MS})  # fmt: skip


def test_the_allowance_is_the_larger_of_the_amount_and_the_percentage(client: TestClient, ready: None) -> None:
    _generate(client)
    cash = _refresh(client, "cash")
    assert (cash["tolerance_minor"], cash["tolerance_bps"]) == (100, 100)
    assert (cash["allowance_minor"], cash["allowance_from"]) == (10_000, "percentage")  # 1% of 1,000,000
    assert (
        _post(client, "cash", "support", {"supporting_minor": 1_000_000 - 12_000, "note": "statement"}).status_code
        == 200
    )
    refused = _post(client, "cash", "prepare")
    assert refused.status_code == 409, refused.text
    assert "1% of the GL balance" in refused.json()["detail"]
    assert (
        _post(client, "cash", "support", {"supporting_minor": 1_000_000 - 6_000, "note": "statement"}).status_code
        == 200
    )
    prepared = _post(client, "cash", "prepare")
    assert prepared.status_code == 200, prepared.text
    assert prepared.json()["status"] == "prepared"
    clearing = _refresh(client, "clearing")  # no percentage: the amount, zero here
    assert (clearing["allowance_minor"], clearing["allowance_from"]) == (0, "amount")


def test_the_matching_certifies_a_reconciliation_it_explains(client: TestClient, engine: Engine, ready: None) -> None:
    _generate(client)
    matching_run(engine)  # settled now, long after the period's end
    found = _refresh(client, "clearing")
    assert found["status"] == "certified", found
    assert found["matching_read"]["oldest_open_on"] == "2026-09-05"  # a7, held
    evidence = found["auto_evidence"]
    assert (evidence["rule"], evidence["oldest_open_days"], evidence["stale_after_days"]) == ("matched", 25, 30)
    assert evidence["unexplained_minor"] == 0
    assert uuid.UUID(evidence["run_id"])


def test_the_matching_rule_refuses_a_stale_item_or_a_run_before_the_periods_end(
    client: TestClient, engine: Engine, ready: None
) -> None:
    _generate(client)
    _settled_on(engine, f"{PERIOD}-29T12:00:00Z")  # read before the period ended
    early = _refresh(client, "clearing")
    assert early["status"] == "open"
    assert _last_attempt(client, "clearing")["reason"] == "the match set's latest run settled before the period ended"
    matching_run(engine)  # a later run, settled now
    strict = _refresh(client, "strict")
    assert strict["status"] == "open"  # a7 was 25 days old; this profile allows 20
    attempt = _last_attempt(client, "strict")
    assert (attempt["reason"], attempt["stale_after_days"]) == (
        "an item still open was 25 days old when the period ended",
        20,
    )
    assert _refresh(client, "clearing")["status"] == "certified"


def test_a_person_who_sends_it_back_turns_the_rule_off(client: TestClient, engine: Engine, ready: None) -> None:
    _generate(client)
    matching_run(engine)
    assert _refresh(client, "clearing")["status"] == "certified"
    reopened = client.post(
        f"{RC}/US01/{PERIOD}/clearing:reopen", json={"reason": "check the held item"}, headers=h(CONTROLLER)
    )
    assert reopened.status_code == 200, reopened.text
    again = _refresh(client, "clearing")
    assert (again["status"], again["auto_rule"]) == ("open", None)
