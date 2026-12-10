"""Running journal rules (Gate 16b-2): a run reads the rule's sources, and makes a journal of each one no live journal
books yet, in the period it belongs to or as a prior-period adjustment, reviewed or approved by the bypass.

- **A match set's differences:** the matched groups (active or confirmed) whose difference isn't zero, each dated the
  day its match cleared; suggestions, groups without a difference, groups in several currencies, other entities' and
  those that cleared after the period's end are left. A group that cleared in a closed period books in the first open
  one after it, on its first day, saying which period it belongs to.
- **Open items:** the side's items open more than the rule's days, up to its cap; larger ones are left for a person,
  and an item its template can't take is skipped with why.
- **Reconciliation adjustments:** the period's adjustments with no journal, booked at the period's end and linked.
- **Once:** a second run passes over what is booked; a cancelled journal lets its source go.
- **Refused:** a journal whose submission is refused (a document it needs) stays a draft, linked, and the run says why.
- **Queued:** by a journal preparer through the API (one waiting per rule, entity and period), or by a settled
  matching run of the match set; the scheduler runs them, and marks a run left running by a stopped instance failed.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import AUDITOR, CONTROLLER, OUTSIDER, PERIOD, PREPARER, PREPARER_2, activate, h, open_period, set_up
from sqlalchemy import Engine, text
from test_evidence_pack import download, rows
from test_matching_results import readable
from test_reconciliations import PROFILES, RC, add_item, gl

from close_app import api_models
from close_app.context import AppContext
from close_app.journals import rules
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.journal_rules import (
    JournalRule,
    MatchDifferences,
    MatchOpenItems,
    ReconciliationAdjustments,
    RuleLine,
)
from close_contracts.queryable import MATCH_GROUPS, MATCH_ITEMS
from close_contracts.templates import BY_ID as TEMPLATES
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
MS = "t1_orders_stripe"
STRIPE = {"psp": "stripe"}
FEES = JournalRule(
    rule_id="fee_differences", name="Fee differences", entity_id="US01", owner=PREPARER,
    template_id="sample_standard_journal", description="Payment provider fee", header={"reference": "PSP"},
    source=MatchDifferences(match_set_id=MS), amount_line=RuleLine(account="5030"),
    balancing_line=RuleLine(account="1110", dimensions=STRIPE), posting="direct",
)  # fmt: skip
AGED = JournalRule(
    rule_id="aged_orders", name="Aged orders", entity_id="US01", owner=PREPARER,
    template_id="sample_standard_journal", description="Order written off unmatched",
    source=MatchOpenItems(match_set_id=MS, side="a", older_than_days=30, up_to_minor={"USD": 1_000, "EUR": 1_000}),
    amount_line=RuleLine(account="9999"), balancing_line=RuleLine(account="1110", dimensions=STRIPE),
)  # fmt: skip
ADJUSTMENTS = JournalRule(
    rule_id="payables_adjustments", name="Payables adjustments", entity_id="US01", owner=PREPARER,
    template_id="sample_standard_journal", description="Seller payables adjustment",
    source=ReconciliationAdjustments(profile_id="payables"), amount_line=RuleLine(account="2010"),
    balancing_line=RuleLine(account="9999"), period="reconciliation_period",
)  # fmt: skip
UPDATED = datetime(2026, 9, 25, tzinfo=UTC)


def group(group_id: str, status: str, difference: int, currency: str = "USD", entity: str = "US01") -> dict[str, Any]:
    return {
        "match_set_id": MS, "group_id": group_id, "entity_id": entity, "rule_id": "r1", "match_type": "one_to_one",
        "status": status, "currency": currency, "difference_minor": difference, "reason_code": None, "item_count": 2,
        "created_run_id": "r1", "created_at": UPDATED, "updated_run_id": "r1", "updated_at": UPDATED,
        "command_id": None,
    }  # fmt: skip


def item(item_id: str, status: str, on: str, amount: int, **more: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "match_set_id": MS, "item_id": item_id, "entity_id": "US01", "data_source_id": "orders", "role": "a",
        "item_version": 1, "status": status, "group_id": None, "suggestion_group_id": None, "updated_run_id": "r1",
        "updated_at": UPDATED, "currency": "USD", "amount_minor": amount, "transaction_date": date.fromisoformat(on),
        "value_date": None, "reference": f"ord_{item_id}", "cleared_on": None,
    }  # fmt: skip
    for k, v in more.items():
        row[k] = date.fromisoformat(v) if k == "cleared_on" else v
    return row


GROUPS = [
    group("g1", "active", 150),  # a fee, dated the day the match cleared
    group("g2", "confirmed", -40),  # the other way round; cleared in August, which is closed
    group("g3", "active", 0),  # no difference
    group("g4", "pending", 70),  # a suggestion, not a match
    group("g5", "active", 0, currency="XXX"),  # in several currencies
    group("g6", "active", 25, entity="UK01"),  # another entity's
    group("g7", "active", 60),  # cleared in October: a later run's
]
ITEMS = [
    item("m1", "matched", "2026-09-18", 1_150, group_id="g1", cleared_on="2026-09-20"),
    item("m2", "matched", "2026-08-14", 960, group_id="g2", cleared_on="2026-08-15"),
    item("m7", "matched", "2026-10-02", 600, group_id="g7", cleared_on="2026-10-03"),
    item("i1", "open", "2026-08-01", 500),  # old enough, under the cap: written off
    item("i2", "open", "2026-09-15", 400),  # too recent
    item("i3", "open", "2026-08-10", 5_000),  # over the cap: left for a person
    item("i4", "open", "2026-08-02", 200, role="b", data_source_id="stripe_balance_transactions"),  # the other side
    item("i6", "open", "2026-08-05", 300, currency="EUR"),  # the template takes no EUR journal: skipped
]


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> ReferenceBackend:
    set_up(engine)
    open_period(engine, period="2026-08", status="closed")
    for period in (PERIOD, "2026-10"):
        open_period(engine, period=period)
    ms = TEMPLATES[MS].model_copy(update={"entity_ids": ("US01",)})
    activate(engine, ConfigKind.MATCH_SET, MS, ms)
    for rule in (FEES, AGED, ADJUSTMENTS):
        activate(engine, ConfigKind.JOURNAL_RULE, rule.rule_id, rule)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(lake)
    lake.load(MATCH_GROUPS.key, readable(MATCH_GROUPS, GROUPS))
    lake.load(MATCH_ITEMS.key, readable(MATCH_ITEMS, ITEMS))
    return lake


def queued(client: TestClient, rule_id: str, period: str = PERIOD, user: str = PREPARER_2) -> dict[str, Any]:
    r = client.post(f"/api/v1/journal-rules/{rule_id}/runs", json={"entity_id": "US01", "period": period},
                    headers=h(user))  # fmt: skip
    assert r.status_code == 202, r.text
    out: dict[str, Any] = described(api_models.JournalRuleRun, r.json())
    return out


def run(client: TestClient, ctx: AppContext, rule_id: str, period: str = PERIOD) -> dict[str, Any]:
    """Queue a run and let the scheduler run it; the run as the API answers it after."""
    waiting = queued(client, rule_id, period)
    assert rules.run_queued(ctx) == 1
    r = client.get(f"/api/v1/journal-rule-runs/{waiting['run_id']}", headers=h(AUDITOR))
    assert r.status_code == 200, r.text
    out: dict[str, Any] = described(api_models.JournalRuleRun, r.json())
    return out


def journals(engine: Engine, rule_id: str) -> list[dict[str, Any]]:
    query = text(
        "SELECT j.journal_id, j.accounting_date, j.status, j.original_period, j.rule_version, j.created_by, "
        "j.source, j.bypass_reason, (SELECT json_agg(json_build_array(l.account, l.side, l.amount_minor, l.dimensions) "
        "ORDER BY l.line_no) FROM journal_lines l WHERE l.journal_id = j.journal_id) AS lines "
        "FROM journals j WHERE j.rule_id = :r ORDER BY j.accounting_date, j.number"
    )
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(query, {"r": rule_id}).mappings()]


def test_a_match_sets_differences_are_booked_once_each_in_their_own_period_or_as_prior_period_adjustments(
    client: TestClient, engine: Engine, ctx: AppContext, ready: ReferenceBackend
) -> None:
    first = run(client, ctx, FEES.rule_id)
    assert (first["status"], first["sources_read"], first["journals_made"], first["skipped"]) == (
        "succeeded",
        3,
        2,
        0,
    ), first["reason"]
    assert first["read_versions"] == {"match.groups": 0, "match.items": 0}
    assert (first["rule_version"], first["trigger"], first["more_to_read"]) == (1, "person", False)
    made = journals(engine, FEES.rule_id)
    assert [(str(j["accounting_date"]), j["original_period"]) for j in made] == [
        ("2026-09-01", "2026-08"),  # g2: its match cleared in August, which no longer takes entries
        ("2026-09-20", None),  # g1: the day its match cleared
    ]
    assert made[0]["lines"] == [["5030", "CR", 40, {}], ["1110", "DR", 40, STRIPE]]  # the difference below zero
    assert made[1]["lines"] == [["5030", "DR", 150, {}], ["1110", "CR", 150, STRIPE]]
    assert {(j["status"], j["source"], j["created_by"], j["rule_version"]) for j in made} == {
        ("approved", "rule", PREPARER, 1)  # posted directly: the sample matrix lets rule journals bypass, under its cap
    }
    assert all(j["bypass_reason"].startswith("journal rule fee_differences") for j in made)
    with engine.connect() as conn:
        links = conn.execute(text("SELECT group_id, difference_minor FROM journal_match_groups ORDER BY 1")).all()
    assert [tuple(r) for r in links] == [("g1", 150), ("g2", -40)]

    again = run(client, ctx, FEES.rule_id)  # booked: passed over
    assert (again["sources_read"], again["journals_made"]) == (3, 0)
    october = run(client, ctx, FEES.rule_id, "2026-10")  # g7's match cleared in October
    assert (october["journals_made"], [str(j["accounting_date"]) for j in journals(engine, FEES.rule_id)][-1]) == (
        1, "2026-10-03",
    )  # fmt: skip
    listed = client.get(f"/api/v1/journals?entity_id=US01&rule_id={FEES.rule_id}", headers=h(AUDITOR)).json()
    assert {j["journal_id"] for j in listed["items"]} == {str(j["journal_id"]) for j in journals(engine, FEES.rule_id)}
    assert client.get("/api/v1/journals?entity_id=US01&rule_id=aged_orders", headers=h(AUDITOR)).json()["items"] == []
    detail = client.get(f"/api/v1/journals/{made[1]['journal_id']}", headers=h(AUDITOR))
    shown = described(api_models.Journal, detail.json())
    assert (shown["source"], shown["rule_id"], shown["rule_version"], shown["original_period"]) == (
        "rule", "fee_differences", 1, None,
    )  # fmt: skip
    with engine.connect() as conn:
        audited = conn.execute(text("SELECT action FROM audit_events WHERE action LIKE 'journal_rule.%' ORDER BY seq"))
        assert [a for (a,) in audited] == ["journal_rule.queue", "journal_rule.succeeded"] * 3
    pack = download(client, CONTROLLER)  # September's evidence: its two runs, its journals' rule, their groups
    assert pack.status_code == 200, pack.text
    assert [r["journals_made"] for r in rows(pack.content, "journal_rule_runs.csv")] == ["2", "0"]
    assert {(j["rule_id"], j["original_period"]) for j in rows(pack.content, "journals.csv")} == {
        ("fee_differences", "2026-08"), ("fee_differences", ""),
    }  # fmt: skip
    assert {g["group_id"] for g in rows(pack.content, "journal_match_groups.csv")} == {"g1", "g2"}


def test_open_items_past_their_days_are_written_off_up_to_the_cap_for_review(
    client: TestClient, engine: Engine, ctx: AppContext, ready: ReferenceBackend
) -> None:
    done = run(client, ctx, AGED.rule_id)
    assert (done["sources_read"], done["journals_made"], done["skipped"]) == (3, 1, 1)  # i1, i3 (over the cap), i6
    (skip,) = done["skips"]
    assert (skip["kind"], skip["ref"]) == ("item", "i6")
    assert skip["why"].endswith("allows only USD")  # the standard template takes the functional currency only
    (written_off,) = journals(engine, AGED.rule_id)
    assert (written_off["status"], str(written_off["accounting_date"])) == ("pending_approval", "2026-09-01")
    assert written_off["original_period"] == "2026-08"  # dated in August, closed
    assert written_off["lines"] == [["9999", "DR", 500, {}], ["1110", "CR", 500, STRIPE]]
    with engine.connect() as conn:
        held = conn.execute(text("SELECT match_item_id, amount_minor FROM journal_match_items")).all()
    assert [tuple(r) for r in held] == [("i1", 500)]
    assert run(client, ctx, AGED.rule_id)["journals_made"] == 0  # held by its journal
    # a cancelled journal lets its item go: the next run books it again
    with engine.begin() as tx:
        tx.execute(text("UPDATE journals SET status = 'cancelled', cancelled_by = 't', cancelled_at = now() "
                        "WHERE journal_id = :j"),
                   {"j": written_off["journal_id"]})  # fmt: skip
    assert run(client, ctx, AGED.rule_id)["journals_made"] == 1


def test_a_reconciliations_adjustments_are_booked_at_its_periods_end_and_linked(
    client: TestClient, engine: Engine, ctx: AppContext, ready: ReferenceBackend
) -> None:
    assert client.post(RC, json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER)).status_code == 201
    for amount, description in ((300, "a reclass to book"), (-120, "a payable overstated")):
        added = add_item(client, "payables", kind="adjustment", amount_minor=amount, arose_on="2026-09-12",
                         description=description)  # fmt: skip
        assert added.status_code == 201, added.text
    assert add_item(client, "payables", kind="timing", amount_minor=50, arose_on="2026-09-13", description="in transit",
                    expected_clear_on="2026-10-05").status_code == 201  # fmt: skip
    done = run(client, ctx, ADJUSTMENTS.rule_id)
    assert (done["sources_read"], done["journals_made"]) == (2, 2)  # the timing item isn't an adjustment
    made = journals(engine, ADJUSTMENTS.rule_id)
    assert {str(j["accounting_date"]) for j in made} == {"2026-09-30"}  # the reconciliation's period's end
    assert sorted(j["lines"][0][1:3] for j in made) == [["CR", 120], ["DR", 300]]
    with engine.connect() as conn:
        linked = conn.execute(
            text("SELECT count(*) FROM reconciliation_items WHERE kind = 'adjustment' AND journal_id IS NOT NULL")
        ).scalar()
    assert linked == 2
    assert run(client, ctx, ADJUSTMENTS.rule_id)["sources_read"] == 0  # each has its journal now


def test_a_run_books_at_most_its_limit_and_says_more_wait_for_the_next_run(
    client: TestClient, engine: Engine, ctx: AppContext, ready: ReferenceBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rules, "MAX_SOURCES", 1)
    first = run(client, ctx, FEES.rule_id)
    assert (first["journals_made"], first["more_to_read"]) == (1, True)
    assert [str(j["accounting_date"]) for j in journals(engine, FEES.rule_id)] == ["2026-09-01"]  # the oldest first
    second = run(client, ctx, FEES.rule_id)
    assert (second["journals_made"], second["more_to_read"]) == (1, False)
    assert len(journals(engine, FEES.rule_id)) == 2


def test_a_journal_whose_submission_is_refused_stays_a_draft_linked_to_its_source_and_the_run_says_why(
    client: TestClient, engine: Engine, ctx: AppContext, ready: ReferenceBackend
) -> None:
    assert client.post(RC, json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER)).status_code == 201
    added = add_item(client, "payables", kind="adjustment", amount_minor=6_000_000, arose_on="2026-09-12",
                     description="a large reclass")  # fmt: skip
    assert added.status_code == 201, added.text
    done = run(client, ctx, ADJUSTMENTS.rule_id)
    assert (done["status"], done["journals_made"], done["skipped"]) == ("succeeded", 1, 1)
    (skip,) = done["skips"]
    assert skip["why"].startswith("drafted: An attachment is required: template sample_standard_journal"), skip
    (draft,) = journals(engine, ADJUSTMENTS.rule_id)
    assert (draft["status"], draft["created_by"]) == ("draft", PREPARER)  # its owner attaches the document, submits
    assert run(client, ctx, ADJUSTMENTS.rule_id)["journals_made"] == 0  # the draft books it already


def test_runs_are_queued_by_preparers_or_settled_matching_runs_and_run_by_the_scheduler(
    client: TestClient, engine: Engine, ctx: AppContext, ready: ReferenceBackend
) -> None:
    body = {"entity_id": "US01", "period": PERIOD}
    assert client.post(f"/api/v1/journal-rules/{FEES.rule_id}/runs", json=body, headers=h(AUDITOR)).status_code == 403
    assert client.post(f"/api/v1/journal-rules/{FEES.rule_id}/runs", json=body, headers=h(OUTSIDER)).status_code == 404
    assert client.post("/api/v1/journal-rules/no_such_rule/runs", json=body, headers=h(PREPARER_2)).status_code == 404
    first = queued(client, FEES.rule_id)
    assert (first["status"], first["requested_by"]) == ("queued", PREPARER_2)
    assert queued(client, FEES.rule_id, user=PREPARER)["run_id"] == first["run_id"]  # one waiting at a time
    with engine.begin() as tx:  # a settled matching run of the match set queues one for the first open period
        settled = {"run_id": uuid.uuid4(), "entity_id": "US01", "match_set_id": MS}
        assert rules.after_matching(tx, settled) == 1  # type: ignore[arg-type]  # the aged-orders rule; fees waits already
    assert rules.run_queued(ctx) == 2
    listed = client.get(f"/api/v1/journal-rules/{AGED.rule_id}/runs?entity_id=US01", headers=h(AUDITOR))
    page = described(api_models.JournalRuleRunList, listed.json())
    assert len(page["items"]) == 1, [(i["trigger"], i["status"], i["requested_by"]) for i in page["items"]]
    ((by_matching),) = page["items"]
    assert (by_matching["trigger"], by_matching["requested_by"], by_matching["status"]) == (
        "matching_run", rules.SYSTEM, "succeeded",
    )  # fmt: skip
    assert (  # no role in the entity: as if it weren't there
        client.get(f"/api/v1/journal-rules/{AGED.rule_id}/runs?entity_id=EU01", headers=h(AUDITOR)).status_code == 404
    )
    # a run whose instance stopped is failed after an hour, and can be queued again
    stuck = queued(client, FEES.rule_id)
    with engine.begin() as tx:
        tx.execute(text("UPDATE journal_rule_runs SET status = 'running', started_at = now() - INTERVAL '2 hours' "
                        "WHERE run_id = :id"), {"id": stuck["run_id"]})  # fmt: skip
    assert rules.run_queued(ctx) == 0
    gone = client.get(f"/api/v1/journal-rule-runs/{stuck['run_id']}", headers=h(AUDITOR)).json()
    assert (gone["status"], gone["reason"]) == ("failed", "the run was interrupted; queue it again")


def test_an_entitys_active_rules_are_summarised_with_their_latest_run_for_its_journal_readers(
    client: TestClient, ctx: AppContext, ready: ReferenceBackend
) -> None:
    done = run(client, ctx, FEES.rule_id)
    r = client.get("/api/v1/journal-rule-summary?entity_id=US01", headers=h(AUDITOR))
    summary = described(api_models.JournalRuleSummary, r.json())
    assert [(i["rule"]["rule_id"], i["version"]) for i in summary["items"]] == [
        ("aged_orders", 1), ("fee_differences", 1), ("payables_adjustments", 1),
    ]  # fmt: skip
    latest = {i["rule"]["rule_id"]: i["latest_run"] for i in summary["items"]}
    assert latest["fee_differences"]["run_id"] == done["run_id"]
    assert latest["aged_orders"] is None  # never run
    assert client.get("/api/v1/journal-rule-summary?entity_id=US01", headers=h(OUTSIDER)).status_code == 404
    assert client.get("/api/v1/journal-rule-summary?entity_id=EU01", headers=h(AUDITOR)).status_code == 404


def test_a_run_skips_whatever_the_rules_owner_can_no_longer_prepare(
    client: TestClient, engine: Engine, ctx: AppContext, ready: ReferenceBackend
) -> None:
    with engine.begin() as tx:
        tx.execute(text("UPDATE role_assignments SET revoked_at = now(), revoked_by = 't' WHERE user_id = :u"),
                   {"u": PREPARER})  # fmt: skip
    done = run(client, ctx, FEES.rule_id)
    assert (done["journals_made"], done["skipped"]) == (0, 2)
    assert {s["why"] for s in done["skips"]} == {f"The rule's owner can't prepare journals: {PREPARER} in US01"}
    assert journals(engine, FEES.rule_id) == []
