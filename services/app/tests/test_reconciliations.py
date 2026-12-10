"""Account reconciliations in the control plane (Gate 8c-1).

- **Profiles** are refused for an unknown account, an entity outside the set, or a person without the close's role
  (the contracts' tests refuse duplicate ids and a preparer who reviews or approves).
- **Generating** makes one reconciliation per profile due (monthly, and quarterly in a quarter's last month), frozen
  against later versions, and carries the previous certified reconciliation's items with the days they arose.
- **Balances and items.** The unexplained difference is exact, items age from the day they arose, and a balance read
  before the ledger changed is refused at a sign-off and at the close.
- **Certification** follows its people: only the assignee acts, nobody signs off their own preparation, high risk
  needs its approver, a send-back reopens, and reopens and reassignments are kept and audited.
- **Auto-certification** certifies by each rule when it holds, never for high risk, with its evidence.
- **The close** waits for every reconciliation, certified and current, and ``reconciliations_certified`` checks them.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from apptestkit import assign, described
from fastapi.testclient import TestClient
from journalkit import (
    APPROVER_1,
    APPROVER_2,
    AUDITOR,
    CONTROLLER,
    OUTSIDER,
    PERIOD,
    PREPARER,
    activate,
    approved,
    create,
    h,
    open_period,
    set_up,
)
from sqlalchemy import Engine, text
from test_journal_fx import _alembic
from test_journal_posting import play_job
from test_journal_posting import start_run as start_posting
from test_ledger import rollup

from close_app import api_models
from close_app.close import gate, reconciliations
from close_app.context import SCHEMA_HEAD, AppContext
from close_contracts.config.close import CloseChecklist, CloseTask, TaskReminders
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import ReconProfile, ReconProfiles
from close_contracts.templates import BY_ID
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg

US01 = ("US01",)
PEOPLE = {"preparer": PREPARER, "reviewer": APPROVER_1, "entities": US01}
PROFILES = ReconProfiles(
    profiles_id="test_reconciliations",
    name="Test reconciliations",
    profiles=(
        ReconProfile(profile_id="cash", name="Cash", account="1010", risk="high", approver=APPROVER_2, **PEOPLE),
        ReconProfile(profile_id="clearing", name="PSP clearing", account="1110", tolerance_minor={"USD": 100},
                     **PEOPLE),
        ReconProfile(profile_id="suspense", name="Suspense", account="9999", risk="low", auto_certify="zero_balance",
                     **PEOPLE),
        ReconProfile(profile_id="reserve", name="Reserve", account="2310", risk="low", frequency="quarterly",
                     auto_certify="within_tolerance_of_last", tolerance_minor={"USD": 10_000}, **PEOPLE),
        ReconProfile(profile_id="payables", name="Payables", account="2010", auto_certify="no_activity", **PEOPLE),
    ),
)  # fmt: skip
RC = "/api/v1/reconciliations"


ERP = "7101"  # confirms postings (integration_client)


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> None:
    set_up(engine)
    for period in ("2026-06", "2026-08", PERIOD, "2026-10"):
        open_period(engine, period=period)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(lake)


def gl(lake: ReferenceBackend, *rows: dict[str, Any]) -> None:
    """The GL's rollups (and no manual journal lines, unless a posting job adds them)."""
    lake.load("ledger.gl_rollup_lines", list(rows))
    if not lake.snapshots.get("ledger.journal_lines"):
        lake.load("ledger.journal_lines", [])


def close_period(client: TestClient, period: str) -> Any:
    etag = client.get(f"/api/v1/periods/US01/{period}", headers=h(CONTROLLER)).json()["etag"]
    return client.post(f"/api/v1/periods/US01/{period}:close", headers=h(CONTROLLER, etag))


def ledger_changes(engine: Engine) -> None:
    """A journaling run settled now, with lines written: the ledger's last change."""
    digest = uuid.uuid4().hex * 2
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO config_snapshots (snapshot_hash, purpose, configuration_hash, entity_id, content, "
                "created_by) VALUES (:h, 'journaling', :h, 'US01', '{}'::jsonb, 't')"
            ),
            {"h": digest},
        )
        tx.execute(
            text(
                "INSERT INTO journaling_runs (run_id, entity_id, requested_by, snapshot_hash, configuration_hash, "
                "status, lines_written, reconciled_at) VALUES (:id, 'US01', 't', :h, :h, 'reconciled', 1, "
                "clock_timestamp())"
            ),
            {"id": uuid.uuid4(), "h": digest},
        )


