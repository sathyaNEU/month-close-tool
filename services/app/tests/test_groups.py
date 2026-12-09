"""Roles granted to groups (Stage 13a, ADR-0028).

- **A group's grant gives its members the role in its scope,** at their next request, and revoking it takes the role
  away at the next.
- **A person's groups are read with their own token** and cached for every instance: fresh for a while, standing a
  day when they can't be read again, then none. Without a token, or with one naming someone else, a person holds only
  their own grants.
- **Separation of duties counts a role however it is held,** and nobody grants or reviews their own group's access.
- **Who holds a role** (reminders, approvers) counts the people whose cached groups carry it.
- **Access reviews keep or revoke group grants,** with the members the app knows of.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import PREPARER, body, create, moved, open_period, set_up
from sqlalchemy import Engine, text

from close_app import groups as groups_module
from close_app.context import build_context
from close_app.groups import GroupsRefusedError, GroupsUnavailableError, Identity, Memberships, Read
from close_app.journals import tasks
from close_app.main import create_app
from close_app.settings import Settings
from close_platform.compute.fake import FakeComputeBackend

pytestmark = pytest.mark.pg

ADMIN, MEMBER, OTHER, REVIEWER = "group-admin", "member-1", "member-2", "reviewer-1"
GROUPS = {ADMIN: {"Platform Admins"}, MEMBER: {"Finance US"}, OTHER: {"Finance EU"}, REVIEWER: {"Reviewers"}}


class Directory:
    """The workspace's identity endpoint, as a test plays it: each person's token gives their email and groups."""

    def __init__(self) -> None:
        self.people: dict[str, tuple[str, set[str]]] = {f"tok-{u}": (f"{u}@x", set(g)) for u, g in GROUPS.items()}
        self.calls = 0
        self.down = False

    def identity(self, token: str) -> Identity:
        self.calls += 1
        if self.down or token not in self.people:
            raise GroupsUnavailableError("the identity endpoint is down")
        name, groups = self.people[token]
        return Identity(name, frozenset(groups))


def h(user: str, *, token: bool = True, etag: str | None = None) -> dict[str, str]:
    headers = {"X-Forwarded-User": user, "X-Forwarded-Email": f"{user}@x", "Idempotency-Key": f"k-{uuid.uuid4()}"}
    return (
        headers | ({"X-Forwarded-Access-Token": f"tok-{user}"} if token else {}) | ({"If-Match": etag} if etag else {})
    )


@pytest.fixture
def directory() -> Directory:
    return Directory()


@pytest.fixture
def gclient(engine: Engine, settings: Settings, directory: Directory) -> Iterator[TestClient]:
    ctx = build_context(settings, engine=engine, compute=FakeComputeBackend(), groups=directory)
    with TestClient(create_app(context=ctx)) as c:
        yield c


def grant(client: TestClient, group: str, role: str, scope: str, by: str = ADMIN) -> Any:
    return client.post(
        "/api/v1/group-role-assignments", json={"group": group, "role": role, "scope": scope}, headers=h(by)
    )


def test_a_groups_grant_gives_its_members_the_role_in_its_scope_and_revoking_takes_it(
    gclient: TestClient, engine: Engine
) -> None:
    set_up(engine)
    open_period(engine)
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    granted = grant(gclient, "Finance US", "journal_preparer", "US01")
    assert granted.status_code == 201, granted.text
    me = gclient.get("/api/v1/whoami", headers=h(MEMBER)).json()
    assert ["journal_preparer", "US01"] in me["roles"]
    assert (me["groups"], me["groups_known"], me["via_groups"], me["own_roles"]) == (
        ["Finance US"],
        True,
        [["journal_preparer", "US01", "Finance US"]],
        [],  # none of the member's roles is granted to them directly
    )
    assign(engine, MEMBER, "journal_preparer", "US01")  # held both ways: the person's own grant is shown too
    both = gclient.get("/api/v1/whoami", headers=h(MEMBER)).json()
    assert (both["roles"], both["own_roles"]) == ([["journal_preparer", "US01"]], [["journal_preparer", "US01"]])
    with engine.begin() as tx:
        revoke = "UPDATE role_assignments SET revoked_at = now(), revoked_by = 'test' WHERE user_id = :u"
        tx.execute(text(revoke), {"u": MEMBER})
    made = gclient.post("/api/v1/journals", json=body(), headers=h(MEMBER))
    assert made.status_code == 201, made.text  # acting with the group's role
    assert gclient.post("/api/v1/journals", json=body(), headers=h(OTHER)).status_code in (403, 404)
    listed = gclient.get("/api/v1/group-role-assignments", headers=h(ADMIN)).json()["items"]
    assert [(g["group"], g["role"], g["scope"], g["members_known"]) for g in listed] == [
        ("Finance US", "journal_preparer", "US01", 1)
    ]
    revoked = gclient.post(f"/api/v1/group-role-assignments/{granted.json()['assignment_id']}:revoke", headers=h(ADMIN))
    assert revoked.status_code == 200, revoked.text
    assert gclient.post("/api/v1/journals", json=body(), headers=h(MEMBER)).status_code in (403, 404)
    with engine.connect() as conn:
        actions = conn.execute(text("SELECT action FROM audit_events ORDER BY seq")).scalars().all()
    assert "access.grant_group" in actions
    assert "access.revoke_group" in actions


def test_without_a_token_a_person_holds_only_their_own_grants(gclient: TestClient, engine: Engine) -> None:
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assert grant(gclient, "Finance US", "auditor", "US01").status_code == 201
    assert ["auditor", "US01"] in gclient.get("/api/v1/whoami", headers=h(MEMBER)).json()["roles"]
    plain = gclient.get("/api/v1/whoami", headers=h(MEMBER, token=False)).json()
    assert (plain["roles"], plain["groups"], plain["groups_known"]) == ([], [], False)


def test_groups_are_read_again_after_their_time_and_a_failed_read_stands_only_so_long(
    engine: Engine, directory: Directory
) -> None:
    def of(m: Memberships, user: str = MEMBER, *, with_token: bool = True) -> Read | None:
        return m.of(user, f"{user}@x", f"tok-{user}" if with_token else None)

    first = Memberships(engine, directory)
    assert of(first) == Read(frozenset({"Finance US"}), fresh=True)
    assert of(first) == Read(frozenset({"Finance US"}), fresh=True)
    assert directory.calls == 1  # this instance keeps them while they're fresh
    assert of(Memberships(engine, directory)) == Read(frozenset({"Finance US"}), fresh=True)
    assert directory.calls == 1  # another instance reads the shared cache
    directory.people[f"tok-{MEMBER}"] = (f"{MEMBER}@x", {"Finance US", "Approvers US"})
    assert of(Memberships(engine, directory, ttl_s=0)) == Read(frozenset({"Finance US", "Approvers US"}), fresh=True)
    assert directory.calls == 2  # past their time: read again
    directory.down = True
    down = Memberships(engine, directory, ttl_s=0)
    standing = Read(frozenset({"Finance US", "Approvers US"}), fresh=False)
    assert of(down) == standing  # the last read stands, but isn't fresh: separation of duties won't rely on it
    assert of(down, OTHER) is None  # nothing stands for someone never read
    assert (
        directory.calls == 3
    )  # the endpoint failed once: this instance backs off, the second person waits for nothing
    with engine.begin() as tx:  # the read's own window ends (it was stored with a day to stand)
        tx.execute(
            text(
                "UPDATE group_memberships SET read_at = now() - interval '2 days', "
                "stands_until = now() - interval '1 day' WHERE user_id = :u"
            ),
            {"u": MEMBER},
        )
    assert of(Memberships(engine, directory, ttl_s=0)) is None  # past its window: only the person's own grants
    directory.down = False
    directory.people[f"tok-{OTHER}"] = ("someone-else@x", {"Platform Admins"})
    assert of(Memberships(engine, directory), OTHER) is None  # a token for someone else
    assert of(Memberships(engine, directory), with_token=False) is None  # no token
    assert of(Memberships(engine, None)) is None  # no identity endpoint
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT user_id FROM group_memberships ORDER BY user_id")).scalars().all()
    assert stored == [MEMBER]  # nothing kept for the token that named someone else


def test_a_read_is_kept_only_until_its_own_time_and_a_slower_read_never_overwrites_a_newer(
    engine: Engine, directory: Directory
) -> None:
    """Memory never extends a read's freshness; the database keeps the newest read whatever order they land in."""
    Memberships(engine, directory, stale_s=3600).of(MEMBER, f"{MEMBER}@x", f"tok-{MEMBER}")
    with engine.begin() as tx:  # read nine minutes and a half ago: half a minute left
        tx.execute(
            text("UPDATE group_memberships SET read_at = now() - interval '570 seconds' WHERE user_id = :u"),
            {"u": MEMBER},
        )
        window = tx.execute(
            text("SELECT stands_until - read_at FROM group_memberships WHERE user_id = :u"), {"u": MEMBER}
        ).scalar_one()
    assert window <= timedelta(hours=1) + timedelta(seconds=570)  # the storing instance's standing window, not a day
    later = Memberships(engine, directory)
    assert later.of(MEMBER, f"{MEMBER}@x", f"tok-{MEMBER}") == Read(frozenset({"Finance US"}), fresh=True)
    kept_for = later._known[MEMBER][0] - time.monotonic()
    assert kept_for <= 31  # until the read's own time, never a fresh ten minutes from now
    newest = datetime.now(UTC)
    store = groups_module._STORE
    with engine.begin() as tx:
        tx.execute(store, {"u": "racer", "g": ["New"], "at": newest, "stale": 3600})
        earlier = newest - timedelta(seconds=5)  # a read that began earlier and landed later
        tx.execute(store, {"u": "racer", "g": ["Old"], "at": earlier, "stale": 3600})
        kept = tx.execute(text("SELECT groups FROM group_memberships WHERE user_id = 'racer'")).scalar_one()
    assert kept == ["New"]


