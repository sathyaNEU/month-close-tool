"""Lists paged end to end (Stage 12a): what grows with people or time comes a page at a time, in a fixed order, found
on the server, and a cursor only continues the list and the person it was given for.

- **People and their roles:** ``/users`` and ``/role-assignments``, searched by a part of an id, a name, a role or a
  scope, with the search's own wildcards taken literally.
- **An access review's items,** each caller's visible ones, with the undecided ones on their own.
- **A person's notifications and delegations,** and the runs and erasures, newest first.
- **Counts:** Home's tiles count journals without loading them, and say when there are more than the cap.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import h
from sqlalchemy import Engine, text

from close_app.routers import journals

pytestmark = pytest.mark.pg

ADMIN, CONTROLLER_US = "admin-1", "controller-us"


def _seed_people(admin_engine: Engine, n: int) -> None:
    """``n`` people, each an auditor in US01, every third a config author in EU01 too, and named."""
    with admin_engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO role_assignments (assignment_id, user_id, role, scope, granted_by) "
                "SELECT gen_random_uuid(), 'u' || lpad(i::text, 4, '0'), 'auditor', 'US01', 'seed' "
                "FROM generate_series(1, :n) AS i"
            ),
            {"n": n},
        )
        tx.execute(
            text(
                "INSERT INTO role_assignments (assignment_id, user_id, role, scope, granted_by) "
                "SELECT gen_random_uuid(), 'u' || lpad(i::text, 4, '0'), 'config_author', 'EU01', 'seed' "
                "FROM generate_series(3, :n, 3) AS i"
            ),
            {"n": n},
        )
        tx.execute(
            text(
                "INSERT INTO people (user_id, email, display_name) "
                "SELECT 'u' || lpad(i::text, 4, '0'), 'u' || i || '@example.com', 'Person ' || i "
                "FROM generate_series(1, :n) AS i"
            ),
            {"n": n},
        )


def _active(engine: Engine, *scopes: str) -> int:
    """Assignments active before a test seeds its own (the fixtures grant a few), in those scopes or anywhere."""
    sql = "SELECT count(*) FROM role_assignments WHERE revoked_at IS NULL"
    with engine.connect() as conn:
        if scopes:
            return int(conn.execute(text(sql + " AND scope = ANY (:s)"), {"s": list(scopes)}).scalar_one())
        return int(conn.execute(text(sql)).scalar_one())


def _all(client: TestClient, url: str, user: str, **query: Any) -> list[dict[str, Any]]:
    """Every item of a list, page after page; each page is at most the limit asked for."""
    found: list[dict[str, Any]] = []
    cursor = None
    while True:
        page = client.get(url, params={**query, **({"cursor": cursor} if cursor else {})}, headers=h(user))
        assert page.status_code == 200, page.text
        body = page.json()
        assert len(body["items"]) <= query.get("limit", 10_000)
        found += body["items"]
        cursor = body["next_cursor"]
        if cursor is None:
            return found


def test_role_assignments_come_a_page_at_a_time_in_order_and_whole(
    client: TestClient, engine: Engine, admin_engine: Engine
) -> None:
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    before = _active(engine)
    _seed_people(admin_engine, 150)
    first = client.get("/api/v1/role-assignments", params={"limit": 40}, headers=h(ADMIN)).json()
    assert len(first["items"]) == 40
    assert first["next_cursor"] is not None
    every = _all(client, "/api/v1/role-assignments", ADMIN, limit=40)
    keys = [(a["user_id"], a["role"], a["scope"]) for a in every]
    assert keys == sorted(keys)
    assert len(keys) == len(set(keys)) == before + 150 + 50  # what was there, the seeded and their authors


def test_a_search_finds_ids_names_roles_and_scopes_and_takes_its_wildcards_literally(
    client: TestClient, engine: Engine, admin_engine: Engine
) -> None:
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    _seed_people(admin_engine, 30)
    url = "/api/v1/role-assignments"
    others = {a["role"] for a in _all(client, url, ADMIN) if not a["user_id"].startswith("u0")}
    assert {a["user_id"] for a in _all(client, url, ADMIN, q="u001")} == {f"u{i:04d}" for i in range(10, 20)}
    assert {a["user_id"] for a in _all(client, url, ADMIN, q="person 7")} == {"u0007"}  # by name, any case
    assert len(_all(client, url, ADMIN, q="config_author")) == 10  # by role: every third of thirty
    assert {a["scope"] for a in _all(client, url, ADMIN, q="EU01")} == {"EU01"}
    assert _all(client, url, ADMIN, q="u%") == []  # "%" is a character searched for, not a wildcard
    underscored = _all(client, url, ADMIN, q="_")  # "_" too: roles with one in their names, not every row
    assert {a["role"] for a in underscored} == {"config_author"} | {r for r in others if "_" in r}
    assert all("_" in a["role"] for a in underscored)
    users = _all(client, "/api/v1/users", ADMIN, q="Person 2", limit=4)
    assert [u["user_id"] for u in users] == ["u0002", *(f"u{i:04d}" for i in range(20, 30))]
    assert next(u for u in users if u["user_id"] == "u0021")["roles"] == [
        ["auditor", "US01"],
        ["config_author", "EU01"],
    ]


def test_a_cursor_continues_only_its_own_list_for_its_own_person(
    client: TestClient, engine: Engine, admin_engine: Engine
) -> None:
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assign(engine, "admin-2", "platform_admin", "GLOBAL")
    _seed_people(admin_engine, 20)
    cursor = client.get("/api/v1/role-assignments", params={"limit": 5}, headers=h(ADMIN)).json()["next_cursor"]
    for user, query in (("admin-2", {}), (ADMIN, {"q": "u00"}), (ADMIN, {"user_id": "u0001"})):
        refused = client.get("/api/v1/role-assignments", params={"cursor": cursor, **query}, headers=h(user))
        assert refused.status_code == 422, (user, query)
    other = client.get("/api/v1/users", params={"cursor": cursor}, headers=h(ADMIN))
    assert other.status_code == 422  # another list's


def test_an_access_reviews_items_come_a_page_at_a_time_and_each_sees_their_own(
    client: TestClient, engine: Engine, admin_engine: Engine
) -> None:
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assign(engine, CONTROLLER_US, "controller", "US01")
    us, eu = _active(engine, "US01"), _active(engine, "EU01")  # the controller's and the fixtures' grants
    _seed_people(admin_engine, 120)
    opened = client.post(
        "/api/v1/access-reviews", json={"scopes": ["US01", "EU01"], "due_on": "2026-12-31"}, headers=h(ADMIN)
    )
    assert opened.status_code == 201, opened.text
    review = opened.json()
    assert (len(review["items"]), review["undecided"]) == (100, us + eu + 120 + 40)  # the first page; all open
    url = f"/api/v1/access-reviews/{review['review_id']}"
    seen = _all(client, url, ADMIN, limit=50)
    assert len(seen) == us + eu + 160
    keys = [(i["scope"], i["user_id"], i["role"]) for i in seen]
    assert keys == sorted(keys)
    theirs = _all(client, url, CONTROLLER_US, limit=50)
    assert {i["scope"] for i in theirs} == {"US01"}  # a controller sees their entity's items only
    assert len(theirs) == us + 120
    item = next(i for i in theirs if i["user_id"] != CONTROLLER_US)  # nobody decides their own
    decided = client.post(
        f"{url}/items/{item['assignment_id']}:decide", json={"decision": "keep"}, headers=h(CONTROLLER_US)
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["undecided"] == us + eu + 160 - 1
    undecided = _all(client, url, CONTROLLER_US, limit=50, undecided="true")
    assert len(undecided) == us + 120 - 1
    assert item["assignment_id"] not in {i["assignment_id"] for i in undecided}


def test_notifications_page_unread_first_then_newest(client: TestClient, engine: Engine) -> None:
    with engine.begin() as tx:
        for i in range(25):
            tx.execute(
                text(
                    "INSERT INTO notifications (notification_id, user_id, kind, dedup_key, entity_id, message, "
                    "created_at, read_at) VALUES (:id, 'reader', 'reminder', :k, 'US01', :k, "
                    "now() - make_interval(mins => :i), CASE WHEN :read THEN now() END)"
                ),
                {"id": uuid.uuid4(), "k": f"note-{i}", "i": i, "read": i % 2 == 0},
            )
    seen = _all(client, "/api/v1/notifications", "reader", limit=4)
    assert len(seen) == 25
    unread = [n for n in seen if n["read_at"] is None]
    assert seen[: len(unread)] == unread  # every unread one before any read one
    assert [n["message"] for n in unread] == [f"note-{i}" for i in range(1, 25, 2)]  # newest first


def test_delegations_page_newest_first(client: TestClient, engine: Engine, admin_engine: Engine) -> None:
    with admin_engine.begin() as tx:
        for i in range(7):
            tx.execute(
                text(
                    "INSERT INTO delegations (delegation_id, delegator, delegate, entity_ids, starts_on, ends_on, "
                    "created_by, created_at) VALUES (gen_random_uuid(), :a, :b, ARRAY['US01'], '2026-12-01', "
                    "'2026-12-31', 'x', now() - make_interval(mins => :i))"
                ),
                {"a": "giver" if i % 2 else "other", "b": "other" if i % 2 else "giver", "i": i},
            )
    seen = _all(client, "/api/v1/delegations", "giver", limit=2)
    assert len(seen) == 7
    assert [d["created_at"] for d in seen] == sorted((d["created_at"] for d in seen), reverse=True)


def test_erasures_page_newest_first(client: TestClient, engine: Engine) -> None:
    assign(engine, "officer", "privacy_officer", "GLOBAL")
    with engine.begin() as tx:
        for i in range(5):
            tx.execute(
                text(
                    "INSERT INTO pii_erasures (run_id, requested_by, requested_at, case_ref, tokens, status) "
                    "VALUES (gen_random_uuid(), 'officer', now() - make_interval(mins => :i), 'DSR-2026-0042', "
                    "ARRAY[:t], 'running')"
                ),
                {"i": i, "t": "pii_" + f"{i:032x}"},
            )
    seen = _all(client, "/api/v1/personal-data/erasures", "officer", limit=2)
    assert len(seen) == 5
    assert [e["requested_at"] for e in seen] == sorted((e["requested_at"] for e in seen), reverse=True)


def test_homes_counts_need_no_journals_loaded(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from journalkit import PREPARER, create, open_period, set_up

    set_up(engine)
    open_period(engine)
    for _ in range(3):
        create(client)
    counted = client.get("/api/v1/journal-counts", params={"mine": "true", "status": "draft"}, headers=h(PREPARER))
    assert counted.json() == {"count": 3, "capped": False}
    monkeypatch.setattr(journals, "COUNT_CAP", 2)
    capped = client.get("/api/v1/journal-counts", params={"mine": "true", "status": "draft"}, headers=h(PREPARER))
    assert capped.json() == {"count": 2, "capped": True}
    awaiting = client.get("/api/v1/journal-counts", params={"awaiting": "me"}, headers=h(PREPARER))
    assert awaiting.json() == {"count": 0, "capped": False}
