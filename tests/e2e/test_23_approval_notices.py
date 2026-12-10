"""The next approvers told, on the stack (Gate 16d-2).

alice submits a US01 journal of 20,000.00, which needs two levels of approval. dave and erin, who may approve level 1
in US01, are told at once. When dave approves level 1, erin, who may also approve level 2, is told about level 2, and
dave, who has approved it, is not.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from stacklib import User
from test_13_journals import PERIOD, _post
from test_14_posting import _ready

pytestmark = pytest.mark.stack


def _told(user: User, journal_id: str) -> list[str]:
    items: list[dict[str, Any]] = user.http.get("/api/v1/notifications", params={"limit": 200}).json()["items"]
    return sorted(n["message"] for n in items if n["journal_id"] == journal_id and n["kind"] == "approval_needed")


def test_the_next_approvers_are_told_as_a_journal_moves_through_its_levels() -> None:
    alice, dave, erin = User("alice"), User("dave"), User("erin")
    _ready(alice, dave)
    body = {
        "entity_id": "US01",
        "template_id": "sample_standard_journal",
        "accounting_date": f"{PERIOD}-16",
        "description": f"Carrier accrual for two approvers {uuid.uuid4().hex[:8]}",
        "lines": [
            {"account": "5020", "side": "DR", "amount_minor": 2_000_000},
            {"account": "2410", "side": "CR", "amount_minor": 2_000_000},
        ],
    }
    created = _post(alice, "/api/v1/journals", body)
    assert created.status_code == 201, created.text
    journal: dict[str, Any] = created.json()
    url = f"/api/v1/journals/{journal['journal_id']}"
    journal = _post(alice, url + ":submit", etag=journal["etag"]).json()
    assert (journal["status"], journal["required_levels"]) == ("pending_approval", 2), journal

    level_1 = f"US01 journal {journal['number']} waits for your level 1 approval"
    level_2 = f"US01 journal {journal['number']} waits for your level 2 approval"
    assert _told(dave, journal["journal_id"]) == [level_1]  # at once, in the submit's own transaction
    assert _told(erin, journal["journal_id"]) == [level_1]
    assert _told(alice, journal["journal_id"]) == []  # never its preparer

    approved = _post(dave, url + ":approve", etag=journal["etag"])
    assert approved.status_code == 200, approved.text
    assert _told(erin, journal["journal_id"]) == sorted([level_1, level_2])
    assert _told(dave, journal["journal_id"]) == [level_1]  # who approved level 1 isn't asked again
