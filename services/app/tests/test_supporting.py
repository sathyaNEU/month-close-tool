"""Supporting-balances runs, and the reconciliations that read them (Gate 8c-2).

- **Runs.** The controller starts a run for an entity, through the latest period it has; it never overlaps another
  for the entity. Its job's result is settled: the balances kept by period and source, a refusal with its reason,
  and a result that doesn't hold what a run reports failed, with nothing kept.
- **Reconciliations.** A profile whose supporting balance is computed reads, on refresh, the latest settled run's
  balance and records the run. Its balance can't be typed in, and while no run has computed it, it says so. A balance
  that moved sends a signed-off reconciliation back to open.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from apptestkit import assign, described
from fastapi.testclient import TestClient
from journalkit import APPROVER_1, AUDITOR, CONTROLLER, OUTSIDER, PERIOD, PREPARER, activate, h, open_period, set_up
from sqlalchemy import Engine, text
from test_ledger import rollup

from close_app import api_models
from close_app.close import supporting
from close_app.context import AppContext
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import ReconProfile, ReconProfiles
from close_platform.compute.base import JobStatus
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg

DIGEST = "d" * 64
PROFILES = ReconProfiles(
    profiles_id="computed",
    name="Computed",
    profiles=(
        ReconProfile(profile_id="clearing", name="PSP clearing", account="1110", supporting="psp_balance",
                     preparer=PREPARER, reviewer=APPROVER_1, entities=("US01",)),
        ReconProfile(profile_id="payables", name="Seller payables", account="2010", supporting="seller_payables",
                     preparer=PREPARER, reviewer=APPROVER_1, entities=("US01",)),
    ),
)  # fmt: skip
RUNS = "/api/v1/supporting/runs"
RC = f"/api/v1/reconciliations/US01/{PERIOD}"


@pytest.fixture
def relay(ctx: AppContext) -> Relay:
    return Relay(ctx.engine, ctx.coordinator.handlers(), instance_id="test-relay")


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> None:
    set_up(engine)
    open_period(engine, period="2026-08")
    open_period(engine)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    lake.load("ledger.gl_rollup_lines", [rollup(PERIOD, "1110", "DR", 4_850), rollup(PERIOD, "4010", "CR", 4_850)])
    lake.load("ledger.journal_lines", [])


def start(client: TestClient, user: str = CONTROLLER) -> Any:
    return client.post(RUNS, json={"entity_id": "US01"}, headers=h(user))


def balance(period: str, source: str, amount: int) -> dict[str, Any]:
    return {"period": period, "source": source, "currency": "USD", "balance_minor": amount,
            "components": {"stripe_minor": amount, "adyen_minor": 0}}  # fmt: skip


def result_of(*balances: dict[str, Any], entity: str = "US01", digest: str = DIGEST) -> dict[str, Any]:
    return {"job": "supporting_ref", "fenced": False, "entity_id": entity, "through": PERIOD, "inputs_digest": digest,
            "balances": list(balances)}  # fmt: skip


def play(
    relay: Relay,
    ctx: AppContext,
    fake: FakeComputeBackend,
    run_id: str,
    result: dict[str, Any] | None,
    status: JobStatus = JobStatus.SUCCEEDED,
) -> dict[str, Any]:
    """Do what the job does from the app's point of view: report its result, then settle the run."""
    relay.run_once()
    ext = fake.by_token[next(t for t in fake.by_token if uuid.UUID(run_id).hex in t)]
    fake.advance(ext, status, result=result)
    assert ctx.coordinator.poll() == 1
    assert supporting.reconcile(ctx.engine) == 1
    got = ctx.engine.connect()
    with got as conn:
        return dict(
            conn.execute(text("SELECT * FROM supporting_runs WHERE run_id = :id"), {"id": run_id}).mappings().one()
        )


def computed(
    client: TestClient, relay: Relay, ctx: AppContext, fake: FakeComputeBackend, *balances: dict[str, Any]
) -> str:
    started = start(client)
    assert started.status_code == 202, started.text
    run_id = str(started.json()["run_id"])
    assert play(relay, ctx, fake, run_id, result_of(*balances))["status"] == "succeeded"
    return run_id