def generate(client: TestClient, period: str = PERIOD, user: str = CONTROLLER) -> Any:
    return client.post(RC, json={"entity_id": "US01", "period": period}, headers=h(user))


def act(client: TestClient, profile_id: str, verb: str, user: str, period: str = PERIOD, **body: Any) -> Any:
    return client.post(f"{RC}/US01/{period}/{profile_id}:{verb}", json=body or None, headers=h(user))


def done(
    client: TestClient, profile_id: str, verb: str, user: str, period: str = PERIOD, **body: Any
) -> dict[str, Any]:
    r = act(client, profile_id, verb, user, period, **body)
    assert r.status_code == 200, (profile_id, verb, r.text)
    out: dict[str, Any] = described(api_models.Reconciliation, r.json())
    return out


def detail(client: TestClient, profile_id: str, period: str = PERIOD) -> dict[str, Any]:
    r = client.get(f"{RC}/US01/{period}/{profile_id}", headers=h(AUDITOR))
    assert r.status_code == 200, r.text
    out: dict[str, Any] = described(api_models.ReconciliationDetail, r.json())
    return out


def add_item(client: TestClient, profile_id: str, period: str = PERIOD, user: str = PREPARER, **item: Any) -> Any:
    return client.post(f"{RC}/US01/{period}/{profile_id}/items", json=item, headers=h(user))


def certify(client: TestClient, profile_id: str, period: str = PERIOD, *, items_minor: int = 0) -> dict[str, Any]:
    """Refresh, support with the GL balance less ``items_minor``, prepare, review, and approve when high risk."""
    gl_minor = done(client, profile_id, "refresh", PREPARER, period)["gl_minor"]
    done(client, profile_id, "support", PREPARER, period, supporting_minor=gl_minor - items_minor, note="statement")
    done(client, profile_id, "prepare", PREPARER, period)
    out = done(client, profile_id, "review", APPROVER_1, period)
    if out["status"] == "reviewed":
        out = done(client, profile_id, "approve", APPROVER_2, period)
    assert out["status"] == "certified"
    return out


def history(client: TestClient, profile_id: str, period: str = PERIOD) -> list[tuple[str, str]]:
    return [(e["action"], e["actor"]) for e in detail(client, profile_id, period)["history"]]


def audited(engine: Engine, action: str) -> int:
    with engine.connect() as conn:
        found = conn.execute(text("SELECT count(*) FROM audit_events WHERE action = :a"), {"a": action}).scalar_one()
    return int(found)


# ---------------------------------------------------------------------------------------------- profiles


