"""Journal rules on the stack (Gate 16b-3): a matching run followed by its rule's journals.

1. alice authors, and dave approves and activates, a copy of the bank template whose bank side reads nothing, so
   tiny's payouts stay open, and an open-items rule on it: each payout open more than a day is written off to suspense
   against PSP clearing, for review, prepared by alice.
2. alice runs the match set. Settling the run queues the rule's run for US01's first open period, and the app's
   scheduler runs it through the read path: it books the payouts dated by that period's end.
3. A run alice queues for October books the rest. Each open payout in the rule's currency has one journal, for review,
   prepared by alice and made by the rule at version 1, listed by the rule; a run again books nothing.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

import pytest
from stacklib import User, wait_until
from test_13_journals import _active, _make_active, _post, _sample
from test_20_matching import TEMPLATE, _activate, _match, _own_match_set

from close_contracts.templates import BY_ID

pytestmark = pytest.mark.stack
OCTOBER = "2026-10"
NOTHING = {"fn": "eq", "args": [{"col": "b.text_2"}, {"lit": "no such line", "type": "string"}]}


def _finished(user: User, rule_id: str, *, matching_run: str | None = None, run_id: str | None = None) -> Any:
    runs = user.http.get(f"/api/v1/journal-rules/{rule_id}/runs?entity_id=US01").json()["items"]
    for run in runs:
        mine = run["run_id"] == run_id if run_id is not None else run["matching_run_id"] == matching_run
        if mine and run["status"] in {"succeeded", "failed"}:
            return run
    return None


def _queued(alice: User, rule_id: str, period: str) -> dict[str, Any]:
    queued = _post(alice, f"/api/v1/journal-rules/{rule_id}/runs", {"entity_id": "US01", "period": period})
    assert queued.status_code == 202, queued.text
    run_id = queued.json()["run_id"]
    done: dict[str, Any] = wait_until(lambda: _finished(alice, rule_id, run_id=run_id), 300, interval=2, what="the run")
    return done


def test_a_matching_run_is_followed_by_its_rules_journals() -> None:
    alice, dave = User("alice"), User("dave")
    for resource, prefix, config_id in (  # the journal samples, as test_13 makes them active
        ("accounts", "accounts-sample_chart", None),
        ("entities", "entities-sample_entities", None),
        ("approval-matrices", "approval-matrices-sample_approval_matrix", None),
        ("journal-templates", "journal-templates-sample_standard_journal", "sample_standard_journal"),
    ):
        if not _active(alice, resource, config_id):
            _make_active(alice, dave, resource, _sample(prefix))
    if dave.http.get(f"/api/v1/periods/US01/{OCTOBER}").status_code == 404:
        assert _post(dave, "/api/v1/periods", {"entity_id": "US01", "period": OCTOBER}).status_code == 201
    template = BY_ID[TEMPLATE].model_dump(mode="json")
    sources = [s | {"scope": NOTHING} if s["role"] == "b" else s for s in template["sources"]]
    match_set, _ = _own_match_set(alice, dave, sources=sources)
    ms = match_set.match_set_id
    rule_id = f"stack_payouts_{uuid.uuid4().hex[:8]}"
    rule = {
        "rule_id": rule_id, "name": f"Payouts never credited ({rule_id})", "entity_id": "US01", "owner": "1001",
        "template_id": "sample_standard_journal", "description": "Payout written off unmatched", "header": {},
        "source": {"kind": "match_open_items", "match_set_id": ms, "side": "a", "older_than_days": 1},
        "amount_line": {"account": "9999", "dimensions": {}, "values": {}},
        "balancing_line": {"account": "1110", "dimensions": {"psp": "stripe"}, "values": {}},
        "period": "source_date", "posting": "review",
    }  # fmt: skip
    _activate(alice, dave, "journal-rules", rule)

    settled = _match(alice, ms)
    assert settled["status"] == "succeeded", settled
    after_matching = wait_until(
        lambda: _finished(alice, rule_id, matching_run=settled["run_id"]), 300, interval=2, what="the rule's run"
    )
    assert (after_matching["status"], after_matching["trigger"]) == ("succeeded", "matching_run"), after_matching
    assert after_matching["requested_by"] == "system:journal-rules"

    october = _queued(alice, rule_id, OCTOBER)
    assert october["status"] == "succeeded", october
    items = alice.http.get(f"/api/v1/matching/sets/{ms}/items?entity_id=US01&page_size=500").json()["items"]
    due = [
        i for i in items
        if i["role"] == "a" and i["status"] == "open" and i["currency"] == "USD"
        and date.fromisoformat(i["transaction_date"]) < date(2026, 10, 31)
    ]  # fmt: skip
    assert due, "tiny's payouts stay open on a match set whose bank side reads nothing"
    assert after_matching["journals_made"] + october["journals_made"] == len(due), (after_matching, october)

    made = alice.http.get(f"/api/v1/journals?entity_id=US01&rule_id={rule_id}&limit=500").json()["items"]
    assert len(made) == len(due)
    assert {(j["source"], j["rule_id"], j["rule_version"], j["created_by"], j["status"]) for j in made} == {
        ("rule", rule_id, 1, "1001", "pending_approval")
    }
    assert sorted(j["total_debit_minor"] for j in made) == sorted(abs(i["amount_minor"]) for i in due)

    again = _queued(alice, rule_id, OCTOBER)
    assert (again["status"], again["journals_made"]) == ("succeeded", 0), again
