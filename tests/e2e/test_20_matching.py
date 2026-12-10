"""Transaction matching through the stack (Gate 15a).

1. alice authors, and dave approves and activates, the bank template's data sources and its match set for US01, under
   names of their own, so the test runs on a stack that already has others.
2. The generator's ``tiny`` data is in the lake (``test_15`` writes it when the lake has none).
3. alice, a match preparer in US01, runs the match set. The app snapshots it, the coordinator starts ``match_ref``
   on the jobs emulator, and the run settles with the reference matcher's decisions: its digest is the one the plan
   worked out in memory on the same rows gives.
4. A rerun matches nothing more and writes nothing. dave sees both runs; carol, with no entities, none.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from stacklib import User, wait_until
from test_13_journals import _post
from test_15_fx_journals import _rates_in_the_lake

from close_contracts.config.data_source import DataSource
from close_contracts.config.match_set import MatchSet
from close_contracts.default_sources import DEFAULT_SOURCES
from close_contracts.personal import TEST_KEY, Tokenizer
from close_contracts.templates import BY_ID
from close_datagen.generate import generate
from close_datagen.profiles import PROFILES
from close_datagen.world import CALENDARS
from close_engine.reference.match_run import SourceRows, State, plan_run

pytestmark = pytest.mark.stack
SOURCES = {s.source_id: s for s in DEFAULT_SOURCES}
TEMPLATE = "t3_stripe_bank_bai2_us01"


def _activate(alice: User, dave: User, resource: str, spec: dict[str, Any]) -> None:
    v = _post(alice, f"/api/v1/{resource}", {"effective_from": "2026-10-01", "spec": spec})
    assert v.status_code == 201, v.text
    body: dict[str, Any] = v.json()
    for verb, who in (("submit", alice), ("approve", dave), ("activate", dave)):
        r = _post(who, f"/api/v1/{resource}/{body['config_id']}/versions/{body['version']}:{verb}", etag=body["etag"])
        assert r.status_code == 200, r.text
        body = r.json()
    assert body["status"] == "active"


def _settled(user: User, run_id: str) -> dict[str, Any] | None:
    run: dict[str, Any] = user.http.get(f"/api/v1/matching/runs/{run_id}").json()
    return run if run["status"] != "running" else None


def _match(alice: User, match_set_id: str) -> dict[str, Any]:
    started = _post(alice, "/api/v1/matching/runs", {"match_set_id": match_set_id, "entity_id": "US01"})
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]
    settled: dict[str, Any] = wait_until(lambda: _settled(alice, run_id), 600, interval=2, what="the matching run")
    return settled


def test_a_match_set_runs_on_the_stack_as_the_reference_matcher_decides_and_a_rerun_writes_nothing() -> None:
    alice, carol, dave = User("alice"), User("carol"), User("dave")
    suffix = uuid.uuid4().hex[:8]
    template = BY_ID[TEMPLATE]
    renamed: dict[str, DataSource] = {}
    for binding in template.sources:
        spec = SOURCES[binding.source_id].model_dump(mode="json") | {"source_id": f"{binding.source_id[:12]}_{suffix}"}
        _activate(alice, dave, "data-sources", spec)
        renamed[binding.source_id] = DataSource.model_validate(spec)
    spec = template.model_dump(mode="json") | {"match_set_id": f"t3_{suffix}"}
    spec["sources"] = [b | {"source_id": renamed[b["source_id"]].source_id} for b in spec["sources"]]
    _activate(alice, dave, "match-sets", spec)
    match_set = MatchSet.model_validate(spec)
    _rates_in_the_lake(alice)  # the generator's tiny data, written once

    first = _match(alice, match_set.match_set_id)
    assert first["status"] == "succeeded", first
    rows = generate(11, PROFILES["tiny"], "e2e", tokenizer=Tokenizer(TEST_KEY)).rows
    landing = [SourceRows(s, rows[s.landing_table], 0) for s in renamed.values()]
    at = datetime.fromisoformat(first["requested_at"]).astimezone(UTC)
    expected = plan_run(match_set, "US01", landing, State(), run_id="e2e", at=at, as_of=at.date(), calendars=CALENDARS)
    assert first["digest"] == expected.totals["digest"]
    assert (first["items"], first["matched"], first["open"]) == (
        expected.totals["items"],
        expected.totals["matched"],
        expected.totals["open"],
    )
    assert first["totals"]["groups"] == expected.totals["groups"]
    assert first["items"] > 0

    again = _match(alice, match_set.match_set_id)
    assert again["status"] == "succeeded", again
    assert again["totals"]["rows"] == dict.fromkeys(again["totals"]["rows"], 0)
    assert again["totals"]["held"] == expected.totals["matched"]

    listed = dave.http.get(f"/api/v1/matching/runs?entity_id=US01&match_set_id={match_set.match_set_id}").json()
    assert [r["run_id"] for r in listed["items"]] == [again["run_id"], first["run_id"]]
    assert carol.http.get("/api/v1/matching/runs").status_code == 403  # no entities, no matching.read
