"""Matching runs in the control plane (Gate 15a).

- **A run snapshots what it runs:** the match set's active version and those of the data sources it binds, and the
  entity, by hash. It starts the ``match_ref`` job under ``match:<match set>.<entity>`` with the snapshot's hash, one
  run at a time per match set and entity. The jobs' reader role sees the snapshot only while the run is in progress.
- **Settling** keeps the job's totals with the run: it succeeded with the configuration it was started with, was
  refused with a reason, or failed. Each step is an audit event.
- **Refused before it starts:** a match set with no active version, one that doesn't cover the entity, one across
  entities, and a caller without ``matching.run`` in the entity.
- **Reads** need ``matching.read``, and a list covers only the caller's entities, a page at a time.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from apptestkit import assign, described
from fastapi.testclient import TestClient
from journalkit import AUDITOR, CONTROLLER, PREPARER, activate, h, set_up
from pgtestkit import REPO, engine_for
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

from close_app import api_models
from close_app.context import AppContext, job_params
from close_app.matching import runs
from close_contracts.canonical_json import content_sha256
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.match_set import MatchSet
from close_contracts.default_sources import DEFAULT_SOURCES
from close_contracts.enums import JobStatus
from close_contracts.templates import BY_ID
from close_engine.jobs import match_reference
from close_jobs_emulator.bundle import load_bundle
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.runs import Attempt, AttemptState, Run, RunState

pytestmark = pytest.mark.pg
MATCHER, REVIEWER, EU_MATCHER = "7301", "7302", "7303"
US_SET, EU_SET = "t3_stripe_bank_bai2_us01", "t3_adyen_bank_camt053_eu01"
SOURCES = {s.source_id: s for s in DEFAULT_SOURCES}
RUNS = "/api/v1/matching/runs"


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)
    for match_set_id in (US_SET, EU_SET):
        match_set = BY_ID[match_set_id]
        for binding in match_set.sources:
            if binding.source_id not in _active(engine):
                activate(engine, ConfigKind.DATA_SOURCE, binding.source_id, SOURCES[binding.source_id])
        activate(engine, ConfigKind.MATCH_SET, match_set_id, match_set)
    assign(engine, MATCHER, "match_preparer", "US01")
    assign(engine, REVIEWER, "match_approver", "US01")
    assign(engine, EU_MATCHER, "match_preparer", "EU01")


def _active(engine: Engine) -> set[str]:
    with engine.connect() as conn:
        return set(conn.execute(text("SELECT config_id FROM config_versions WHERE kind = 'data_source'")).scalars())


@pytest.fixture
def relay(ctx: AppContext) -> Relay:
    return Relay(ctx.engine, ctx.coordinator.handlers(), instance_id="test-relay")


def start(client: TestClient, user: str = MATCHER, match_set_id: str = US_SET, entity: str = "US01") -> Any:
    return client.post(RUNS, json={"match_set_id": match_set_id, "entity_id": entity}, headers=h(user))


def submitted(relay: Relay, fake: FakeComputeBackend, run_id: str) -> tuple[str, dict[str, str]]:
    """The run's job, and the parameters it was submitted with."""
    relay.run_once()
    ext = fake.by_token[next(t for t in fake.by_token if uuid.UUID(run_id).hex in t)]
    return ext, dict(fake.runs[ext].spec.params)


def play(
    relay: Relay,
    ctx: AppContext,
    fake: FakeComputeBackend,
    run_id: str,
    result: dict[str, Any] | None,
    status: JobStatus = JobStatus.SUCCEEDED,
) -> dict[str, Any]:
    """Do what the matching job does from the app's point of view: report its result, then settle the run."""
    ext, _ = submitted(relay, fake, run_id)
    fake.advance(ext, status, result=result)
    assert ctx.coordinator.poll() == 1
    assert runs.reconcile(ctx.engine) == 1
    with ctx.engine.connect() as conn:
        return dict(
            conn.execute(text("SELECT * FROM matching_runs WHERE run_id = :id"), {"id": run_id}).mappings().one()
        )


def result_of(run: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "job": "match_ref",
        "fenced": False,
        "configuration_hash": run["configuration_hash"],
        "digest": "d" * 64,
        "items": 6,
        "held": 0,
        "pool": 6,
        "new_items": 6,
        "corrected": 0,
        "voided": 0,
        "matched": 6,
        "suggested": 0,
        "in_transit": 0,
        "open": 0,
        "statuses": {"matched": 6},
        "groups": {"automatic": 3, "suggested": 0, "kept": 0, "superseded": 0, "broken": 0, "orphaned": 0},
        "by_rule": {"on_time": {"automatic": 3}},
        "rows": {"item_versions": 6, "group_items": 6, "groups": 3, "timing": 0, "state_log": 6, "items": 6},
        **changes,
    }


