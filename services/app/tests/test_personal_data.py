"""Personal data through the app (Stage 11d, ADR-0027).

- **Reveal.** A pii_viewer turns tokens back into values in a scope they hold ``pii.read`` in, and only for tokens
  seen there. Every reveal is audited before its answer leaves, with the tokens and never a value.
- **Search.** A part of a value finds the tokens whose values contain it, in the scope; the audit event names the
  tokens found and never the text searched for.
- **Erasure.** A privacy officer at GLOBAL starts the erase job with tokens only; erasures take turns; the job's
  result settles the record, and a token erased is missing from the next reveal.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from apptestkit import assign, described
from fastapi.testclient import TestClient
from journalkit import CONTROLLER, h
from sqlalchemy import Engine, text

from close_app import api_models, pii
from close_app.context import AppContext
from close_contracts.personal import TEST_KEY, token
from close_platform.compute.base import JobStatus
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.query.vault import ReferenceVault

pytestmark = pytest.mark.pg

PD = "/api/v1/personal-data"
SELLER, BUYER, TEXT = (token(TEST_KEY, v) for v in ("SUS01000001", "BUS01000001", "REFUND J SMITH 0012"))
VALUES = ("SUS01000001", "BUS01000001", "REFUND J SMITH 0012")
VIEWER, OFFICER = "pii-viewer", "privacy-officer"


@pytest.fixture
def relay(ctx: AppContext) -> Relay:
    return Relay(ctx.engine, ctx.coordinator.handlers(), instance_id="test-relay")


def _events(engine: Engine, action: str) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT actor, outcome, entity_ids, target, payload FROM audit_events WHERE action = :a ORDER BY seq"),
            {"a": action},
        ).mappings()
        return [dict(r) for r in rows]


def _no_value_in(events: list[dict[str, Any]]) -> bool:
    written = json.dumps([e["payload"] for e in events])
    return not any(v in written for v in (*VALUES, "SMITH"))


def reveal(client: TestClient, user: str, scope: str, *tokens: str, case: str = "DSR-2026-0042") -> Any:
    return client.post(f"{PD}/reveal", json={"scope": scope, "tokens": list(tokens), "case": case}, headers=h(user))


def test_a_viewer_reveals_only_the_tokens_seen_in_their_scope_and_each_reveal_is_audited_with_tokens(
    client: TestClient, engine: Engine
) -> None:
    assign(engine, VIEWER, "pii_viewer", "US01")
    got = reveal(client, VIEWER, "US01", SELLER, BUYER, TEXT, SELLER)
    assert got.status_code == 200, got.text
    body = described(api_models.Revealed, got.json())
    assert {(i["token"], i["value"]) for i in body["items"]} == {(SELLER, "SUS01000001"), (BUYER, "BUS01000001")}
    assert body["missing"] == [TEXT]  # a bank line's text belongs to no entity: GLOBAL only
    assert got.headers["cache-control"] == "no-store"
    (event,) = _events(engine, "pii.read")
    assert (event["actor"], event["entity_ids"], event["target"]) == (VIEWER, ["US01"], "pii:US01")
    assert event["payload"]["asked"] == [SELLER, BUYER, TEXT]
    assert sorted(event["payload"]["revealed"]) == sorted([SELLER, BUYER])
    assert event["payload"]["case"] == "DSR-2026-0042"
    assert _no_value_in(_events(engine, "pii.read"))
    assign(engine, "global-viewer", "pii_viewer", "GLOBAL")
    text_only = reveal(client, "global-viewer", "GLOBAL", SELLER, TEXT).json()
    assert ([i["value"] for i in text_only["items"]], text_only["missing"]) == (["REFUND J SMITH 0012"], [SELLER])


def test_revealing_needs_pii_read_in_the_scope_and_a_refusal_is_audited(client: TestClient, engine: Engine) -> None:
    assign(engine, CONTROLLER, "controller", "US01")  # sees US01's books, not its people
    denied = reveal(client, CONTROLLER, "US01", SELLER)
    assert denied.status_code == 403
    assign(engine, "eu-viewer", "pii_viewer", "EU01")
    assert reveal(client, "eu-viewer", "US01", SELLER).status_code == 404  # US01 isn't visible to them
    assert reveal(client, "eu-viewer", "GLOBAL", TEXT).status_code == 403  # GLOBAL needs pii.read at GLOBAL
    eu = reveal(client, "eu-viewer", "EU01", SELLER).json()  # the seller was seen in EU01 too
    assert [i["value"] for i in eu["items"]] == ["SUS01000001"]
    refused = [e for e in _events(engine, "pii.read") if e["outcome"] == "denied"]
    assert [e["actor"] for e in refused] == [CONTROLLER, "eu-viewer"]
    assert _events(engine, "pii.read")[-1]["outcome"] == "ok"


def test_a_request_must_name_its_case_and_well_formed_tokens(client: TestClient, engine: Engine) -> None:
    assign(engine, VIEWER, "pii_viewer", "US01")
    for case in ("x", "Jane Doe, 12 High Street", "a" * 81):  # too short, a person's details, too long
        assert reveal(client, VIEWER, "US01", SELLER, case=case).status_code == 422
    assert reveal(client, VIEWER, "US01", SELLER.upper()).status_code == 422
    assert reveal(client, VIEWER, "US01", *[f"pii_{n:032x}" for n in range(101)]).status_code == 422
    assert reveal(client, VIEWER, "US01").status_code == 422
    assert _events(engine, "pii.read") == []  # nothing was read, so nothing was disclosed


def test_a_search_finds_tokens_by_part_of_a_value_and_its_record_never_holds_the_text(
    client: TestClient, engine: Engine
) -> None:
    assign(engine, VIEWER, "pii_viewer", "US01")
    found = client.post(
        f"{PD}/search", json={"scope": "US01", "value": "01000001", "case": "DSR-2026-0042"}, headers=h(VIEWER)
    )
    assert found.status_code == 200, found.text
    body = described(api_models.Found, found.json())
    assert {i["token"] for i in body["items"]} == {SELLER, BUYER}
    assert body["limited"] is False
    short = client.post(f"{PD}/search", json={"scope": "US01", "value": "S01", "case": "C-1"}, headers=h(VIEWER))
    assert short.status_code == 422
    (event,) = _events(engine, "pii.search")
    assert sorted(event["payload"]["found"]) == sorted([SELLER, BUYER])
    assert "01000001" not in json.dumps(event["payload"])


def erase(client: TestClient, user: str, *tokens: str, key: str | None = None) -> Any:
    headers = h(user) | ({"Idempotency-Key": key} if key else {})
    return client.post(f"{PD}/erasures", json={"tokens": list(tokens), "case": "DSR-2026-0042"}, headers=headers)


def settle(
    relay: Relay,
    ctx: AppContext,
    fake: FakeComputeBackend,
    run_id: str,
    result: dict[str, Any] | None,
    status: JobStatus,
) -> dict[str, Any]:
    relay.run_once()
    ext = fake.by_token[next(t for t in fake.by_token if uuid.UUID(run_id).hex in t)]
    fake.advance(ext, status, result=result)
    assert ctx.coordinator.poll() == 1
    assert pii.reconcile(ctx.engine) == 1
    found = ctx.engine.connect()
    with found as conn:
        return dict(
            conn.execute(text("SELECT * FROM pii_erasures WHERE run_id = :id"), {"id": run_id}).mappings().one()
        )


def test_an_officer_erases_tokens_through_the_erase_job_one_erasure_at_a_time(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay, vault: ReferenceVault
) -> None:
    assign(engine, VIEWER, "pii_viewer", "GLOBAL")
    assign(engine, "us-officer", "privacy_officer", "US01")
    assign(engine, OFFICER, "privacy_officer", "GLOBAL")
    assign(engine, OFFICER, "pii_viewer", "US01")
    assert erase(client, VIEWER, SELLER).status_code == 403  # a viewer can't erase
    assert erase(client, "us-officer", SELLER).status_code == 403  # erasing deletes every scope's rows: GLOBAL only
    started = erase(client, OFFICER, SELLER, BUYER, key="erasure-0001")
    assert started.status_code == 202, started.text
    run = described(api_models.PiiErasure, started.json())
    assert (run["status"], run["tokens"], run["requested_by"]) == ("running", [SELLER, BUYER], OFFICER)
    assert erase(client, OFFICER, SELLER, BUYER, key="erasure-0001").json()["run_id"] == run["run_id"]  # replayed
    assert erase(client, OFFICER, TEXT).status_code == 409  # erasures take turns
    relay.run_once()
    ext = fake.by_token[next(t for t in fake.by_token if uuid.UUID(run["run_id"]).hex in t)]
    params = dict(fake.runs[ext].spec.params)
    assert (params["tokens"], params["lease_resource"]) == (f"{SELLER},{BUYER}", "pii:vault")
    vault.erase([SELLER, BUYER])  # what the job does to the vault
    done = settle(
        relay, ctx, fake, run["run_id"], {"job": "pii_erase", "fenced": False, "deleted_rows": 3}, JobStatus.SUCCEEDED
    )
    assert (done["status"], done["deleted_rows"], done["failure"]) == ("erased", 3, None)
    gone = reveal(client, OFFICER, "US01", SELLER, BUYER).json()
    assert (gone["items"], gone["missing"]) == ([], [SELLER, BUYER])  # the tokens stay in the books; no way back
    denied, denied_too, asked = _events(engine, "pii.erase")
    assert (denied["outcome"], denied_too["outcome"], asked["outcome"]) == ("denied", "denied", "ok")
    assert (asked["actor"], asked["payload"]["tokens"]) == (OFFICER, [SELLER, BUYER])
    (settled,) = _events(engine, "pii.erased")
    assert (settled["actor"], settled["payload"]["deleted_rows"]) == ("system:pii", 3)
    listed = described(api_models.PiiErasureList, client.get(f"{PD}/erasures", headers=h(OFFICER)).json())
    assert [e["run_id"] for e in listed["items"]] == [run["run_id"]]
    assert client.get(f"{PD}/erasures/{run['run_id']}", headers=h(OFFICER)).json()["status"] == "erased"
    assert client.get(f"{PD}/erasures", headers=h(VIEWER)).status_code == 403
    assert erase(client, OFFICER, TEXT).status_code == 202  # the lease is free again


def test_an_erase_job_that_fails_or_reports_nothing_leaves_a_failed_record(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay
) -> None:
    assign(engine, OFFICER, "privacy_officer", "GLOBAL")
    first = erase(client, OFFICER, SELLER).json()
    failed = settle(relay, ctx, fake, first["run_id"], None, JobStatus.FAILED)
    assert failed["status"] == "failed"
    assert failed["deleted_rows"] is None
    second = erase(client, OFFICER, SELLER).json()
    silent = settle(relay, ctx, fake, second["run_id"], {"job": "pii_erase", "fenced": True}, JobStatus.SUCCEEDED)
    assert silent["status"] == "failed"  # fenced: another attempt owned the vault
    assert [e["payload"]["deleted_rows"] for e in _events(engine, "pii.failed")] == [None, None]


def test_without_a_read_path_there_is_no_reveal(client: TestClient, engine: Engine, ctx: AppContext) -> None:
    assign(engine, VIEWER, "pii_viewer", "US01")
    ctx.vault = None
    gone = reveal(client, VIEWER, "US01", SELLER)
    assert (gone.status_code, gone.json()["title"]) == (503, "The vault can't be read here")
    assert _events(engine, "pii.read") == []
