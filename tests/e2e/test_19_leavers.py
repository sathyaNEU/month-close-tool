"""Leavers on the stack (Stage 13c, ADR-0029).

The app reads the workspace's users with its own identity (the jobs emulator's SCIM list, every 15 s under the e2e
overrides) and marks the people with grants of their own whom it lists as inactive or not at all. frank is the dev
user these tests grant a role, mark gone through the emulator's switch, and restore.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from stacklib import User, emulator, psql, wait_until

pytestmark = pytest.mark.stack

FRANK = "1007"


def _key() -> dict[str, str]:
    return {"Idempotency-Key": f"e2e-{uuid.uuid4()}"}


def _franks(dave: User) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = dave.http.get(f"/api/v1/role-assignments?user_id={FRANK}").json()["items"]
    return items


@pytest.fixture
def granted() -> Iterator[tuple[User, str]]:
    """frank, signed in once (the people directory knows him) and granted a role; restored and revoked after."""
    User("frank").whoami().raise_for_status()
    dave = User("dave")
    for leftover in _franks(dave):  # a run cut short may have left one
        dave.http.post(f"/api/v1/role-assignments/{leftover['assignment_id']}:revoke", headers=_key())
    made = dave.http.post(
        "/api/v1/role-assignments", json={"user_id": FRANK, "role": "auditor", "scope": "EU01"}, headers=_key()
    )
    assert made.status_code == 201, made.text
    try:
        yield dave, made.json()["assignment_id"]
    finally:
        emulator("POST", "/__emulator/leaver", {"user": "frank", "as": "active"})
        dave.http.post(f"/api/v1/role-assignments/{made.json()['assignment_id']}:revoke", headers=_key())


def test_the_app_reads_the_workspaces_users_with_its_own_identity() -> None:
    def read() -> dict[str, Any] | None:
        state: dict[str, Any] = User("dave").http.get("/api/v1/workspace-directory").json()
        return state if state["readable"] is not None else None

    state = wait_until(read, 60, interval=1, what="a scan of the workspace's users")
    assert state["readable"] is True
    assert state["users"] >= 7  # the dev people


@pytest.mark.parametrize(("how", "reason"), [("inactive", "inactive"), ("unlisted", "unknown")])
def test_a_person_the_workspace_lists_as_gone_is_marked_until_listed_again(
    granted: tuple[User, str], how: str, reason: str
) -> None:
    dave, _ = granted
    if how == "unlisted":  # an unlisted person isn't marked on a day they signed in: frank last signed in days ago
        psql(f"UPDATE people SET last_seen_on = current_date - 3 WHERE user_id = '{FRANK}'")
    emulator("POST", "/__emulator/leaver", {"user": "frank", "as": how})

    def marked(want: str | None) -> bool:
        return [(i["leaver"], i["gone_reason"]) for i in _franks(dave)] == [("gone" if want else None, want)]

    wait_until(lambda: marked(reason), 90, interval=2, what=f"frank marked gone ({reason})")
    emulator("POST", "/__emulator/leaver", {"user": "frank", "as": "active"})
    wait_until(lambda: marked(None), 90, interval=2, what="frank's mark cleared")
