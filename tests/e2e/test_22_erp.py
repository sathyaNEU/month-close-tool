"""The ERP adapter on the stack (Gate 16c-3): EU01's journals go through the stand-in ERP, US01's keep the outside feed.

The stand-in's chart lacks account 5021, and it rejects an EU01 journal above 30,000.00 after its check has passed it
(compose.yaml). dave grants the roles EU01 needs for the test (alice prepares, carol and erin approve, bob posts) and
revokes them after it.

1. alice prepares three EU01 journals, and carol and erin approve them: one on 5021, one of 100.00 and one of
   31,000.00. bob's posting run asks the ERP first: the one on 5021 is refused at the check and stays approved with the
   ERP's reason, and the run lists it as left out with why; the other two post.
2. The app sends what the GL took: the ERP confirms the small one with its document and a link, and rejects the large
   one with its message. Every answer is kept.
3. alice corrects the rejected journal: a reversal, which posts but is never sent to the ERP (it never took the
   original), and a copy, which she lowers to 29,000.00 and which the ERP then confirms.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from stacklib import User, wait_until
from test_13_journals import PERIOD, _active, _make_active, _post, _sample

pytestmark = pytest.mark.stack
E = "EU01"
GRANTS = (("1001", "journal_preparer"), ("1003", "journal_approver_l1"), ("1005", "journal_approver_l2"),
          ("1002", "controller"))  # fmt: skip


@pytest.fixture
def people() -> Iterator[dict[str, User]]:
    """alice, carol, erin and bob with EU01's journal roles for the test; dave grants them and revokes them after."""
    dave = User("dave")
    users = {name: User(name) for name in ("alice", "carol", "erin", "bob")}
    for user in users.values():
        user.whoami().raise_for_status()  # signed in once: the people directory knows them
    made: list[str] = []
    for user_id, role in GRANTS:
        r = _post(dave, "/api/v1/role-assignments", {"user_id": user_id, "role": role, "scope": E})
        assert r.status_code in (201, 409), r.text  # 409: a run cut short left it, and it is revoked below
        if r.status_code == 201:
            made.append(r.json()["assignment_id"])
    for resource, prefix, config_id in (  # the journal samples, as test_13 makes them active
        ("accounts", "accounts-sample_chart", None),
        ("entities", "entities-sample_entities", None),
        ("approval-matrices", "approval-matrices-sample_approval_matrix", None),
        ("journal-templates", "journal-templates-sample_standard_journal", "sample_standard_journal"),
    ):
        if not _active(users["alice"], resource, config_id):
            _make_active(users["alice"], dave, resource, _sample(prefix))
    if users["bob"].http.get(f"/api/v1/periods/{E}/{PERIOD}").status_code == 404:
        assert _post(users["bob"], "/api/v1/periods", {"entity_id": E, "period": PERIOD}).status_code == 201
    try:
        yield users
    finally:
        ours = set(made)
        for user_id, role in GRANTS:  # and any a run cut short left
            listed = dave.http.get("/api/v1/role-assignments", params={"user_id": user_id}).json()["items"]
            ours |= {a["assignment_id"] for a in listed if (a["role"], a["scope"]) == (role, E)}
        for assignment_id in ours:
            _post(dave, f"/api/v1/role-assignments/{assignment_id}:revoke")


def _journal(alice: User, amount_minor: int, account: str = "5020", **fields: Any) -> dict[str, Any]:
    body = {
        "entity_id": E,
        "template_id": "sample_standard_journal",
        "accounting_date": f"{PERIOD}-15",
        "description": f"Carrier invoice through the ERP {uuid.uuid4().hex[:8]}",
        "lines": [
            {"account": account, "side": "DR", "amount_minor": amount_minor},
            {"account": "2410", "side": "CR", "amount_minor": amount_minor},
        ],
    } | fields
    created = _post(alice, "/api/v1/journals", body)
    assert created.status_code == 201, created.text
    out: dict[str, Any] = created.json()
    return out


def _approved(people: dict[str, User], journal: dict[str, Any]) -> dict[str, Any]:
    url = f"/api/v1/journals/{journal['journal_id']}"
    j: dict[str, Any] = _post(people["alice"], url + ":submit", etag=journal["etag"]).json()
    while j["status"] == "pending_approval":
        approver = people["carol"] if j["current_level"] == 1 else people["erin"]
        j = _post(approver, url + ":approve", etag=j["etag"]).json()
    assert j["status"] == "approved", j
    return j