def test_profiles_need_accounts_in_the_chart_entities_in_the_set_and_people_with_the_roles(
    client: TestClient, engine: Engine
) -> None:
    set_up(engine)
    assign(engine, "author", "config_author", "GLOBAL")
    assign(engine, "approver", "config_approver", "GLOBAL")
    author = {"X-Forwarded-User": "author", "X-Forwarded-Email": "a@x"}
    approver = {"X-Forwarded-User": "approver", "X-Forwarded-Email": "b@x"}
    spec = PROFILES.model_dump(mode="json")
    base = "/api/v1/reconciliation-profiles"

    def save(body: dict[str, Any], key: str) -> Any:
        return client.post(base, json={"effective_from": "2026-06-01", "spec": body},
                           headers=author | {"Idempotency-Key": key})  # fmt: skip

    unknown = spec | {"profiles": [spec["profiles"][0] | {"account": "0001"}, *spec["profiles"][1:]]}
    r = save(unknown, "k-unknown-account")
    assert (r.status_code, r.json()["issues"][0]["code"], r.json()["issues"][0]["path"]) == (
        422,
        "unknown_account",
        "/profiles/0/account",
    )
    outside = spec | {"profiles": [spec["profiles"][0] | {"entities": ["XX01"]}, *spec["profiles"][1:]]}
    assert save(outside, "k-outside").json()["issues"][0]["code"] == "unknown_entity"
    twice = spec | {"profiles": [*spec["profiles"], spec["profiles"][0]]}
    assert save(twice, "k-twice").status_code == 422  # the contracts refuse a duplicate id
    # Stage 15e-3: a supporting balance from a match set names a saved one that matches in the profile's entities.
    elsewhere = BY_ID["t3_stripe_bank_bai2_us01"].model_copy(
        update={"match_set_id": "eu_bank", "entity_ids": ("EU01",)}
    )
    activate(engine, ConfigKind.MATCH_SET, "eu_bank", elsewhere)
    for match_set_id, code, key in (
        ("nope", "unknown_match_set", "k-no-match-set"),
        ("eu_bank", "match_set_entity", "k-elsewhere"),
    ):
        matching = {"supporting": "match_set", "matching": {"match_set_id": match_set_id, "side": "a"}}
        r = save(spec | {"profiles": [spec["profiles"][0] | matching, *spec["profiles"][1:]]}, key)
        assert (r.status_code, [(i["code"], i["path"]) for i in r.json()["issues"]]) == (
            422,
            [(code, "/profiles/0/matching/match_set_id")],
        )
    strangers = spec | {"profiles": [spec["profiles"][0] | {"reviewer": AUDITOR, "approver": OUTSIDER}]}
    created = save(strangers, "k-strangers")
    assert created.status_code == 201, created.text
    v = created.json()
    path = f"{base}/{v['config_id']}/versions/1"
    for verb, who in (("submit", author), ("approve", approver)):
        v = client.post(f"{path}:{verb}", headers=who | {"Idempotency-Key": f"k-{verb}", "If-Match": v["etag"]}).json()
    on = approver | {"Idempotency-Key": "k-activate", "If-Match": v["etag"]}
    activated = client.post(f"{path}:activate", headers=on)
    assert activated.status_code == 409
    assert {(i["code"], i["path"]) for i in activated.json()["issues"]} == {
        ("reviewer_lacks_role", "/profiles/0/reviewer"),  # an auditor can't review the close
        ("approver_lacks_role", "/profiles/0/approver"),  # EU01's preparer has no role in US01
    }


# ---------------------------------------------------------------------------------------------- generating


def test_generating_makes_the_due_reconciliations_frozen_against_later_versions(
    client: TestClient, engine: Engine, ready: None
) -> None:
    september = generate(client)
    assert september.status_code == 201, september.text
    made = described(api_models.GeneratedReconciliations, september.json())
    assert sorted(made["generated"]) == ["cash", "clearing", "payables", "reserve", "suspense"]  # a quarter's end
    assert generate(client, user=PREPARER).status_code == 403  # the controller generates
    again = generate(client)
    assert (again.status_code, again.json()["title"]) == (409, "The period's reconciliations are generated")
    october = described(api_models.GeneratedReconciliations, generate(client, "2026-10").json())
    assert "reserve" not in october["generated"]  # quarterly: not due in October
    first = detail(client, "clearing", "2026-10")
    assert (first["reviewer"], first["tolerance_minor"], first["currency"]) == (APPROVER_1, 100, "USD")
    later = PROFILES.model_copy(
        update={
            "profiles": (
                PROFILES.profiles[1].model_copy(update={"reviewer": CONTROLLER, "tolerance_minor": {"USD": 5}}),
                ReconProfile(profile_id="stored", name="Stored value", account="2210", **PEOPLE),
            )
        }
    )
    with engine.begin() as tx:
        tx.execute(text("UPDATE config_versions SET status = 'retired' WHERE kind = 'reconciliation_profiles'"))
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, later, version=2)
    frozen = detail(client, "clearing", "2026-10")
    assert (frozen["reviewer"], frozen["tolerance_minor"], frozen["profiles_version"]) == (APPROVER_1, 100, 1)
    added = described(api_models.GeneratedReconciliations, generate(client, "2026-10").json())
    assert (added["generated"], added["profiles_version"]) == (["stored"], 2)  # only what the new version made due
    summary = client.get(f"{RC}/summary?entity_id=US01&period=2026-10", headers=h(AUDITOR))
    counted = described(api_models.ReconciliationSummary, summary.json())
    assert (counted["total"], counted["by_status"]["open"], counted["not_generated"]) == (5, 5, 0)
    page = client.get(f"{RC}?entity_id=US01&period=2026-10&limit=2", headers=h(AUDITOR))
    first_page = described(api_models.ReconciliationPage, page.json())
    assert [r["account"] for r in first_page["items"]] == ["1010", "1110"]  # by account
    rest = client.get(f"{RC}?entity_id=US01&period=2026-10&limit=2&cursor={first_page['next_cursor']}",
                      headers=h(AUDITOR)).json()  # fmt: skip
    assert [r["account"] for r in rest["items"]] == ["2010", "2210"]
    assert client.get(f"{RC}?entity_id=US01&period=2026-10", headers=h(OUTSIDER)).status_code == 404