def _events(engine: Engine, target: str) -> list[tuple[str, str]]:
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT actor, action FROM audit_events WHERE target = :t ORDER BY seq"), {"t": target}
        ).all()
    return [(str(a), str(b)) for a, b in found]


def test_a_run_snapshots_its_match_set_and_sources_starts_the_job_and_settles_with_its_totals(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    started = start(client)
    assert started.status_code == 202, started.text
    run = described(api_models.MatchingRun, started.json())
    assert (run["status"], run["match_set_id"], run["match_set_version"], run["entity_id"]) == (
        "running",
        US_SET,
        1,
        "US01",
    )
    with engine.connect() as conn:
        snapshot = (
            conn.execute(text("SELECT * FROM config_snapshots WHERE snapshot_hash = :h"), {"h": run["snapshot_hash"]})
            .mappings()
            .one()
        )
    content = snapshot["content"]
    assert (snapshot["purpose"], content_sha256(content)) == ("matching", run["snapshot_hash"])
    assert MatchSet.model_validate(content["match_set"]["spec"]) == BY_ID[US_SET]
    assert [s["config_id"] for s in content["data_sources"]] == ["bank_bai2", "stripe_payouts"]
    assert content["entity_id"] == "US01"
    assert run["configuration_hash"] == runs.configuration_hash(content) == snapshot["configuration_hash"]
    _, sent = submitted(relay, fake, run["run_id"])
    assert {k: sent[k] for k in ("match_set_id", "entity_id", "snapshot_hash", "lease_resource")} == {
        "match_set_id": US_SET,
        "entity_id": "US01",
        "snapshot_hash": run["snapshot_hash"],
        "lease_resource": f"match:{US_SET}.US01",
    }
    busy = start(client, CONTROLLER)  # a controller may run matching too: but one run at a time
    assert (busy.status_code, busy.json()["title"]) == (409, "The match set is busy")
    other = start(client, EU_MATCHER, EU_SET, "EU01")  # another match set and entity runs beside it
    assert other.status_code == 202, other.text

    reader = engine_for("pg-ledger-reader.env")
    try:
        with reader.connect() as conn:
            seen = set(conn.execute(text("SELECT snapshot_hash FROM job_config_snapshots")).scalars())
        assert seen == {run["snapshot_hash"], other.json()["snapshot_hash"]}
        with pytest.raises(ProgrammingError, match="permission denied"), reader.connect() as conn:
            conn.execute(text("SELECT 1 FROM matching_runs LIMIT 1"))
        settled = play(relay, ctx, fake, run["run_id"], result_of(run))
        with reader.connect() as conn:
            left = set(conn.execute(text("SELECT snapshot_hash FROM job_config_snapshots")).scalars())
        assert left == {other.json()["snapshot_hash"]}
    finally:
        reader.dispose()
    assert (settled["status"], settled["items"], settled["matched"], settled["open"], settled["digest"]) == (
        "succeeded",
        6,
        6,
        0,
        "d" * 64,
    )
    assert settled["totals"]["groups"]["automatic"] == 3
    assert settled["totals"]["by_rule"] == {"on_time": {"automatic": 3}}
    assert _events(engine, f"matching_run:{run['run_id']}") == [
        (MATCHER, "matching.start"),
        ("system:matching", "matching.succeeded"),
    ]
    one = client.get(f"{RUNS}/{run['run_id']}", headers=h(REVIEWER))
    assert one.status_code == 200
    assert described(api_models.MatchingRun, one.json())["status"] == "succeeded"
    assert start(client).status_code == 202  # settled: the match set and entity are free again


def test_refusals_and_failures_are_kept_with_their_reasons(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    cases = [
        ({"refused": "bank_bai2 rejected 2 rows"}, JobStatus.SUCCEEDED, "refused", "bank_bai2 rejected 2 rows"),
        ({"fenced": True}, JobStatus.SUCCEEDED, "failed", "fenced: a newer writer holds the lease"),
        ({"configuration_hash": "0" * 64}, JobStatus.SUCCEEDED, "failed", "didn't report the configuration"),
        ({"digest": "not a digest"}, JobStatus.SUCCEEDED, "failed", "digest of its decisions"),
        ({"matched": -1}, JobStatus.SUCCEEDED, "failed", "totals are malformed"),
        ({}, JobStatus.FAILED, "failed", ""),
    ]
    for changes, status, outcome, reason in cases:
        run = start(client).json()
        result = {"refused": changes["refused"], "fenced": False} if "refused" in changes else result_of(run, **changes)
        settled = play(relay, ctx, fake, run["run_id"], result, status)
        assert (settled["status"], reason in (settled["reason"] or "")) == (outcome, True), (changes, settled)
        assert settled["items"] is None
        assert settled["totals"] is None
        assert _events(engine, f"matching_run:{run['run_id']}")[-1] == ("system:matching", f"matching.{outcome}")


def test_a_run_is_refused_before_it_starts(client: TestClient, engine: Engine, ready: None) -> None:
    assert start(client, PREPARER).status_code == 403  # a journal preparer holds no matching.run
    assert start(client, REVIEWER).status_code == 403  # a match approver reads, but doesn't run
    assert start(client, EU_MATCHER).status_code == 404  # US01 isn't theirs: nothing there is visible to them
    missing = start(client, match_set_id="t2_stripe_payouts")
    assert (missing.status_code, missing.json()["title"]) == (409, "The match set has no active version")
    assign(engine, MATCHER, "match_preparer", "EU01")
    uncovered = start(client, entity="EU01")
    assert (uncovered.status_code, uncovered.json()["title"]) == (409, "The match set doesn't cover the entity")
    across = BY_ID["t2_stripe_payouts"].model_copy(update={"kind": "intercompany"})
    for binding in across.sources:
        if binding.source_id not in _active(engine):
            activate(engine, ConfigKind.DATA_SOURCE, binding.source_id, SOURCES[binding.source_id])
    activate(engine, ConfigKind.MATCH_SET, "t2_stripe_payouts", across)
    refused = start(client, match_set_id="t2_stripe_payouts")
    assert (refused.status_code, refused.json()["title"]) == (409, "The match set matches across entities")
    assert start(client, match_set_id="Not A Slug").status_code == 422
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM matching_runs")).scalar_one() == 0


def test_lists_cover_only_the_callers_entities_a_page_at_a_time(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    first = start(client).json()
    play(relay, ctx, fake, first["run_id"], result_of(first))
    second = start(client).json()
    eu = start(client, EU_MATCHER, EU_SET, "EU01").json()
    mine = client.get(RUNS, headers=h(MATCHER)).json()
    assert [r["run_id"] for r in mine["items"]] == [second["run_id"], first["run_id"]]
    assert client.get(f"{RUNS}?entity_id=EU01", headers=h(MATCHER)).status_code == 404  # not their entity
    assert client.get(f"{RUNS}/{eu['run_id']}", headers=h(MATCHER)).status_code == 404
    assert [r["run_id"] for r in client.get(RUNS, headers=h(AUDITOR)).json()["items"]] == [
        second["run_id"],
        first["run_id"],
    ]  # the auditor is in US01 only
    assert client.get(RUNS, headers=h(PREPARER)).status_code == 403  # no matching.read anywhere
    page = client.get(f"{RUNS}?limit=1", headers=h(MATCHER)).json()
    assert [r["run_id"] for r in page["items"]] == [second["run_id"]]
    rest = client.get(f"{RUNS}?limit=1&cursor={page['next_cursor']}", headers=h(MATCHER)).json()
    assert ([r["run_id"] for r in rest["items"]], rest["next_cursor"]) == ([first["run_id"]], None)
    assert client.get(f"{RUNS}?match_set_id={EU_SET}&entity_id=US01", headers=h(MATCHER)).json()["items"] == []
    assert client.get(f"{RUNS}/{uuid.uuid4()}", headers=h(MATCHER)).status_code == 404


def test_the_jobs_parameters_render_through_the_bundle_and_are_checked_again(ctx: AppContext) -> None:
    """The app's parameters for ``match_ref`` are the bundle job's (the installer sets the Lakebase ones), and they
    parse into the job's own arguments; a name or hash that isn't one is refused before submission."""
    build = job_params(ctx.settings)

    def run_with(**params: str) -> Run:
        now = datetime(2026, 12, 10, 9, tzinfo=UTC)
        sent = {"match_set_id": US_SET, "entity_id": "US01", "snapshot_hash": "a" * 64, **params}
        return Run(
            uuid.uuid4(), "match_ref", f"match:{US_SET}.US01", MATCHER, None, sent, RunState.REQUESTED, 1, None,
            None, 1, now, now, None,
        )  # fmt: skip

    attempt = Attempt(uuid.uuid4(), 1, 42, "tok", None, AttemptState.PENDING, None, None, None, None)
    params = build(run_with(), attempt)
    job = load_bundle(REPO / "engine" / "databricks.yml", job_ids={"match_ref": 1008})[1008]
    assert {p.name for p in job.parameters} - set(params) == {"lakebase_endpoint", "lakebase_host", "lakebase_database"}
    args = job.render_args({**params, "lakebase_endpoint": "", "lakebase_host": "", "lakebase_database": ""})
    assert args[0] == "match_ref"
    parsed = match_reference._parse(args[1:])
    assert (parsed[1], parsed[2], parsed[3], parsed[0].fencing_token) == (US_SET, "US01", "a" * 64, 42)
    for bad in ({"match_set_id": "x; DROP"}, {"entity_id": "us01"}, {"snapshot_hash": "z" * 64}):
        with pytest.raises(ValueError, match="invalid matching parameters"):
            build(run_with(**bad), attempt)


def test_the_catalog_offers_what_the_contracts_allow(client: TestClient, ready: None) -> None:
    """Stage 15c: the builders' choices come from the contracts: the landing tables and their columns, the canonical
    fields, the rule language's functions, and which rule kinds the stand-in runs."""
    found = client.get("/api/v1/matching/catalog", headers=h(MATCHER))
    assert found.status_code == 200
    catalog = described(api_models.MatchingCatalog, found.json())
    tables = {t["table"]: t for t in catalog["landing_tables"]}
    lines = tables["landing.bank_statement_lines"]
    assert {"statement_id", "line_id", "amount_text", "credit_debit"} <= {c["name"] for c in lines["columns"]}
    assert lines["identity_hint"] == ["statement_id", "line_id"]
    fields = {f["name"]: f for f in catalog["item_fields"]}
    assert {n for n, f in fields.items() if f["required"]} == {
        "entity_id",
        "currency",
        "amount_minor",
        "transaction_date",
    }
    assert fields["amount_minor"]["type"] == "bigint"
    functions = {f["name"]: f for f in catalog["functions"]}
    assert {"coalesce", "upper", "to_minor_units", "regex_extract"} <= set(functions)
    assert {k["kind"]: k["stand_in"] for k in catalog["rule_kinds"]} == {
        "1:1": True, "1:M": True, "M:1": True, "M:M": False, "self_net": False, "chain": False,
    }  # fmt: skip
    assert catalog["conditions"] == ["key_equals", "text", "date_window", "amount", "sign", "currency", "expression"]
    assert "fuzzy" in catalog["text_ops"]


def test_the_library_shows_each_visible_match_set_with_its_last_run_per_entity(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, ready: None
) -> None:
    """Stage 15c: a card per match set the caller may see, describing the version that runs, with the latest version's
    status and the latest run in each of the caller's entities."""
    first = start(client).json()
    play(relay, ctx, fake, first["run_id"], result_of(first))
    second = start(client).json()
    start(client, EU_MATCHER, EU_SET, "EU01")
    mine = described(api_models.MatchSetLibrary, client.get("/api/v1/matching/sets", headers=h(MATCHER)).json())
    cards = {c["match_set_id"]: c for c in mine["items"]}
    assert set(cards) == {US_SET}  # EU01's match set isn't visible to a US01 match preparer
    card = cards[US_SET]
    assert (card["name"], card["entity_ids"], card["sources"]) == (
        BY_ID[US_SET].name,
        ["US01"],
        ["a: stripe_payouts", "b: bank_bai2"],
    )
    assert (card["pass_rules"], card["automatic_rules"], card["active_version"], card["latest_status"]) == (
        2,
        1,
        1,
        "active",
    )
    assert [r["run_id"] for r in card["last_runs"]] == [second["run_id"]]  # the latest, still running
    both = client.get("/api/v1/matching/sets", headers=h(AUDITOR)).json()["items"]
    assert [c["match_set_id"] for c in both] == [US_SET]  # the auditor is in US01 only
    assert client.get("/api/v1/matching/sets", headers=h(EU_MATCHER)).json()["items"][0]["match_set_id"] == EU_SET