def test_a_run_is_started_by_the_controller_through_the_latest_period_and_never_twice_at_once(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    assert start(client, PREPARER).status_code == 403
    assert start(client, OUTSIDER).status_code == 404
    started = start(client)
    assert started.status_code == 202, started.text
    run = described(api_models.SupportingRun, started.json())
    assert (run["status"], run["through"], run["entity_id"]) == ("running", PERIOD, "US01")
    relay.run_once()
    ext = fake.by_token[next(t for t in fake.by_token if uuid.UUID(run["run_id"]).hex in t)]
    params = dict(fake.runs[ext].spec.params)
    assert (params["entity_id"], params["through"], params["lease_resource"]) == ("US01", PERIOD, "supporting:US01")
    again = start(client)
    assert (again.status_code, again.json()["title"]) == (409, "A supporting-balances run is in progress")
    assign(engine, "eu-controller", "controller", "EU01")
    none = client.post(RUNS, json={"entity_id": "EU01"}, headers=h("eu-controller"))
    assert (none.status_code, none.json()["title"]) == (409, "The entity has no periods")


def test_a_settled_run_keeps_its_balances_and_a_bad_result_keeps_nothing(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    run_id = computed(
        client, relay, ctx, fake, balance("2026-08", "psp_balance", 100), balance(PERIOD, "psp_balance", 4_850)
    )
    found = client.get(f"{RUNS}/{run_id}?period={PERIOD}", headers=h(AUDITOR))
    detail = described(api_models.SupportingRunDetail, found.json())
    assert (detail["status"], detail["balances"], detail["inputs_digest"]) == ("succeeded", 2, DIGEST)
    assert [(b["period"], b["source"], b["balance_minor"]) for b in detail["items"]] == [(PERIOD, "psp_balance", 4_850)]
    listed = described(api_models.SupportingRunList, client.get(f"{RUNS}?entity_id=US01", headers=h(AUDITOR)).json())
    assert [r["run_id"] for r in listed["items"]] == [run_id]
    refused_id = str(start(client).json()["run_id"])
    refused = play(
        relay, ctx, fake, refused_id, result_of() | {"refused": "no daily_spot rate for 2026-09-15 EUR->USD"}
    )
    assert (refused["status"], refused["reason"]) == ("refused", "no daily_spot rate for 2026-09-15 EUR->USD")
    for bad, why in (
        (result_of(entity="EU01"), "the job reported another entity"),
        (result_of(digest="not-a-digest"), "the job didn't report the digest of its inputs"),
        (result_of(balance(PERIOD, "psp_balance", 1), balance(PERIOD, "psp_balance", 2)),
         "the job reported a balance it can't have computed"),
        (result_of(balance(PERIOD, "petty_cash", 1)), "the job reported a balance it can't have computed"),
    ):  # fmt: skip
        failed = play(relay, ctx, fake, str(start(client).json()["run_id"]), bad)
        assert (failed["status"], failed["reason"]) == ("failed", why)
    lost = play(relay, ctx, fake, str(start(client).json()["run_id"]), None, status=JobStatus.FAILED)
    assert lost["status"] == "failed"
    with engine.connect() as conn:
        kept = conn.execute(text("SELECT count(*) FROM supporting_balances")).scalar_one()
        actions = [r[0] for r in conn.execute(text("SELECT action FROM audit_events WHERE action LIKE 'supporting.%'"))]
    assert kept == 2  # only the succeeded run's
    assert actions.count("supporting.start") == 7
    assert (actions.count("supporting.succeeded"), actions.count("supporting.refused")) == (1, 1)
    assert actions.count("supporting.failed") == 5


def test_a_reconciliation_reads_the_latest_runs_balance_and_its_run(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    made = client.post("/api/v1/reconciliations", json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER))
    assert made.status_code == 201, made.text
    first = client.post(f"{RC}/clearing:refresh", headers=h(PREPARER)).json()
    assert (first["gl_minor"], first["supporting_minor"], first["supporting_run_id"]) == (4_850, None, None)
    history = client.get(f"{RC}/clearing", headers=h(AUDITOR)).json()["history"]
    assert history[-1]["detail"]["supporting"] == "no supporting-balances run has computed it"
    early = client.post(f"{RC}/clearing:prepare", headers=h(PREPARER))
    assert (early.status_code, early.json()["title"]) == (409, "No supporting-balances run has computed its balance")
    typed = client.post(
        f"{RC}/clearing:support", json={"supporting_minor": 4_850, "note": "typed"}, headers=h(PREPARER)
    )
    assert (typed.status_code, typed.json()["title"]) == (409, "The supporting balance is computed")
    run_id = computed(client, relay, ctx, fake, balance(PERIOD, "psp_balance", 4_850))
    read = described(api_models.Reconciliation, client.post(f"{RC}/clearing:refresh", headers=h(PREPARER)).json())
    assert (read["supporting_minor"], read["supporting_run_id"], read["unexplained_minor"]) == (4_850, run_id, 0)
    assert read["supporting_note"] == f"psp_balance, computed by run {run_id}"
    assert client.post(f"{RC}/clearing:prepare", headers=h(PREPARER)).json()["status"] == "prepared"
    assert client.post(f"{RC}/clearing:review", headers=h(APPROVER_1)).json()["status"] == "certified"
    later = computed(client, relay, ctx, fake, balance(PERIOD, "psp_balance", 4_800))  # the subledger moved
    moved = client.post(f"{RC}/clearing:refresh", headers=h(PREPARER)).json()
    assert (moved["status"], moved["supporting_minor"], moved["supporting_run_id"]) == ("open", 4_800, later)
    payables = client.post(f"{RC}/payables:refresh", headers=h(PREPARER)).json()
    assert payables["supporting_minor"] is None  # no run computed seller payables for September