def test_a_refused_token_is_that_persons_and_does_not_back_off_everyone(engine: Engine) -> None:
    class Refusing:
        calls = 0

        def identity(self, token: str) -> Identity:
            self.calls += 1
            if token == "tok-bad":
                raise GroupsRefusedError("HTTP 401")
            return Identity(f"{token.removeprefix('tok-')}@x", frozenset({"Finance US"}))

    source = Refusing()
    m = Memberships(engine, source)
    assert m.of("bad", "bad@x", "tok-bad") is None
    assert m.of(MEMBER, f"{MEMBER}@x", f"tok-{MEMBER}") == Read(frozenset({"Finance US"}), fresh=True)
    assert source.calls == 2  # the refusal was the token's, not the endpoint's


def test_nobody_grants_a_role_to_their_own_group_or_without_known_groups(
    gclient: TestClient, engine: Engine, directory: Directory
) -> None:
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    own = grant(gclient, "Platform Admins", "auditor", "GLOBAL")
    assert (own.status_code, own.json()["type"]) == (409, "urn:close:problem:sod-violation")
    unknown = gclient.post(
        "/api/v1/group-role-assignments",
        json={"group": "Finance US", "role": "auditor", "scope": "US01"},
        headers=h(ADMIN, token=False),
    )
    assert (unknown.status_code, unknown.json()["title"]) == (409, "Your groups aren't known")
    assign(engine, MEMBER, "auditor", "US01")  # an auditor may read grants, not make them
    assert grant(gclient, "Finance EU", "auditor", "US01", by=MEMBER).status_code == 403