def test_items_carry_from_the_previous_certified_reconciliation_with_the_days_they_arose(
    client: TestClient,
    engine: Engine,
    ctx: AppContext,
    fake: FakeComputeBackend,
    lake: ReferenceBackend,
    relay: Relay,
    ready: None,
) -> None:
    posted = approved(client, create(client))
    confirmed = approved(client, create(client))
    run = start_posting(client)
    assert run.status_code == 202, run.text
    play_job(engine, relay, ctx, fake, lake, run.json()["run_id"])  # the journals post in September
    assign(engine, ERP, "integration_client", "US01")
    erp = {"entries": [{"journal_id": confirmed["journal_id"], "document_id": "ERP-US01-000001"}]}
    assert client.post("/api/v1/posting/status", json=erp, headers=h(ERP)).status_code == 200  # and the ERP has one
    draft = create(client)
    assert generate(client).status_code == 201
    items = [
        {"kind": "timing", "description": "settlement in transit", "amount_minor": 1_000, "arose_on": "2026-08-20",
         "expected_clear_on": "2026-10-03", "reference": "STL-1"},
        {"kind": "adjustment", "description": "posted reclass", "amount_minor": 500, "arose_on": "2026-09-10",
         "journal_id": posted["journal_id"]},
        {"kind": "adjustment", "description": "confirmed reclass", "amount_minor": 700, "arose_on": "2026-09-11",
         "journal_id": confirmed["journal_id"]},
        {"kind": "adjustment", "description": "reclass to post", "amount_minor": 300, "arose_on": "2026-09-12",
         "journal_id": draft["journal_id"]},
        {"kind": "list_component", "description": "open captures", "amount_minor": 200, "arose_on": "2026-09-30"},
    ]  # fmt: skip
    done(client, "clearing", "refresh", PREPARER)
    for item in items:
        added = add_item(client, "clearing", **item)
        assert added.status_code == 201, added.text
        described(api_models.ItemAdded, added.json())
    certify(client, "clearing", items_minor=2_700)
    october = described(api_models.GeneratedReconciliations, generate(client, "2026-10").json())
    assert october["carried_items"] == 3  # not the adjustments whose journals have posted, the ERP's confirmed one too
    carried = detail(client, "clearing", "2026-10")
    listed = {(i["description"], i["arose_on"], i["age_days"], i["age_bucket"]) for i in carried["items"]}
    assert listed == {
        ("settlement in transit", "2026-08-20", 72, "61-90"),  # its original day, aged at October's end
        ("reclass to post", "2026-09-12", 49, "31-60"),
        ("open captures", "2026-09-30", 31, "31-60"),
    }
    assert all(i["carried_from"] for i in carried["items"])
    assert carried["items_minor"] == 1_500
    assert carried["ages"]["61-90"] == {"count": 1, "amount_minor": 1_000}


# ---------------------------------------------------------------------------------------------- balances and items