def _get(user: User, journal: dict[str, Any]) -> dict[str, Any]:
    r = user.http.get(f"/api/v1/journals/{journal['journal_id']}")
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def _answers(user: User, journal: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = user.http.get(f"/api/v1/journals/{journal['journal_id']}/erp-answers").json()["items"]
    return items


def _post_run(bob: User) -> dict[str, Any]:
    started = _post(bob, "/api/v1/posting/runs", {"entity_id": E})
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]

    def settled() -> dict[str, Any] | None:
        run: dict[str, Any] = bob.http.get(f"/api/v1/posting/runs/{run_id}").json()
        return run if run["status"] != "posting" else None

    done: dict[str, Any] = wait_until(settled, 300, interval=1, what="the posting run to settle")
    assert done["status"] == "reconciled", done
    return done


def _status_becomes(user: User, journal: dict[str, Any], status: str) -> dict[str, Any]:
    def reached() -> dict[str, Any] | None:
        j = _get(user, journal)
        return j if j["status"] == status else None

    found: dict[str, Any] = wait_until(reached, 120, interval=1, what=f"the journal to be {status}")
    return found


def test_the_erp_checks_before_posting_confirms_or_rejects_after_and_a_rejection_is_corrected(
    people: dict[str, User],
) -> None:
    alice, bob = people["alice"], people["bob"]
    unknown = _approved(people, _journal(alice, 5_000, account="5021"))
    small = _approved(people, _journal(alice, 10_000))
    large = _approved(people, _journal(alice, 3_100_000))

    run = _post_run(bob)  # 1. the ERP's check first: the journal on 5021 stays approved, with why
    left_out = {s["journal_id"]: s["reason"] for s in run["skipped"]}
    assert left_out[unknown["journal_id"]].startswith("the ERP refused it"), left_out
    assert small["journal_id"] not in left_out
    assert large["journal_id"] not in left_out
    refused = _get(alice, unknown)
    assert (refused["status"], refused["erp_checked_at"] is not None) == ("approved", True)
    assert "5021" in refused["erp_check_reason"]
    assert [(a["call"], a["outcome"]) for a in _answers(alice, unknown)][-1] == ("check", "refused")

    confirmed = _status_becomes(alice, small, "erp_confirmed")  # 2. sent once the GL took them
    assert confirmed["erp_document_id"].startswith("SI-")
    assert confirmed["erp_document_url"].startswith("https://")
    rejected = _status_becomes(alice, large, "erp_rejected")
    assert rejected["erp_message"]
    said = [(a["call"], a["outcome"]) for a in _answers(alice, large)]
    assert ("check", "accepted") in said, said
    assert said[-1] == ("post", "rejected"), said

    # 3. the correction: a reversal the ERP is never sent, and a copy, lowered under the ERP's limit
    url = f"/api/v1/journals/{large['journal_id']}"
    reversal = _post(alice, url + ":reverse")
    assert reversal.status_code == 201, reversal.text
    reversal_j = reversal.json()
    assert (reversal_j["status"], reversal_j["erp_skip"]) == ("draft", True)
    copied = _post(alice, url + ":copy")
    assert copied.status_code == 201, copied.text
    copy = copied.json()
    assert (copy["status"], copy["description"].startswith("Copy of")) == ("draft", True)
    lowered = {
        "entity_id": E, "template_id": copy["template_id"], "accounting_date": copy["accounting_date"],
        "description": copy["description"], "header": copy["header"],
        "lines": [{"account": ln["account"], "side": ln["side"], "amount_minor": 2_900_000} for ln in copy["lines"]],
    }  # fmt: skip
    edited = alice.http.put(f"/api/v1/journals/{copy['journal_id']}", json=lowered, headers={"If-Match": copy["etag"]})
    assert edited.status_code == 200, edited.text
    _approved(people, reversal_j)
    _approved(people, edited.json())
    _post_run(bob)
    corrected = _status_becomes(alice, copy, "erp_confirmed")
    assert corrected["erp_document_id"].startswith("SI-")
    assert _status_becomes(alice, reversal_j, "posted")["erp_skip"] is True
    assert _answers(alice, reversal_j) == []  # never sent: the ERP never took the original
    assert _get(alice, large)["status"] == "erp_rejected"  # the ledger keeps what it posted, and says so