def test_separation_of_duties_counts_roles_held_through_groups(gclient: TestClient, engine: Engine) -> None:
    set_up(engine)
    open_period(engine)
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    for role in ("journal_preparer", "journal_approver_l1"):
        assert grant(gclient, "Finance US", role, "US01").status_code == 201
    made = gclient.post("/api/v1/journals", json=body(), headers=h(MEMBER)).json()
    submitted = gclient.post(f"/api/v1/journals/{made['journal_id']}:submit", headers=h(MEMBER, etag=made["etag"]))
    assert submitted.status_code == 200, submitted.text
    refused = gclient.post(
        f"/api/v1/journals/{made['journal_id']}:approve", headers=h(MEMBER, etag=submitted.json()["etag"])
    )
    assert (refused.status_code, refused.json()["type"]) == (409, "urn:close:problem:sod-violation")


def test_reminders_find_people_who_hold_a_role_through_a_group(gclient: TestClient, engine: Engine) -> None:
    set_up(engine)
    open_period(engine)
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assert grant(gclient, "Reviewers", "journal_approver_l1", "US01").status_code == 201
    gclient.get("/api/v1/whoami", headers=h(REVIEWER))  # signs in: their groups are read and kept
    waiting = moved(gclient, create(gclient), "submit", PREPARER)
    with engine.connect() as conn:
        since = conn.execute(
            text("SELECT level_since FROM journals WHERE journal_id = :j"), {"j": waiting["journal_id"]}
        ).scalar_one()
    assert tasks.run_reminders(engine, as_of=since + timedelta(hours=25)) >= 1
    with engine.connect() as conn:
        reminded = set(conn.execute(text("SELECT user_id FROM notifications WHERE kind = 'reminder'")).scalars())
    assert REVIEWER in reminded


