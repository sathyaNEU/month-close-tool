"""Action plans on required adjustments (Stage 17c-1, ADR-0046).

- **Set:** the reconciliation's preparer sets a plan on an adjustment it lists and hasn't linked to its journal: an
  owner with ``close.prepare`` in the entity, a due date, what will be done. The owner is notified; another plan on
  the same item withdraws the open one.
- **Done:** by its owner or the reconciliation's preparer, with a note, even once the reconciliation is certified.
- **Carried:** an open plan goes with its adjustment to the next period's reconciliation.
- **Listed:** an entity's plans by due date (open, overdue, done, all; the caller's own), paged; the period's list
  counts each reconciliation's open and overdue plans.
- **Refusals,** and **the record:** the history, the audit trail and the evidence pack.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import (
    APPROVER_1,
    AUDITOR,
    CONTROLLER,
    OUTSIDER,
    PERIOD,
    PREPARER,
    PREPARER_2,
    activate,
    create,
    h,
    open_period,
    set_up,
)
from sqlalchemy import Engine, text
from test_evidence_pack import download, rows
from test_ledger import rollup
from test_reconciliations import PEOPLE, RC, add_item, audited, detail, done, generate, gl

from close_app import api_models
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import ReconProfile, ReconProfiles
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
OCTOBER = "2026-10"
PROFILES = ReconProfiles(
    profiles_id="plan_reconciliations",
    name="Action plans",
    profiles=(
        ReconProfile(profile_id="clearing", name="PSP clearing", account="1110", **PEOPLE),
        ReconProfile(profile_id="payables", name="Seller payables", account="2010", **PEOPLE),
    ),
)
FEE = {"kind": "adjustment", "description": "A provider fee not yet booked", "amount_minor": 500,
       "arose_on": "2026-09-01"}  # fmt: skip
LATER = "2099-12-31"  # never overdue


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> None:
    set_up(engine)
    for period in (PERIOD, OCTOBER):
        open_period(engine, period=period)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(lake, rollup(PERIOD, "1110", "DR", 10_500), rollup(PERIOD, "2010", "CR", 4_000))


def _today(engine: Engine) -> date:
    with engine.connect() as conn:
        found: date = conn.execute(text("SELECT current_date")).scalar_one()
    return found


def _adjustment(client: TestClient, profile_id: str = "clearing", **fields: Any) -> str:
    r = add_item(client, profile_id, **FEE | fields)
    assert r.status_code == 201, r.text
    return str(r.json()["item_id"])


def _plan(client: TestClient, item_id: str, profile_id: str = "clearing", user: str = PREPARER, **body: Any) -> Any:
    plan = {"owner": PREPARER_2, "due_on": LATER, "action": "Book the fee from the provider's statement"} | body
    return client.post(f"{RC}/US01/{PERIOD}/{profile_id}/items/{item_id}/plan", json=plan, headers=h(user))


def _set(client: TestClient, item_id: str, profile_id: str = "clearing", **body: Any) -> str:
    r = _plan(client, item_id, profile_id, **body)
    assert r.status_code == 201, r.text
    return str(described(api_models.PlanSet, r.json())["plan_id"])


def _done(client: TestClient, plan_id: str, user: str, period: str = PERIOD, note: str = "Booked") -> Any:
    url = f"{RC}/US01/{period}/clearing/plans/{plan_id}:done"
    return client.post(url, json={"note": note}, headers=h(user))


def _plans(client: TestClient, profile_id: str = "clearing", period: str = PERIOD) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = detail(client, profile_id, period)["plans"]
    return found


def _refused(r: Any, status: int, title: str) -> None:
    assert (r.status_code, r.json()["title"]) == (status, title), r.text


def _listed(client: TestClient, user: str = AUDITOR, **query: Any) -> dict[str, Any]:
    params = "&".join(f"{k}={v}" for k, v in ({"entity_id": "US01"} | query).items())
    r = client.get(f"{RC}/action-plans?{params}", headers=h(user))
    assert r.status_code == 200, r.text
    out: dict[str, Any] = described(api_models.ReconActionPlanPage, r.json())
    return out


def test_a_required_adjustment_gets_a_plan_and_its_owner_hears(client: TestClient, engine: Engine, ready: None) -> None:
    generate(client)
    item = _adjustment(client)
    first = _set(client, item, due_on="2026-09-02", action="Book the fee")
    (plan,) = _plans(client)
    shown = (plan["plan_id"], plan["owner"], plan["status"], plan["action"])
    assert shown == (first, PREPARER_2, "open", "Book the fee")
    assert plan["overdue"] == (date(2026, 9, 2) < _today(engine))
    with engine.connect() as conn:
        told = conn.execute(
            text("SELECT message, task_ref FROM notifications WHERE user_id = :u AND kind = 'action_plan'"),
            {"u": PREPARER_2},
        ).all()
        outbox = conn.execute(
            text("SELECT count(*) FROM outbox WHERE topic = 'notification.email' AND aggregate_id = :a"),
            {"a": f"person:{PREPARER_2}"},
        ).scalar_one()
    assert len(told) == 1
    assert "1110 PSP clearing" in told[0].message
    assert told[0].task_ref == f"US01/{PERIOD}/clearing"
    assert outbox == 1
    second = _set(client, item, owner=PREPARER, due_on=LATER, action="Ask the provider for a credit note")
    by_id = {p["plan_id"]: p for p in _plans(client)}
    assert (by_id[first]["status"], by_id[first]["closed_note"]) == ("withdrawn", "replaced by a new plan")
    assert (by_id[second]["status"], by_id[second]["overdue"]) == ("open", False)
    assert [e["action"] for e in detail(client, "clearing")["history"]].count("set_plan") == 2
    assert audited(engine, "close.reconciliation.set_plan") == 2


def test_a_plan_is_done_by_its_owner_or_the_preparer_even_once_certified(client: TestClient, ready: None) -> None:
    generate(client)
    plan = _set(client, _adjustment(client))
    gl_minor = done(client, "clearing", "refresh", PREPARER)["gl_minor"]
    done(client, "clearing", "support", PREPARER, supporting_minor=gl_minor - 500, note="the provider's statement")
    done(client, "clearing", "prepare", PREPARER)
    assert done(client, "clearing", "review", APPROVER_1)["status"] == "certified"
    nobodys = "Only the plan's owner or the reconciliation's preparer marks it done"
    _refused(_done(client, plan, CONTROLLER), 409, nobodys)
    finished = _done(client, plan, PREPARER_2, note="Booked in journal 2026-09-114")
    assert finished.status_code == 200, finished.text
    assert finished.json()["status"] == "certified"  # the reconciliation stays as it was
    (found,) = _plans(client)
    assert (found["status"], found["closed_by"], found["closed_note"]) == (
        "done",
        PREPARER_2,
        "Booked in journal 2026-09-114",
    )
    _refused(_done(client, plan, PREPARER), 409, "The plan is done")
    _refused(_done(client, "00000000-0000-0000-0000-000000000171", PREPARER), 404, "Not found")


def test_a_plan_must_fit_its_item_its_owner_and_its_reconciliation(client: TestClient, ready: None) -> None:
    generate(client)
    timing = add_item(client, "clearing", kind="timing", description="In transit", amount_minor=7,
                      arose_on="2026-09-29", expected_clear_on="2026-10-02")  # fmt: skip
    _refused(_plan(client, timing.json()["item_id"]), 409, "Only a required adjustment has an action plan")
    journal_id = create(client)["journal_id"]
    linked = _adjustment(client, journal_id=journal_id)
    _refused(_plan(client, linked), 409, "The adjustment is linked to its journal")
    item = _adjustment(client)
    _refused(_plan(client, item, due_on="2026-08-31"), 422, "A plan can't be due before its item arose")
    _refused(_plan(client, item, owner=AUDITOR), 422, "The owner can't take the plan")
    _refused(_plan(client, item, user=PREPARER_2), 409, "The reconciliation's preparer is someone else")
    other = _adjustment(client, "payables")
    _refused(_plan(client, other, "clearing"), 404, "Not found")  # the item is another reconciliation's
    gl_minor = done(client, "clearing", "refresh", PREPARER)["gl_minor"]
    done(client, "clearing", "support", PREPARER, supporting_minor=gl_minor - 1_000 - 7, note="the statement")
    done(client, "clearing", "prepare", PREPARER)
    _refused(_plan(client, item), 409, "Cannot change a prepared reconciliation")


def test_an_open_plan_carries_with_its_adjustment(client: TestClient, ready: None) -> None:
    generate(client)
    plan = _set(client, _adjustment(client))
    gl_minor = done(client, "clearing", "refresh", PREPARER)["gl_minor"]
    done(client, "clearing", "support", PREPARER, supporting_minor=gl_minor - 500, note="the statement")
    done(client, "clearing", "prepare", PREPARER)
    done(client, "clearing", "review", APPROVER_1)
    october = described(api_models.GeneratedReconciliations, generate(client, OCTOBER).json())
    assert october["carried_items"] == 1
    (carried,) = _plans(client, period=OCTOBER)
    assert (carried["status"], carried["carried_from"], carried["owner"]) == ("open", plan, PREPARER_2)
    (earlier,) = _plans(client)
    assert (earlier["status"], earlier["closed_note"]) == ("carried", f"carried to {OCTOBER}")
    events = detail(client, "clearing", OCTOBER)["history"]
    assert next(e for e in events if e["action"] == "generate")["detail"]["carried_plans"] == 1
    finished = _done(client, carried["plan_id"], PREPARER_2, period=OCTOBER)
    assert finished.status_code == 200, finished.text


def test_an_entitys_plans_are_listed_by_due_date(client: TestClient, engine: Engine, ready: None) -> None:
    generate(client)
    late = _set(client, _adjustment(client), due_on="2026-09-02")
    soon = _set(client, _adjustment(client, description="A refund fee"), owner=PREPARER, due_on="2099-01-01")
    last = _set(client, _adjustment(client, "payables", description="A payout fee"), "payables", due_on=LATER)
    assert [p["plan_id"] for p in _listed(client)["items"]] == [late, soon, last]
    if date(2026, 9, 2) < _today(engine):
        assert [p["plan_id"] for p in _listed(client, state="overdue")["items"]] == [late]
    assert [p["plan_id"] for p in _listed(client, user=PREPARER_2, mine="true")["items"]] == [late, last]
    first = _listed(client, limit=2)
    rest = _listed(client, limit=2, cursor=first["next_cursor"])
    assert [p["plan_id"] for p in first["items"] + rest["items"]] == [late, soon, last]
    assert rest["next_cursor"] is None
    row = first["items"][0]
    assert (row["name"], row["account"], row["item_description"], row["item_minor"]) == (
        "PSP clearing",
        "1110",
        "A provider fee not yet booked",
        500,
    )
    assert _done(client, soon, PREPARER).status_code == 200
    assert [p["plan_id"] for p in _listed(client, state="done")["items"]] == [soon]
    page = client.get(f"{RC}?entity_id=US01&period={PERIOD}", headers=h(AUDITOR)).json()["items"]
    counts = {r["profile_id"]: (r["open_plans"], r["overdue_plans"]) for r in page}
    overdue = int(date(2026, 9, 2) < _today(engine))
    assert counts == {"clearing": (1, overdue), "payables": (1, 0)}
    assert client.get(f"{RC}/action-plans?entity_id=US01", headers=h(OUTSIDER)).status_code == 404


def test_the_evidence_pack_holds_the_plans(client: TestClient, ready: None) -> None:
    generate(client)
    item = _adjustment(client)
    first = _set(client, item)
    second = _set(client, item, owner=PREPARER)
    r = download(client, CONTROLLER)
    assert r.status_code == 200, r.text
    plans = {x["plan_id"]: x for x in rows(r.content, "reconciliation_action_plans.csv")}
    assert set(plans) == {first, second}
    assert (plans[first]["status"], plans[second]["status"]) == ("withdrawn", "open")
    assert plans[second]["action"] == "Book the fee from the provider's statement"
