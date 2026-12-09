"""Roles granted to groups on the stack (Stage 13a, ADR-0028).

The dev proxy forwards a stand-in for user authorization's token, the app reads the person's groups from the jobs
emulator's identity endpoint with it, and a group's grant reaches its members until it is revoked. A token a client
sends is never the one the app reads: the proxy strips it (test_01_identity's forged headers).
"""

from __future__ import annotations

import uuid

import pytest
from stacklib import User

pytestmark = pytest.mark.stack

TEMPLATES = "/api/v1/journal-templates"  # reading configurations needs config_author, config_approver or the like


def _key() -> dict[str, str]:
    return {"Idempotency-Key": f"e2e-{uuid.uuid4()}"}


def test_a_persons_groups_are_read_with_their_token() -> None:
    carol = User("carol").whoami().json()
    assert (carol["groups"], carol["groups_known"], carol["roles"]) == (["Close Reviewers"], True, [])
    erp = User("erp").whoami().json()  # the integration client is in no group
    assert (erp["groups"], erp["groups_known"]) == ([], True)


def test_a_groups_grant_reaches_its_member_until_it_is_revoked() -> None:
    dave, carol = User("dave"), User("carol")
    assert carol.http.get(TEMPLATES).status_code == 403  # carol holds nothing of her own
    granted = dave.http.post(
        "/api/v1/group-role-assignments",
        json={"group": "Close Reviewers", "role": "config_author", "scope": "GLOBAL"},
        headers=_key(),
    )
    assert granted.status_code == 201, granted.text
    try:
        me = carol.whoami().json()
        assert ["config_author", "GLOBAL", "Close Reviewers"] in me["via_groups"]
        assert me["own_roles"] == []
        assert carol.http.get(TEMPLATES).status_code == 200
    finally:
        revoked = dave.http.post(
            f"/api/v1/group-role-assignments/{granted.json()['assignment_id']}:revoke", headers=_key()
        )
        assert revoked.status_code == 200, revoked.text
    assert carol.http.get(TEMPLATES).status_code == 403  # gone at her next request


def test_nobody_grants_a_role_to_their_own_group() -> None:
    refused = User("dave").http.post(
        "/api/v1/group-role-assignments",
        json={"group": "Platform Admins", "role": "auditor", "scope": "EU01"},
        headers=_key(),
    )
    assert refused.status_code == 409, refused.text  # separation of duties
    assert refused.json()["detail"] == "nobody grants a role to their own group"
