"""What the governance screens read (Stage 9c): a configuration version's allowed actions, the audit log newest first,
the audit chain verified a slice at a time, people found by name, and every governance answer as described."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from apptestkit import assign, described
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import Engine, text

from close_app import api_models, audit, identity
from close_contracts.default_sources import BY_ID as SOURCES

pytestmark = pytest.mark.pg

AUTHOR, APPROVER, AUDITOR, LOCAL_AUDITOR, ADMIN, STRANGER = "2001", "2002", "2003", "2004", "2005", "2006"


@pytest.fixture
def people(engine: Engine) -> None:
    assign(engine, AUTHOR, "config_author", "GLOBAL")
    assign(engine, APPROVER, "config_approver", "GLOBAL")
    assign(engine, AUDITOR, "auditor", "GLOBAL")
    assign(engine, LOCAL_AUDITOR, "auditor", "US01")
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    for user_id, name in (
        (AUTHOR, "Ada Author"),
        (APPROVER, "Amir Approver"),
        (AUDITOR, "Aud Itor"),
        (LOCAL_AUDITOR, "Lou Cal"),
        (ADMIN, "Adm In"),
        (STRANGER, "Ali_ce% Stranger"),  # signed in once, no role yet
    ):
        identity.remember(engine, user_id, f"{user_id}@example.com", name)


def h(user: str, *, if_match: str | None = None) -> dict[str, str]:
    headers = {"X-Forwarded-User": user, "X-Forwarded-Email": f"{user}@example.com"}
    headers["Idempotency-Key"] = f"key-{uuid.uuid4()}"
    return headers | ({"If-Match": if_match} if if_match else {})


def _step(client: TestClient, version: dict[str, Any], verb: str, user: str) -> dict[str, Any]:
    url = f"/api/v1/data-sources/{version['config_id']}/versions/{version['version']}:{verb}"
    r = client.post(url, headers=h(user, if_match=version["etag"]))
    assert r.status_code == 200, r.text
    out: dict[str, Any] = described(api_models.ConfigVersion, r.json())
    return out


def _seen(client: TestClient, version: dict[str, Any], user: str) -> list[str]:
    url = f"/api/v1/data-sources/{version['config_id']}/versions/{version['version']}"
    r = client.get(url, headers=h(user))
    assert r.status_code == 200, r.text
    actions: list[str] = described(api_models.ConfigVersion, r.json())["allowed_actions"]
    return actions


def test_a_configuration_version_says_what_each_caller_may_do(client: TestClient, people: None) -> None:
    spec = SOURCES[sorted(SOURCES)[0]].model_dump(mode="json")
    r = client.post("/api/v1/data-sources", json={"effective_from": "2026-10-01", "spec": spec}, headers=h(AUTHOR))
    assert r.status_code == 201, r.text
    v = described(api_models.ConfigVersion, r.json())
    assert (v["allowed_actions"], _seen(client, v, APPROVER), _seen(client, v, AUDITOR)) == (["edit", "submit"], [], [])
    v = _step(client, v, "submit", AUTHOR)
    assert (_seen(client, v, AUTHOR), _seen(client, v, APPROVER)) == ([], ["approve", "reject"])
    v = _step(client, v, "approve", APPROVER)
    assert (_seen(client, v, AUTHOR), _seen(client, v, APPROVER)) == ([], ["activate"])
    v = _step(client, v, "activate", APPROVER)
    assert (_seen(client, v, AUTHOR), _seen(client, v, APPROVER)) == ([], ["retire"])
    listed = client.get("/api/v1/data-sources", headers=h(APPROVER)).json()
    [mine] = [i for i in described(api_models.ConfigVersionList, listed)["items"] if i["config_id"] == v["config_id"]]
    assert mine["allowed_actions"] == ["retire"]
    versions = client.get(f"/api/v1/data-sources/{v['config_id']}/versions", headers=h(AUTHOR)).json()
    assert [x["status"] for x in described(api_models.ConfigVersionList, versions)["items"]] == ["active"]


def _events(engine: Engine, n: int) -> None:
    with engine.begin() as tx:
        for i in range(n):
            audit.append(tx, audit.Event("tester", "test.event", entity_ids=("US01",), target=f"thing:{i}"))


def test_the_audit_log_pages_newest_first(client: TestClient, engine: Engine, people: None) -> None:
    _events(engine, 5)
    first = described(
        api_models.AuditEventList, client.get("/api/v1/audit-events?before=999&limit=3", headers=h(AUDITOR)).json()
    )
    seqs = [e["seq"] for e in first["items"]]
    assert (seqs, len(seqs)) == (sorted(seqs, reverse=True), 3)
    rest = client.get(f"/api/v1/audit-events?before={first['next_before']}&limit=3", headers=h(AUDITOR)).json()
    every = seqs + [e["seq"] for e in rest["items"]]
    oldest = client.get("/api/v1/audit-events?limit=500", headers=h(AUDITOR)).json()["items"]
    assert every == [e["seq"] for e in reversed(oldest)][: len(every)]
    assert client.get("/api/v1/audit-events?after=1&before=5", headers=h(AUDITOR)).status_code == 422


def _verify_in_slices(client: TestClient, user: str, limit: int) -> list[dict[str, Any]]:
    slices, after, prev = [], 0, ""
    while True:
        query = f"after={after}&limit={limit}" + (f"&prev={prev}" if prev else "")
        r = client.get(f"/api/v1/audit-chain/verification?{query}", headers=h(user))
        assert r.status_code == 200, r.text
        part = described(api_models.ChainVerification, r.json())
        slices.append(part)
        if part["done"] or not part["ok"]:
            return slices
        after, prev = part["checked_to"], part["prev"]


def test_the_chain_is_verified_a_slice_at_a_time(
    client: TestClient, engine: Engine, admin_engine: Engine, people: None
) -> None:
    _events(engine, 7)
    head = int(audit.verify(engine.connect()).head_seq)
    slices = _verify_in_slices(client, AUDITOR, limit=3)
    assert [s["checked_to"] for s in slices] == [min(head, n) for n in range(3, head + 3, 3)]
    assert ({s["ok"] for s in slices}, slices[-1]["done"], sum(s["events"] for s in slices)) == ({True}, True, head)
    with admin_engine.begin() as tx:
        tx.execute(text("UPDATE audit_events SET actor = 'someone else' WHERE seq = :s"), {"s": head - 1})
    broken = _verify_in_slices(client, AUDITOR, limit=3)
    assert (broken[-1]["ok"], broken[-1]["first_bad_seq"]) == (False, head - 1)
    assert not audit.verify(engine.connect()).ok  # the command line's whole check agrees
    assert client.get("/api/v1/audit-chain/verification?after=2", headers=h(AUDITOR)).status_code == 422  # no prev
    beyond = client.get(f"/api/v1/audit-chain/verification?after={head + 5}&prev={'0' * 64}", headers=h(AUDITOR))
    assert beyond.status_code == 422
    assert client.get("/api/v1/audit-chain/verification", headers=h(LOCAL_AUDITOR)).status_code == 403  # not GLOBAL


def test_people_are_found_by_name_email_or_id_among_those_the_caller_may_see(client: TestClient, people: None) -> None:
    def found(q: str, user: str) -> list[str]:
        r = client.get("/api/v1/people", params={"q": q}, headers=h(user))
        assert r.status_code == 200, r.text
        return [p["user_id"] for p in described(api_models.PersonList, r.json())["items"]]

    assert found("approver", AUTHOR) == [APPROVER]  # by name, case aside
    assert found("2003@example", AUTHOR) == [AUDITOR]  # by email
    assert found("stranger", AUTHOR) == []  # no role anywhere yet: only an access administrator finds them
    assert found("stranger", ADMIN) == [STRANGER]
    assert found("_ce%", ADMIN) == [STRANGER]  # wildcards are taken literally
    assert found("e%", ADMIN) == [STRANGER]  # a % matches only a %
    assert client.get("/api/v1/people", params={"q": "a"}, headers=h(ADMIN)).status_code == 422  # too short
    both = client.get("/api/v1/people", params={"q": "ada", "ids": AUTHOR}, headers=h(ADMIN))
    assert (both.status_code, client.get("/api/v1/people", headers=h(ADMIN)).status_code) == (422, 422)


def test_every_governance_answer_is_as_described(client: TestClient, people: None) -> None:
    checks: list[tuple[type[BaseModel], Any]] = [
        (api_models.RoleList, client.get("/api/v1/roles", headers=h(ADMIN)).json()),
        (api_models.UserList, client.get("/api/v1/users", headers=h(ADMIN)).json()),
        (api_models.AssignmentList, client.get("/api/v1/role-assignments", headers=h(ADMIN)).json()),
    ]
    granted = client.post(
        "/api/v1/role-assignments", json={"user_id": STRANGER, "role": "auditor", "scope": "US01"}, headers=h(ADMIN)
    )
    assert granted.status_code == 201, granted.text
    checks.append((api_models.Assignment, granted.json()))
    revoked = client.post(f"/api/v1/role-assignments/{granted.json()['assignment_id']}:revoke", headers=h(ADMIN))
    checks.append((api_models.RevokedAssignment, revoked.json()))
    for model, answer in checks:
        described(model, answer)