def test_an_access_review_keeps_or_revokes_group_grants(gclient: TestClient, engine: Engine) -> None:
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assign(engine, REVIEWER, "controller", "US01")  # reviews US01's access
    assert grant(gclient, "Finance US", "journal_preparer", "US01").status_code == 201
    gclient.get("/api/v1/whoami", headers=h(MEMBER))  # a member signs in: the review shows one known member
    opened = gclient.post("/api/v1/access-reviews", json={"scopes": ["US01"], "due_on": "2026-12-31"}, headers=h(ADMIN))
    assert opened.status_code == 201, opened.text
    review = opened.json()
    (item,) = review["group_items"]
    assert (item["group"], item["role"], item["members_known"], review["group_item_count"]) == (
        "Finance US",
        "journal_preparer",
        1,
        1,
    )
    url = f"/api/v1/access-reviews/{review['review_id']}/group-items/{item['assignment_id']}:decide"
    assign(engine, MEMBER, "controller", "US01")
    mine = gclient.post(url, json={"decision": "keep"}, headers=h(MEMBER))
    assert (mine.status_code, mine.json()["type"]) == (409, "urn:close:problem:sod-violation")  # their own group
    decided = gclient.post(url, json={"decision": "revoke", "reason": "the team moved"}, headers=h(REVIEWER))
    assert decided.status_code == 200, decided.text
    for person in decided.json()["items"]:  # the people's own grants: kept
        if person["may_decide"]:
            keep = f"/api/v1/access-reviews/{review['review_id']}/items/{person['assignment_id']}:decide"
            assert gclient.post(keep, json={"decision": "keep"}, headers=h(REVIEWER)).status_code == 200
    rest = gclient.get(f"/api/v1/access-reviews/{review['review_id']}", headers=h(ADMIN)).json()
    for person in rest["items"]:
        if person["decision"] is None:  # the reviewer's own: the admin decides it
            keep = f"/api/v1/access-reviews/{review['review_id']}/items/{person['assignment_id']}:decide"
            assign(engine, ADMIN, "controller", "US01")
            assert gclient.post(keep, json={"decision": "keep"}, headers=h(ADMIN)).status_code == 200
    closed = gclient.post(f"/api/v1/access-reviews/{review['review_id']}:close", headers=h(ADMIN))
    assert closed.status_code == 200, closed.text
    assert gclient.get("/api/v1/group-role-assignments", headers=h(ADMIN)).json()["items"] == []


@pytest.mark.parametrize(
    ("ttl", "stale", "timeout"),
    [(0, 600, 2), (900, 600, 2), (600, 90_000, 2), (600, 86_400, 0), (600, 86_400, 31)],
    ids=["no-ttl", "ttl-past-stale", "standing-past-the-view", "no-timeout", "long-timeout"],
)
def test_group_windows_stay_within_what_the_database_counts(
    monkeypatch: pytest.MonkeyPatch, ttl: float, stale: float, timeout: float
) -> None:
    """effective_roles counts a membership read in the last 24 hours, so the app never lets one stand longer."""
    monkeypatch.setenv("CLOSE_GROUPS_TTL_S", str(ttl))
    monkeypatch.setenv("CLOSE_GROUPS_STALE_S", str(stale))
    monkeypatch.setenv("CLOSE_GROUPS_TIMEOUT_S", str(timeout))
    with pytest.raises(ValueError, match="CLOSE_GROUPS_"):
        Settings()


def test_separation_of_duties_waits_for_groups_read_just_now(
    gclient: TestClient, engine: Engine, directory: Directory
) -> None:
    """Standing groups may be a day old, so the administrator may have joined the group since: a grant to a group, or a
    decision on a group's review item, waits for their groups to be read again."""
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assert gclient.get("/api/v1/whoami", headers=h(ADMIN)).status_code == 200  # read and stored
    with engine.begin() as tx:  # past the fresh window, still standing
        tx.execute(
            text(
                "UPDATE group_memberships SET read_at = now() - interval '20 minutes', "
                "stands_until = now() + interval '1 hour' WHERE user_id = :u"
            ),
            {"u": ADMIN},
        )
    directory.down = True
    gclient.app.state.ctx.memberships.forget()
    refused = grant(gclient, "Finance US", "auditor", "US01")
    assert (refused.status_code, refused.json()["title"]) == (409, "Your groups couldn't be read just now")
    directory.down = False
    gclient.app.state.ctx.memberships.forget()
    assert grant(gclient, "Finance US", "auditor", "US01").status_code == 201  # read again: fresh