def test_the_unexplained_difference_is_exact_and_items_age_from_the_day_they_arose(
    client: TestClient, engine: Engine, lake: ReferenceBackend, ready: None
) -> None:
    gl(lake, rollup("2026-08", "1110", "DR", 50_000), rollup(PERIOD, "1110", "DR", 12_345),
       rollup(PERIOD, "1110", "CR", 345))  # fmt: skip
    assert generate(client).status_code == 201
    assert act(client, "clearing", "support", PREPARER, supporting_minor=1, note="x").status_code == 200
    assert act(client, "clearing", "prepare", PREPARER).json()["title"] == "Refresh the GL balance first"
    read = done(client, "clearing", "refresh", PREPARER)
    assert (read["gl_minor"], read["activity_minor"], read["current"]) == (62_000, 12_000, True)
    read = done(client, "clearing", "support", PREPARER, supporting_minor=59_600, note="provider statements")
    assert (read["unexplained_minor"], read["within_tolerance"]) == (2_400, False)
    refused = act(client, "clearing", "prepare", PREPARER)
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "24.00 USD is unexplained; the tolerance is 1.00 USD",
    )
    for bad, why in (
        ({"kind": "timing", "description": "x", "amount_minor": 1, "arose_on": "2026-10-01",
          "expected_clear_on": "2026-10-02"}, "An item can't arise after the period"),
        ({"kind": "timing", "description": "x", "amount_minor": 1, "arose_on": "2026-09-01"},
         "A timing item needs the day it is expected to clear"),
        ({"kind": "list_component", "description": "x", "amount_minor": 0, "arose_on": "2026-09-01"},
         "An item needs an amount"),
        ({"kind": "adjustment", "description": "x", "amount_minor": 1, "arose_on": "2026-09-01",
          "journal_id": str(uuid.uuid4())}, "The journal isn't the entity's"),
    ):  # fmt: skip
        r = add_item(client, "clearing", **bad)
        assert (r.status_code, r.json()["title"]) == (422, why)
    timing = add_item(client, "clearing", kind="timing", description="in transit", amount_minor=2_000,
                      arose_on="2026-07-15", expected_clear_on="2026-10-05")  # fmt: skip
    assert add_item(client, "clearing", kind="list_component", description="open", amount_minor=300,
                    arose_on="2026-09-30").status_code == 201  # fmt: skip
    wrong = add_item(client, "clearing", kind="adjustment", description="duplicate", amount_minor=100,
                     arose_on="2026-06-01")  # fmt: skip
    not_mine = add_item(client, "clearing", user=CONTROLLER, kind="list_component", description="x", amount_minor=1,
                        arose_on="2026-09-01")  # fmt: skip
    assert not_mine.status_code == 409  # the preparer's, not the controller's
    found = detail(client, "clearing")
    assert (found["items_minor"], found["unexplained_minor"], found["within_tolerance"]) == (2_400, 0, True)
    ages = {i["description"]: (i["age_days"], i["age_bucket"]) for i in found["items"]}
    assert ages == {"in transit": (77, "61-90"), "open": (0, "0-30"), "duplicate": (121, "over-90")}
    removed = client.post(f"{RC}/US01/{PERIOD}/clearing/items/{wrong.json()['item_id']}:remove", headers=h(PREPARER))
    assert removed.json()["unexplained_minor"] == 100  # within the tolerance of 1.00
    after = detail(client, "clearing")
    assert [i["removed"] for i in after["items"] if i["description"] == "duplicate"] == [True]  # its row stays
    assert after["ages"]["over-90"] == {"count": 0, "amount_minor": 0}
    linked = client.post(f"{RC}/US01/{PERIOD}/clearing/items/{timing.json()['item_id']}:link",
                         json={"journal_id": create(client)["journal_id"]}, headers=h(PREPARER))  # fmt: skip
    assert linked.status_code == 200, linked.text
    ledger_changes(engine)  # a balance read before the ledger changed is no longer current
    stale = act(client, "clearing", "prepare", PREPARER)
    assert (stale.status_code, stale.json()["title"]) == (409, "The GL balance isn't current")
    assert done(client, "clearing", "refresh", PREPARER)["current"] is True
    assert done(client, "clearing", "prepare", PREPARER)["status"] == "prepared"
    edit = add_item(client, "clearing", kind="list_component", description="late", amount_minor=1,
                    arose_on="2026-09-01")  # fmt: skip
    assert (edit.status_code, edit.json()["title"]) == (409, "Cannot change a prepared reconciliation")


# ---------------------------------------------------------------------------------------------- certification


