"""A reconciliation's checklist, and the statements its sign-offs affirm (Stage 17c-2, ADR-0046).

- **The checklist** is its profile's, copied when it is generated. Its preparer answers yes, no or not applicable,
  with a comment for no, while it is open; preparing is refused until every question is answered and every no says
  why, and the preparation's history keeps the answers as they were. Sending back keeps them.
- **The statements** are the profile set's, copied when it is generated. Each sign-off that has one sends the
  SHA-256 of the statement it affirmed; without it, or with another's, it is refused. The history records which.
"""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import APPROVER_1, APPROVER_2, PERIOD, PREPARER, activate, h, open_period, set_up
from sqlalchemy import Engine
from test_ledger import rollup
from test_reconciliations import PEOPLE, RC, act, audited, detail, generate, gl

from close_app import api_models
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import (
    ChecklistQuestion,
    ReconProfile,
    ReconProfiles,
    Statements,
    statement_sha256,
)
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
CHECKLIST = (
    ChecklistQuestion(question_id="statement_attached", text="Is the bank statement attached?"),
    ChecklistQuestion(question_id="old_items", text="Has every item older than 30 days been investigated?"),
)
STATEMENTS = Statements(
    prepare="I prepared this reconciliation from complete and accurate documents.",
    review="I reviewed this reconciliation and agree with it.",
    approve="I approve this reconciliation.",
)
PROFILES = ReconProfiles(
    profiles_id="checklist_reconciliations",
    name="Checklists and statements",
    profiles=(
        ReconProfile(profile_id="cash", name="Cash", account="1010", risk="high", approver=APPROVER_2,
                     checklist=CHECKLIST, **PEOPLE),
        ReconProfile(profile_id="clearing", name="PSP clearing", account="1110", **PEOPLE),
    ),
    statements=STATEMENTS,
)  # fmt: skip
AFFIRM = {step: {"affirmed": statement_sha256(text)} for step, text in STATEMENTS.named().items()}


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> None:
    set_up(engine)
    open_period(engine)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(lake, rollup(PERIOD, "1010", "DR", 50_000), rollup(PERIOD, "1110", "DR", 1_000))


def _ok(r: Any) -> dict[str, Any]:
    assert r.status_code == 200, r.text
    out: dict[str, Any] = described(api_models.Reconciliation, r.json())
    return out


def _refused(r: Any, status: int, title: str) -> None:
    assert (r.status_code, r.json()["title"]) == (status, title), r.text


def _answer(client: TestClient, *answers: tuple[str, str, str], profile_id: str = "cash") -> Any:
    body = {"answers": [{"question_id": q, "answer": a, "comment": c} for q, a, c in answers]}
    return client.post(f"{RC}/US01/{PERIOD}/{profile_id}:answer", json=body, headers=h(PREPARER))


def _supported(client: TestClient, profile_id: str) -> dict[str, Any]:
    gl_minor = _ok(act(client, profile_id, "refresh", PREPARER))["gl_minor"]
    return _ok(act(client, profile_id, "support", PREPARER, supporting_minor=gl_minor, note="the statement"))


def test_the_checklist_is_answered_before_preparing(client: TestClient, engine: Engine, ready: None) -> None:
    generate(client)
    cash = detail(client, "cash")
    assert [q["question_id"] for q in cash["checklist"]] == ["statement_attached", "old_items"]
    assert cash["checklist_gaps"] == ["statement_attached", "old_items"]
    assert cash["statements"] == STATEMENTS.named()
    assert cash["statement_sha256"] == {step: body["affirmed"] for step, body in AFFIRM.items()}
    assert "prepare" not in _supported(client, "cash")["allowed_actions"]  # as its preparer sees it
    _refused(act(client, "cash", "prepare", PREPARER, **AFFIRM["prepare"]), 409, "The checklist isn't answered")
    _refused(_answer(client, ("statement_attached", "yes", ""), ("old_items", "no", " ")), 422, "A no needs a comment")
    _refused(_answer(client, ("nothing_asked", "yes", "")), 422, "The checklist doesn't ask that")
    _refused(_answer(client, ("old_items", "yes", ""), ("old_items", "no", "x")), 422,
             "A question is answered once at a time")  # fmt: skip
    why = "two cheques from 2025 are with the bank's investigations team"
    answered = _ok(_answer(client, ("statement_attached", "yes", ""), ("old_items", "no", why)))
    assert answered["checklist_gaps"] == []
    old_items = answered["checklist_answers"]["old_items"]
    assert (old_items["comment"], old_items["by"]) == (why, PREPARER)
    assert "prepare" in answered["allowed_actions"]
    assert _ok(act(client, "cash", "prepare", PREPARER, **AFFIRM["prepare"]))["status"] == "prepared"
    prepared = next(e for e in detail(client, "cash")["history"] if e["action"] == "prepare")["detail"]
    assert prepared["checklist_answers"]["old_items"]["answer"] == "no"
    assert prepared["statement_sha256"] == AFFIRM["prepare"]["affirmed"]
    _refused(_answer(client, ("old_items", "yes", "")), 409, "Cannot change a prepared reconciliation")
    _ok(act(client, "cash", "send-back", APPROVER_1, reason="close the cheques first"))
    kept = detail(client, "cash")
    assert (kept["status"], kept["checklist_gaps"]) == ("open", [])
    assert kept["checklist_answers"]["old_items"]["answer"] == "no"
    _ok(_answer(client, ("old_items", "yes", "")))
    assert [e["action"] for e in detail(client, "cash")["history"]].count("answer") == 2
    assert audited(engine, "close.reconciliation.answer") == 2
    _refused(
        _answer(client, ("old_items", "yes", ""), profile_id="clearing"), 409, "The reconciliation has no checklist"
    )


def test_each_sign_off_affirms_its_statement(client: TestClient, ready: None) -> None:
    generate(client)
    _supported(client, "clearing")
    _refused(act(client, "clearing", "prepare", PREPARER), 422, "Affirm the statement first")
    other = statement_sha256("I prepared something else.")
    _refused(act(client, "clearing", "prepare", PREPARER, affirmed=other), 422,
             "The statement affirmed isn't the reconciliation's")  # fmt: skip
    assert _ok(act(client, "clearing", "prepare", PREPARER, **AFFIRM["prepare"]))["status"] == "prepared"
    _refused(act(client, "clearing", "review", APPROVER_1, **AFFIRM["prepare"]), 422,
             "The statement affirmed isn't the reconciliation's")  # fmt: skip
    assert _ok(act(client, "clearing", "review", APPROVER_1, **AFFIRM["review"]))["status"] == "certified"
    events = {e["action"]: e["detail"] for e in detail(client, "clearing")["history"]}
    assert events["review"] == {"statement_sha256": AFFIRM["review"]["affirmed"], "profiles_version": 1}
    _supported(client, "cash")
    _ok(_answer(client, ("statement_attached", "yes", ""), ("old_items", "na", "")))
    _ok(act(client, "cash", "prepare", PREPARER, **AFFIRM["prepare"]))
    assert _ok(act(client, "cash", "review", APPROVER_1, **AFFIRM["review"]))["status"] == "reviewed"
    _refused(act(client, "cash", "approve", APPROVER_2), 422, "Affirm the statement first")
    assert _ok(act(client, "cash", "approve", APPROVER_2, **AFFIRM["approve"]))["status"] == "certified"
