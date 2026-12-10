"""Journal rules as configuration (Gate 16b-1): what a rule names is checked when it is saved and activated, and
nothing an active rule reads can be retired, or dropped by a new version, from under it."""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from test_journaling_configs_api import APPROVER, AUTHOR, activate, create, h, samples, step, to_approved

from close_contracts.default_sources import BY_ID as SOURCES
from close_contracts.templates import BY_ID as TEMPLATES

pytestmark = pytest.mark.pg
RULES = "journal-rules"


@pytest.fixture
def people(engine: Engine) -> None:
    for scope in ("GLOBAL", "US01", "EU01"):
        assign(engine, AUTHOR, "config_author", scope)
        assign(engine, APPROVER, "config_approver", scope)
    assign(engine, "1001", "journal_preparer", "US01")  # the sample rules' owner
    assign(engine, "1004", "controller", "US01")  # the sample profiles' reviewer and approver
    assign(engine, "1005", "journal_approver_l2", "US01")


def sample(sample_id: str, **spec: Any) -> dict[str, Any]:
    body = next(b for b in samples(RULES) if b["spec"]["rule_id"] == sample_id)
    return body | {"spec": body["spec"] | spec}


def ready(client: TestClient, *, matrix: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """What the sample rules name, active: the chart, dimensions, entities, a matrix, the standard template, the
    reconciliation profiles, and the orders-to-Stripe match set in US01 with its two data sources."""
    active = {}
    for resource in ("accounts", "dimensions", "entities"):
        activate(client, resource, samples(resource)[0])
    active["matrix"] = activate(client, "approval-matrices", matrix or samples("approval-matrices")[0])
    standard = next(b for b in samples("journal-templates") if b["spec"]["template_id"] == "sample_standard_journal")
    active["template"] = activate(client, "journal-templates", standard)
    active["profiles"] = activate(client, "reconciliation-profiles", samples("reconciliation-profiles")[0])
    for source_id in ("orders", "stripe_balance_transactions"):
        spec = SOURCES[source_id].model_dump(mode="json")
        active[source_id] = activate(client, "data-sources", {"effective_from": "2026-06-01", "spec": spec})
    spec = TEMPLATES["t1_orders_stripe"].model_dump(mode="json") | {"entity_ids": ["US01"]}
    active["match_set"] = activate(client, "match-sets", {"effective_from": "2026-06-01", "spec": spec})
    return active


def codes(r: Any) -> set[tuple[str, str]]:
    return {(i["code"], i["path"]) for i in r.json()["issues"]}


def test_a_rule_names_a_template_its_lines_fit_and_a_source_covering_its_entity(
    client: TestClient, people: None
) -> None:
    ready(client)
    for change, issue in (
        ({"template_id": "nowhere"}, ("unknown_template", "/template_id")),
        ({"amount_line": {"account": "8888"}}, ("unknown_account", "/amount_line/account")),
        ({"source": {"kind": "match_differences", "match_set_id": "t9_unknown"}},
         ("unknown_match_set", "/source/match_set_id")),
        ({"entity_id": "EU01"}, ("match_set_not_in_entity", "/source/match_set_id")),
    ):  # fmt: skip
        r = create(client, RULES, sample("sample_psp_fee_differences", **change))
        assert r.status_code == 422, r.text
        assert issue in codes(r), r.json()
    for change, issue in (
        ({"source": {"kind": "reconciliation_adjustments", "profile_id": "no_such_profile"}},
         ("unknown_profile", "/source/profile_id")),
        ({"entity_id": "EU01"}, ("profile_not_in_entity", "/source/profile_id")),
    ):  # fmt: skip
        r = create(client, RULES, sample("sample_cash_adjustments", **change))
        assert r.status_code == 422, r.text
        assert issue in codes(r), r.json()
    assert create(client, RULES, sample("sample_cash_adjustments")).status_code == 201


def test_activating_a_rule_needs_an_owner_who_prepares_there_and_a_matrix_that_lets_it_post_directly(
    client: TestClient, engine: Engine, people: None
) -> None:
    closed = samples("approval-matrices")[0]
    closed = closed | {"spec": closed["spec"] | {"bypass": closed["spec"]["bypass"] | {"rules": False}}}
    ready(client, matrix=closed)
    r = step(client, RULES, to_approved(client, RULES, sample("sample_psp_fee_differences", owner="1009")), "activate",
             APPROVER)  # fmt: skip
    assert r.status_code == 409, r.text
    assert codes(r) == {("owner_lacks_role", "/owner"), ("bypass_not_allowed", "/posting")}
    reviewed = sample("sample_psp_fee_differences", rule_id="reviewed_fee_differences", posting="review")
    assert activate(client, RULES, reviewed)["entity_ids"] == ["US01"]
    assign(engine, "1009", "journal_preparer", "EU01")  # a preparer elsewhere isn't one here
    r = step(client, RULES, to_approved(client, RULES, sample("sample_cash_adjustments", owner="1009")), "activate",
             APPROVER)  # fmt: skip
    assert codes(r) == {("owner_lacks_role", "/owner")}


def test_nothing_an_active_rule_reads_or_books_through_can_be_retired_or_dropped(
    client: TestClient, people: None
) -> None:
    active = ready(client)
    fees = activate(client, RULES, sample("sample_psp_fee_differences"))
    cash = activate(client, RULES, sample("sample_cash_adjustments"))
    for key, resource in (("template", "journal-templates"), ("match_set", "match-sets"),
                          ("profiles", "reconciliation-profiles")):  # fmt: skip
        r = step(client, resource, active[key], "retire", APPROVER, effective_to="2027-01-01")
        assert r.status_code == 409, (resource, r.text)
        assert r.json()["detail"].split(";")[0].endswith(("sample_psp_fee_differences", "sample_cash_adjustments")), (
            r.text
        )
    # a new version that drops what an active rule reads can't be activated either
    ms_spec = TEMPLATES["t1_orders_stripe"].model_dump(mode="json") | {"entity_ids": ["EU01"]}
    elsewhere = client.post(f"/api/v1/match-sets/{active['match_set']['config_id']}/versions",
                            json={"effective_from": "2026-07-01", "spec": ms_spec}, headers=h(AUTHOR))  # fmt: skip
    assert elsewhere.status_code == 201, elsewhere.text
    v = step(client, "match-sets", elsewhere.json(), "submit", AUTHOR).json()
    v = step(client, "match-sets", v, "approve", APPROVER).json()
    r = step(client, "match-sets", v, "activate", APPROVER)
    assert (r.status_code, codes(r)) == (409, {("match_set_in_use", "/entity_ids")}), r.text
    profiles = samples("reconciliation-profiles")[0]["spec"]
    fewer = profiles | {"profiles": [p for p in profiles["profiles"] if p["profile_id"] != "cash_operating"]}
    dropped = client.post(f"/api/v1/reconciliation-profiles/{active['profiles']['config_id']}/versions",
                          json={"effective_from": "2026-07-01", "spec": fewer}, headers=h(AUTHOR))  # fmt: skip
    assert dropped.status_code == 201, dropped.text
    v = step(client, "reconciliation-profiles", dropped.json(), "submit", AUTHOR).json()
    v = step(client, "reconciliation-profiles", v, "approve", APPROVER).json()
    r = step(client, "reconciliation-profiles", v, "activate", APPROVER)
    assert (r.status_code, codes(r)) == (409, {("profile_in_use", "/profiles")}), r.text
    # once the rules are retired, all of it can go
    for rule in (fees, cash):
        assert step(client, RULES, rule, "retire", APPROVER, effective_to="2027-01-01").status_code == 200
    assert step(client, "journal-templates", active["template"], "retire", APPROVER,
                effective_to="2027-01-01").status_code == 200  # fmt: skip