def test_certification_follows_its_people(client: TestClient, engine: Engine, ready: None) -> None:
    assert generate(client).status_code == 201
    assert act(client, "cash", "refresh", CONTROLLER).json()["title"] == "The reconciliation's preparer is someone else"
    assert act(client, "cash", "refresh", OUTSIDER).status_code == 404  # outside the caller's entities
    done(client, "cash", "refresh", PREPARER)
    done(client, "cash", "support", PREPARER, supporting_minor=0, note="bank statement")
    assert done(client, "cash", "prepare", PREPARER)["allowed_actions"] == ["refresh"]
    assert act(client, "cash", "review", APPROVER_2).json()["title"] == "The reconciliation's reviewer is someone else"
    reviewed = done(client, "cash", "review", APPROVER_1)
    assert (reviewed["status"], reviewed["certified_at"]) == ("reviewed", None)  # high risk: its approver certifies
    assert act(client, "cash", "approve", APPROVER_1).json()["title"] == "The reconciliation's approver is someone else"
    sent = done(client, "cash", "send-back", APPROVER_2, reason="attach the bank statement")
    assert (sent["status"], sent["prepared_by"], sent["reviewed_by"]) == ("open", None, None)
    done(client, "cash", "prepare", PREPARER)
    done(client, "cash", "review", APPROVER_1)
    certified = done(client, "cash", "approve", APPROVER_2)
    assert (certified["status"], certified["approved_by"]) == ("certified", APPROVER_2)
    assert (
        act(client, "clearing", "approve", APPROVER_2).json()["title"] == "Only a high-risk reconciliation is approved"
    )
    refused = act(client, "cash", "reassign", CONTROLLER, approver=CONTROLLER)
    assert refused.json()["title"] == "A certified reconciliation can't be reassigned"
    assert act(client, "cash", "reopen", APPROVER_1, reason="no").status_code == 403  # the controller reopens
    done(client, "cash", "reopen", CONTROLLER, reason="the statement was restated")
    same = act(client, "cash", "reassign", CONTROLLER, reviewer=PREPARER)
    assert same.json()["title"] == "The preparer, the reviewer and the approver must be different people"
    lacking = act(client, "cash", "reassign", CONTROLLER, approver=AUDITOR)
    assert (lacking.status_code, lacking.json()["title"]) == (422, "The user can't take the reconciliation")
    assert act(client, "clearing", "reassign", CONTROLLER, approver=CONTROLLER).status_code == 422  # not high risk
    assert done(client, "cash", "reassign", CONTROLLER, approver=CONTROLLER)["approver"] == CONTROLLER
    # Nobody reviews their own preparation: the controller prepares, and is then made the reviewer.
    done(client, "clearing", "reassign", CONTROLLER, preparer=CONTROLLER)
    done(client, "clearing", "refresh", CONTROLLER)
    done(client, "clearing", "support", CONTROLLER, supporting_minor=0, note="provider statements")
    done(client, "clearing", "prepare", CONTROLLER)
    done(client, "clearing", "reassign", CONTROLLER, preparer=PREPARER, reviewer=CONTROLLER)
    own = act(client, "clearing", "review", CONTROLLER)
    assert own.json()["title"] == "A reviewer can't review their own preparation"
    seen = client.get(f"{RC}/US01/{PERIOD}/clearing", headers=h(CONTROLLER)).json()["allowed_actions"]
    assert seen == ["send_back", "reopen", "reassign"]  # never "review"
    kept = history(client, "cash")
    assert [a for a, _ in kept] == [
        "generate", "refresh", "support", "prepare", "review", "send_back", "prepare", "review", "approve", "reopen",
        "reassign",
    ]  # fmt: skip
    assert ("reopen", CONTROLLER) in kept
    assert (audited(engine, "close.reconciliation.reopen"), audited(engine, "close.reconciliation.reassign")) == (1, 3)


# ---------------------------------------------------------------------------------------------- auto-certification


