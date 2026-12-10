"""Leavers (Stage 13c, ADR-0029).

- **A person's last sign-in day is kept,** written once a day per person and process, and a request clears a mark
  that the workspace listed them as gone.
- **The daily scan marks people with grants of their own** whom the workspace's users list as inactive or not at all,
  clears those it lists again, records whether the list could be read, and marks nobody when it would mark too many.
- **Lists and reviews say who has left:** dormant (no request for the setting's days) or gone, with the groups the app
  last read for the person.
- **Who holds a role skips gone people,** so reminders don't go to them.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from close_app import leavers
from close_app.authz import Action
from close_app.context import build_context
from close_app.identity import forget_written
from close_app.journals import notices
from close_app.leavers import DirectoryUnavailableError
from close_app.main import create_app
from close_app.settings import Settings
from close_platform.compute.fake import FakeComputeBackend

pytestmark = pytest.mark.pg

ADMIN = "leaver-admin"


class Directory:
    """The workspace's users as a test plays them: user name -> active, or an error. ``skipped`` are users the list
    leaves out (as a list read a page at a time can) but a lookup of the one person finds."""

    def __init__(self, users: dict[str, bool] | None = None) -> None:
        self.listed = dict(users or {})
        self.skipped: dict[str, bool] = {}
        self.down = False
        self.asked: list[str] = []

    def users(self) -> dict[str, bool]:
        if self.down:
            raise DirectoryUnavailableError("PermissionDenied: the app may not read users")
        return dict(self.listed)

    def user(self, name: str) -> bool | None:
        self.asked.append(name)
        everyone = {k.casefold(): v for k, v in (self.listed | self.skipped).items()}
        return everyone.get(name.casefold())


def h(user: str) -> dict[str, str]:
    return {"X-Forwarded-User": user, "X-Forwarded-Email": f"{user}@x", "Idempotency-Key": f"k-{uuid.uuid4()}"}


def person(engine: Engine, user: str, *, seen: date | None, gone: str | None = None) -> None:
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO people (user_id, email, display_name, last_seen_on, gone_since, gone_reason) "
                "VALUES (:u, :e, :u, :seen, CASE WHEN CAST(:gone AS text) IS NULL THEN NULL ELSE now() END, :gone)"
            ),
            {"u": user, "e": f"{user}@x", "seen": seen, "gone": gone},
        )


def gone_of(engine: Engine) -> dict[str, str | None]:
    with engine.connect() as conn:
        return {str(r.user_id): r.gone_reason for r in conn.execute(text("SELECT user_id, gone_reason FROM people"))}


@pytest.fixture
def directory() -> Directory:
    return Directory()


@pytest.fixture
def lclient(engine: Engine, settings: Settings, directory: Directory) -> Iterator[TestClient]:
    ctx = build_context(settings, engine=engine, compute=FakeComputeBackend(), directory=directory)
    with TestClient(create_app(context=ctx)) as c:
        yield c


def test_a_persons_last_sign_in_day_is_kept_once_a_day_and_a_request_clears_a_gone_mark(
    lclient: TestClient, engine: Engine
) -> None:
    today = datetime.now(UTC).date()
    assert lclient.get("/api/v1/whoami", headers=h("p-1")).status_code == 200
    with engine.begin() as tx:
        seen = tx.execute(text("SELECT last_seen_on FROM people WHERE user_id = 'p-1'")).scalar_one()
        assert seen == today
        tx.execute(text("UPDATE people SET last_seen_on = :d WHERE user_id = 'p-1'"), {"d": today - timedelta(days=3)})
    lclient.get("/api/v1/whoami", headers=h("p-1"))
    with engine.begin() as tx:  # this process wrote today's already: no second write the same day
        assert tx.execute(text("SELECT last_seen_on FROM people WHERE user_id = 'p-1'")).scalar_one() < today
        tx.execute(text("UPDATE people SET gone_since = now(), gone_reason = 'inactive' WHERE user_id = 'p-1'"))
    forget_written(engine)  # another day, or another instance
    lclient.get("/api/v1/whoami", headers=h("p-1"))
    with engine.connect() as conn:
        row = conn.execute(text("SELECT last_seen_on, gone_reason FROM people WHERE user_id = 'p-1'")).one()
    assert (row.last_seen_on, row.gone_reason) == (today, None)  # the proxy let them in: not gone


def test_the_scan_marks_people_the_workspace_lists_as_inactive_or_not_at_all_and_clears_them(engine: Engine) -> None:
    others = [f"a{n}" for n in range(8)]  # enough people still here that two leaving at once is plausible
    for user in ("stays", "inactive", "unlisted", "no-grant", *others):
        person(engine, user, seen=date(2026, 12, 1))
    for user in ("stays", "inactive", "unlisted", *others):
        assign(engine, user, "auditor", "US01")
    workspace = Directory({"stays@x": True, "inactive@x": False} | {f"{u}@x": True for u in others})
    assert leavers.scan(engine, workspace) == 2
    marked = {"stays": None, "inactive": "inactive", "unlisted": "unknown", "no-grant": None}
    assert gone_of(engine) == marked | dict.fromkeys(others)
    assert workspace.asked == ["unlisted@x"]  # the one the list left out, asked about on its own
    assert leavers.scan(engine, workspace) == 0  # nothing new: no second event
    with engine.connect() as conn:
        events = conn.execute(text("SELECT target FROM audit_events WHERE action = 'access.person_gone'")).all()
        state = conn.execute(text("SELECT readable, users FROM workspace_directory")).one()
    assert sorted(t for (t,) in events) == ["person:inactive", "person:unlisted"]
    assert (state.readable, state.users) == (True, 10)
    workspace.listed |= {"inactive@x": True, "UNLISTED@X": True}  # back, and user names compare case-folded
    assert leavers.scan(engine, workspace) == 0
    assert gone_of(engine)["inactive"] is None
    assert gone_of(engine)["unlisted"] is None


def test_a_scan_that_would_mark_too_many_marks_nobody(engine: Engine) -> None:
    for n in range(12):
        person(engine, f"p{n}", seen=date(2026, 12, 1))
        assign(engine, f"p{n}", "auditor", "US01")
    assert leavers.scan(engine, Directory({"p0@x": True})) == 0  # 11 of 12 gone at once: a misread, not a purge
    assert set(gone_of(engine).values()) == {None}
    with engine.connect() as conn:
        state = conn.execute(text("SELECT detail, refused, readable FROM workspace_directory")).one()
    assert (state.detail.startswith("refused to mark 11 of 12"), state.refused, state.readable) == (True, 11, True)
    assert leavers.scan(engine, Directory({})) == 0  # an empty list: refused too
    assert set(gone_of(engine).values()) == {None}


@pytest.mark.parametrize(("grantees", "newly", "refused"), [(1, 1, False), (3, 1, False), (3, 2, True), (2, 2, True),
                                                          (100, 20, False), (100, 21, True)])  # fmt: skip
def test_the_guard_lets_one_go_and_never_all_of_two_or_more(grantees: int, newly: int, refused: bool) -> None:
    assert leavers.too_many(newly, grantees) is refused


def test_a_person_unlisted_on_a_day_they_were_seen_or_found_on_their_own_is_never_marked(engine: Engine) -> None:
    today = datetime.now(UTC).date()
    people = (("today", today), ("skipped", date(2026, 12, 1)), ("left", date(2026, 12, 1)), ("deactivated", today))
    for user, seen in people:
        person(engine, user, seen=seen)
        assign(engine, user, "auditor", "US01")
    for n in range(12):  # enough grantees for two to be marked at once
        person(engine, f"q{n}", seen=date(2026, 12, 1))
        assign(engine, f"q{n}", "auditor", "US01")
    workspace = Directory({f"q{n}@x": True for n in range(12)} | {"deactivated@x": False})
    workspace.skipped = {"skipped@x": True}  # the paged list missed them; they are there
    assert leavers.scan(engine, workspace) == 2
    marked = {u: why for u, why in gone_of(engine).items() if why}
    assert marked == {"left": "unknown", "deactivated": "inactive"}  # not today's unlisted, not the skipped


def test_without_the_workspaces_users_only_dormant_people_are_found(
    lclient: TestClient, engine: Engine, directory: Directory
) -> None:
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assert lclient.get("/api/v1/workspace-directory", headers=h(ADMIN)).json() == {
        "readable": None,
        "users": None,
        "refused": None,
        "checked_at": None,
    }
    person(engine, "old", seen=datetime.now(UTC).date() - timedelta(days=60))
    assign(engine, "old", "auditor", "US01")
    directory.down = True
    assert leavers.scan(engine, directory) == 0
    state = lclient.get("/api/v1/workspace-directory", headers=h(ADMIN)).json()
    assert (state["readable"], state["users"]) == (False, None)
    assert leavers.scan(engine, None) == 0  # no directory at all: the same
    listed = lclient.get("/api/v1/role-assignments?user_id=old", headers=h(ADMIN)).json()["items"]
    assert [(i["leaver"], i["gone_reason"]) for i in listed] == [("dormant", None)]


def test_lists_and_reviews_say_who_has_left_with_the_groups_last_read(lclient: TestClient, engine: Engine) -> None:
    today = datetime.now(UTC).date()
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assign(engine, "rev", "controller", "US01")  # reviews US01, and has signed in
    person(engine, "rev", seen=today)
    person(engine, "dormant", seen=today - timedelta(days=46))
    person(engine, "recent", seen=today - timedelta(days=44))
    person(engine, "gone", seen=today - timedelta(days=2), gone="inactive")
    for user in ("dormant", "recent", "gone", "never"):  # never: no request at all, granted today
        assign(engine, user, "journal_preparer", "US01")
    with engine.begin() as tx:
        tx.execute(  # read three days ago: past standing, still the last the app knows
            text(
                "INSERT INTO group_memberships (user_id, groups, read_at, stands_until) "
                "VALUES ('gone', '{Finance US}', now() - interval '3 days', now() - interval '2 days')"
            )
        )
    listed = lclient.get("/api/v1/role-assignments?q=journal_preparer", headers=h(ADMIN)).json()["items"]
    marks = {i["user_id"]: (i["leaver"], i["gone_reason"], i["last_seen_on"]) for i in listed}
    assert marks == {
        "dormant": ("dormant", None, (today - timedelta(days=46)).isoformat()),
        "recent": (None, None, (today - timedelta(days=44)).isoformat()),
        "gone": ("gone", "inactive", (today - timedelta(days=2)).isoformat()),
        "never": (None, None, None),  # granted today: not yet dormant
    }
    opened = lclient.post("/api/v1/access-reviews", json={"scopes": ["US01"], "due_on": "2027-01-31"}, headers=h(ADMIN))
    assert opened.status_code == 201, opened.text
    items = {i["user_id"]: i for i in opened.json()["items"] if i["role"] == "journal_preparer"}
    assert (items["gone"]["leaver"], items["gone"]["last_groups"]) == ("gone", ["Finance US"])
    assert (items["dormant"]["leaver"], items["dormant"]["last_groups"]) == ("dormant", [])
    assert items["recent"]["leaver"] is None


def test_a_grant_never_used_becomes_dormant_after_the_days(engine: Engine) -> None:
    long_ago = datetime.now(UTC) - timedelta(days=50)
    row: dict[str, Any] = {"granted_at": long_ago, "last_seen_on": None, "gone_reason": None}
    assert leavers.marks(row)["leaver"] == "dormant"
    assert leavers.marks(row, dormant_days=60)["leaver"] is None


def test_who_holds_a_role_skips_people_the_workspace_says_are_gone(engine: Engine) -> None:
    for user, gone in (("here", None), ("left", "unknown")):
        person(engine, user, seen=date(2026, 12, 1), gone=gone)
        assign(engine, user, "journal_approver_l1", "US01")
    with engine.connect() as conn:
        assert notices.holders(conn, "US01", Action.JOURNAL_APPROVE_L1) == {"here"}


@pytest.mark.parametrize(("days", "interval"), [(0, 86_400), (3651, 86_400), (45, 5)])
def test_leaver_settings_are_bounded(monkeypatch: pytest.MonkeyPatch, days: int, interval: float) -> None:
    monkeypatch.setenv("CLOSE_LEAVERS_DORMANT_DAYS", str(days))
    monkeypatch.setenv("CLOSE_LEAVERS_INTERVAL_S", str(interval))
    with pytest.raises(ValueError, match="CLOSE_LEAVERS_"):
        Settings()