def test_each_auto_certification_rule_certifies_when_it_holds_and_never_for_high_risk(
    client: TestClient, engine: Engine, lake: ReferenceBackend, ready: None
) -> None:
    gl(lake, rollup("2026-06", "2310", "CR", 1_000_000), rollup("2026-06", "2010", "CR", 70_000),
       rollup(PERIOD, "2310", "CR", 5_000))  # fmt: skip
    assert generate(client, "2026-06").status_code == 201  # June: a quarter's end, so the reserve is due
    june_reserve = done(client, "reserve", "refresh", PREPARER, "2026-06")
    assert june_reserve["status"] == "open"  # nothing was certified before it
    certify(client, "reserve", "2026-06")
    assert generate(client, "2026-08").status_code == 201
    certify(client, "payables", "2026-08")
    assert generate(client).status_code == 201
    refreshed = client.post(f"{RC}:refresh", json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER))
    outcome = described(api_models.RefreshedReconciliations, refreshed.json())
    assert sorted(outcome["auto_certified"]) == ["payables", "reserve", "suspense"]
    assert (outcome["refreshed"], outcome["outcomes"]["auto_certified"], outcome["outcomes"]["read"]) == (5, 3, 2)
    suspense = detail(client, "suspense")
    assert (suspense["status"], suspense["supporting_minor"], suspense["prepared_by"]) == ("certified", 0, None)
    assert suspense["auto_evidence"]["rule"] == "zero_balance"
    assert suspense["auto_evidence"]["supporting_from"] == "rule"
    assert history(client, "suspense")[-1] == ("auto_certify", "system:auto-certification")
    reserve = detail(client, "reserve")  # moved by 50.00, within 100.00 of June's certified balance
    assert (reserve["auto_evidence"]["previous_period"], reserve["auto_evidence"]["supporting_from"]) == (
        "2026-06",
        "previous",
    )
    assert reserve["supporting_minor"] == -1_000_000
    payables = detail(client, "payables")  # no lines in September, at August's certified balance
    assert (payables["auto_evidence"]["lines"], payables["auto_evidence"]["previous_period"]) == (0, "2026-08")
    cash = detail(client, "cash")
    assert (cash["status"], cash["auto_rule"]) == ("open", None)  # high risk: never automatic, even at zero
    # A person who reopens one turns its rule off, so a person certifies it.
    done(client, "suspense", "reopen", CONTROLLER, reason="check the suspense postings")
    assert detail(client, "suspense")["auto_rule"] is None
    assert done(client, "suspense", "refresh", PREPARER)["status"] == "open"
    assert audited(engine, "close.reconciliation.auto_certify") == 3


def test_a_rule_that_doesnt_hold_leaves_the_reconciliation_open_with_its_reason(
    client: TestClient, engine: Engine, lake: ReferenceBackend, ready: None
) -> None:
    gl(lake, rollup("2026-08", "2010", "CR", 70_000), rollup(PERIOD, "2010", "DR", 10),
       rollup(PERIOD, "2010", "CR", 10), rollup(PERIOD, "9999", "DR", 5), rollup(PERIOD, "1110", "CR", 5))  # fmt: skip
    assert generate(client, "2026-08").status_code == 201
    certify(client, "payables", "2026-08")
    assert generate(client).status_code == 201
    payables = done(client, "payables", "refresh", PREPARER)  # offsetting lines are activity
    suspense = done(client, "suspense", "refresh", PREPARER)
    assert (payables["status"], suspense["status"]) == ("open", "open")
    reasons = {
        p: next(e["detail"]["auto_certification"] for e in detail(client, p)["history"] if e["action"] == "refresh")
        for p in ("payables", "suspense")
    }
    assert (reasons["payables"]["reason"], reasons["payables"]["lines"]) == ("the account moved in the period", 2)
    assert (reasons["suspense"]["reason"], reasons["suspense"]["unexplained_minor"]) == (
        "the difference isn't explained",
        5,
    )


# ---------------------------------------------------------------------------------------------- the close


def test_the_close_waits_for_every_reconciliation_certified_and_current(
    client: TestClient, engine: Engine, lake: ReferenceBackend, ready: None
) -> None:
    gl(lake, rollup(PERIOD, "1110", "DR", 900), rollup(PERIOD, "4010", "CR", 900))
    for earlier in ("2026-06", "2026-08"):  # without reconciliations, they close as before (and in order)
        assert close_period(client, earlier).status_code == 200
    assert generate(client).status_code == 201
    with engine.connect() as conn:
        passed, evidence = reconciliations.check(conn, "US01", PERIOD)
    assert (passed, evidence["due"], evidence["certified"]) == (False, 5, 0)
    etag = client.get(f"/api/v1/periods/US01/{PERIOD}", headers=h(CONTROLLER)).json()["etag"]
    blocked = client.post(f"/api/v1/periods/US01/{PERIOD}:close", headers=h(CONTROLLER, etag))
    assert (blocked.status_code, blocked.json()["title"]) == (409, "The period's reconciliations aren't certified")
    assert "reconciliation cash is open" in blocked.json()["detail"]
    client.post(f"{RC}:refresh", json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER))
    for profile_id in ("cash", "clearing", "reserve", "payables"):  # suspense was certified by its rule
        certify(client, profile_id)
    with engine.connect() as conn:
        assert reconciliations.check(conn, "US01", PERIOD)[0]
    ledger_changes(engine)
    with engine.connect() as conn:
        passed, evidence = reconciliations.check(conn, "US01", PERIOD)
    assert not passed
    assert evidence["reasons"][0].endswith("read its GL balance before the ledger last changed: refresh it")
    stale = client.post(f"/api/v1/periods/US01/{PERIOD}:close", headers=h(CONTROLLER, etag))
    assert stale.status_code == 409
    gl(lake, rollup(PERIOD, "1110", "DR", 950), rollup(PERIOD, "4010", "CR", 950))  # clearing moved
    again = client.post(f"{RC}:refresh", json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER)).json()
    assert (again["reset"], again["outcomes"]["read"]) == (["clearing"], 4)  # the others keep their certification
    assert detail(client, "clearing")["status"] == "open"
    certify(client, "clearing")
    closed = client.post(f"/api/v1/periods/US01/{PERIOD}:close", headers=h(CONTROLLER, etag))
    assert closed.status_code == 200, closed.text
    assert act(client, "cash", "reopen", CONTROLLER, reason="late").json()["title"] == "The period is closed"
    summary = client.get(f"{RC}/summary?entity_id=US01&period={PERIOD}", headers=h(AUDITOR)).json()
    assert (summary["by_status"]["certified"], summary["not_current"]) == (5, 0)


def test_the_close_task_checks_every_due_reconciliation_is_generated_and_certified(
    client: TestClient, engine: Engine, ready: None
) -> None:
    with engine.connect() as conn:
        passed, evidence = reconciliations.check(conn, "US01", "2026-10")
    assert (passed, evidence["not_generated"]) == (False, ["cash", "clearing", "payables", "suspense"])
    only = ReconProfiles(profiles_id="only_suspense", name="Suspense only", profiles=(PROFILES.profiles[2],))
    with engine.begin() as tx:
        tx.execute(text("UPDATE config_versions SET status = 'retired' WHERE kind = 'reconciliation_profiles'"))
    with engine.connect() as conn:
        passed, evidence = reconciliations.check(conn, "US01", "2026-10")
    assert (passed, evidence["reason"]) == (False, "no reconciliation profiles are active")
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, only.profiles_id, only)
    checklist = CloseChecklist(
        checklist_id="recs_only",
        name="Reconciliations",
        tasks=(CloseTask(task_id="recs", name="Reconciliations", due_day=3, check="reconciliations_certified"),),
        reminders=TaskReminders(escalate_after_days=2),
    )
    activate(engine, ConfigKind.CLOSE_CHECKLIST, checklist.checklist_id, checklist)
    made = client.post("/api/v1/close/checklists", json={"entity_id": "US01", "period": "2026-10"},
                       headers=h(CONTROLLER))  # fmt: skip
    assert made.status_code == 201, made.text
    task = "/api/v1/close/tasks/US01/2026-10/recs:check"
    early = described(api_models.CheckedTask, client.post(task, headers=h(CONTROLLER)).json())
    assert (early["passed"], early["evidence"]["not_generated"]) == (False, ["suspense"])
    assert generate(client, "2026-10").status_code == 201
    client.post(f"{RC}:refresh", json={"entity_id": "US01", "period": "2026-10"}, headers=h(CONTROLLER))
    checked = described(api_models.CheckedTask, client.post(task, headers=h(CONTROLLER)).json())
    assert (checked["passed"], checked["status"], checked["evidence"]["certified"]) == (True, "done", 1)
    ledger_changes(engine)  # the task's check, like the reconciliation, is out of date once the ledger changes
    with engine.connect() as conn:
        assert gate.blockers(conn, "US01", "2026-10") == [
            "recs was checked before the ledger last changed: check it again",
            "reconciliation suspense read its GL balance before the ledger last changed: refresh it",
        ]


def test_the_downgrade_refuses_while_a_reconciliation_exists(
    client: TestClient, admin_engine: Engine, ready: None
) -> None:
    """0010 has no reconciliations, so 0011's downgrade won't run while one exists."""
    assert generate(client).status_code == 201
    try:
        refused = _alembic("downgrade", "0010")
        assert refused.returncode != 0
        assert "reconciliations exist: the downgrade would lose them" in refused.stderr
    finally:
        _alembic("upgrade", "head")
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT version_num FROM close.alembic_version")).scalar_one() == SCHEMA_HEAD
