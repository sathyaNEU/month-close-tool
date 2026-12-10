"""Reconciliation templates and their schedules (Stage 17b, ADR-0045).

- **Prepaid.** A line amortizes straight-line from its first month over its term, the rounding in the last month; the
  supporting balance is the live lines' remainders at the period's end, computed again at each change, and the detail
  shows each line's remainder, the period's amortization and its last month.
- **Accrual.** A line is open from the month it was accrued until the month it settles, flagged once past the month it
  was expected to settle; the supporting balance is the open accruals negated, as the GL shows a liability.
- **Carried forward.** Generating the next period carries the previous certified reconciliation's live lines: prepaid
  lines not fully amortized, and accruals still open.
- **Refusals.** Only the preparer changes a schedule, while the reconciliation is open; the computed balance can't be
  typed in; a line must fit its template and the period; a prepaid line isn't settled; a bank reconciliation has no
  schedule, its supporting balance the statement's, entered.
- **The record.** Each move is in the reconciliation's history and the audit trail, and the evidence pack holds the
  schedule's lines, removed ones too.
"""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import APPROVER_1, CONTROLLER, PERIOD, PREPARER, PREPARER_2, activate, h, open_period, set_up
from sqlalchemy import Engine
from test_evidence_pack import download, rows
from test_ledger import rollup
from test_reconciliations import PEOPLE, RC, audited, detail, done, generate, gl

from close_app import api_models
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import ReconProfile, ReconProfiles
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
OCTOBER = "2026-10"
PROFILES = ReconProfiles(
    profiles_id="schedule_reconciliations",
    name="Templates with schedules",
    profiles=(  # 1130 stands in for a prepaid account: the sample chart has none
        ReconProfile(profile_id="prepaid", name="Prepaid services", account="1130", template="prepaid",
                     supporting="schedule", **PEOPLE),
        ReconProfile(profile_id="accrued", name="Carrier accrual", account="2410", template="accrual",
                     supporting="schedule", **PEOPLE),
        ReconProfile(profile_id="bank", name="Operating cash", account="1010", template="bank", **PEOPLE),
    ),
)  # fmt: skip
INSURANCE = {"description": "Insurance", "amount_minor": 1_200, "starts": "2026-07", "months": 12}
LICENCE = {"description": "Software licence", "amount_minor": 1_000, "starts": "2026-09", "months": 3}
RENT = {"description": "Rent paid ahead", "amount_minor": 600, "starts": "2026-10", "months": 6}
ENDING = {"description": "A quarter's support", "amount_minor": 300, "starts": "2026-07", "months": 3}
AUGUST = {"description": "August's labels", "amount_minor": 2_500, "starts": "2026-08", "expected_by": "2026-08"}
SEPTEMBER = {"description": "September's labels", "amount_minor": 1_000, "starts": "2026-09", "expected_by": "2026-10"}


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> None:
    set_up(engine)
    for period in (PERIOD, OCTOBER):
        open_period(engine, period=period)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    gl(
        lake,
        rollup(PERIOD, "1130", "DR", 900 + 667 + 600),  # the prepaid schedule's remainders at September's end
        rollup(PERIOD, "2410", "CR", 1_000),  # September's labels, still accrued
        rollup(PERIOD, "1010", "DR", 50_000),
    )


def _line(client: TestClient, profile_id: str, period: str = PERIOD, user: str = PREPARER, **body: Any) -> Any:
    return client.post(f"{RC}/US01/{period}/{profile_id}/schedule", json=body, headers=h(user))


def _added(client: TestClient, profile_id: str, period: str = PERIOD, **body: Any) -> dict[str, Any]:
    r = _line(client, profile_id, period, **body)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = described(api_models.LineAdded, r.json())
    return out


def _on(client: TestClient, profile_id: str, line_id: str, verb: str, user: str = PREPARER, **body: Any) -> Any:
    url = f"{RC}/US01/{PERIOD}/{profile_id}/schedule/{line_id}:{verb}"
    return client.post(url, json=body or None, headers=h(user))


def _refused(r: Any, status: int, title: str) -> None:
    assert (r.status_code, r.json()["title"]) == (status, title), r.text


def _certified(client: TestClient, profile_id: str) -> None:
    done(client, profile_id, "refresh", PREPARER)
    done(client, profile_id, "prepare", PREPARER)
    assert done(client, profile_id, "review", APPROVER_1)["status"] == "certified"


def test_a_prepaid_schedule_amortizes_straight_line_and_gives_the_supporting_balance(
    client: TestClient, engine: Engine, ready: None
) -> None:
    generate(client)
    empty = detail(client, "prepaid")
    assert (empty["template"], empty["supporting_source"], empty["supporting_minor"]) == ("prepaid", "schedule", 0)
    assert empty["schedule"]["lines"] == []
    for line in (INSURANCE, LICENCE, RENT, ENDING):
        _added(client, "prepaid", **line)
    found = detail(client, "prepaid")
    by = {x["description"]: x for x in found["schedule"]["lines"]}
    shown = {d: (x["unamortized_minor"], x["amortized_in_minor"], x["ends"]) for d, x in by.items()}
    assert shown == {
        "Insurance": (900, 100, "2027-06"),  # three of twelve months by September's end
        "Software licence": (667, 333, "2026-11"),  # 333 a month, the last month takes 334
        "Rent paid ahead": (600, 0, "2027-03"),  # paid in September for a service from October
        "A quarter's support": (0, 100, "2026-09"),  # its last month
    }
    assert found["supporting_minor"] == found["schedule"]["balance_minor"] == 900 + 667 + 600
    assert found["schedule"]["amortized_in_minor"] == 100 + 333 + 100
    assert found["supporting_note"] == "its prepaid schedule: 3 lines not fully amortized at 2026-09-30"
    gone = _added(client, "prepaid", description="Twice", amount_minor=50, starts="2026-09", months=2)
    assert gone["supporting_minor"] == 2_167 + 25  # half of it left at September's end
    removed = _on(client, "prepaid", gone["line_id"], "remove")
    assert (removed.status_code, removed.json()["supporting_minor"]) == (200, 2_167), removed.text
    assert next(x for x in detail(client, "prepaid")["schedule"]["lines"] if x["line_id"] == gone["line_id"])["removed"]
    _refused(_on(client, "prepaid", gone["line_id"], "remove"), 409, "The line was removed")
    _refused(_line(client, "prepaid", description="x", amount_minor=1, starts="2026-09"), 422,
             "A prepaid line needs its term in months")  # fmt: skip
    _refused(_line(client, "prepaid", **LICENCE, expected_by="2026-10"), 422,
             "Only an accrual has a month it is expected to settle")  # fmt: skip
    _refused(_line(client, "prepaid", description="x", amount_minor=1, starts="2026-01", months=6), 422,
             "The line is fully amortized before the period")  # fmt: skip
    insurance = next(x["line_id"] for x in found["schedule"]["lines"] if x["description"] == "Insurance")
    _refused(_on(client, "prepaid", insurance, "settle", settled_in=PERIOD), 409, "Only an accrual is settled")
    typed = client.post(f"{RC}/US01/{PERIOD}/prepaid:support", json={"supporting_minor": 1, "note": "x"},
                        headers=h(PREPARER))  # fmt: skip
    _refused(typed, 409, "The supporting balance is computed")  # the balance is the schedule's
    _certified(client, "prepaid")  # the GL holds the remainders: nothing is unexplained
    moves = [e["action"] for e in detail(client, "prepaid")["history"]]
    assert (moves.count("add_line"), moves.count("remove_line")) == (5, 1)
    assert audited(engine, "close.reconciliation.add_line") == 5


def test_an_accrual_is_open_until_it_settles_and_flagged_past_its_month(client: TestClient, ready: None) -> None:
    generate(client)
    august = _added(client, "accrued", **AUGUST)
    _added(client, "accrued", **SEPTEMBER)
    twice = _added(client, "accrued", **SEPTEMBER | {"description": "Entered twice"})
    assert twice["supporting_minor"] == -(2_500 + 1_000 + 1_000)  # a liability: a credit balance
    assert _on(client, "accrued", twice["line_id"], "remove").status_code == 200
    schedule = detail(client, "accrued")["schedule"]
    live = {x["description"]: (x["open"], x["overdue"]) for x in schedule["lines"] if not x["removed"]}
    assert live == {"August's labels": (True, True), "September's labels": (True, False)}
    assert (schedule["balance_minor"], schedule["open"], schedule["overdue"]) == (-3_500, 2, 1)
    settled = _on(client, "accrued", august["line_id"], "settle", settled_in=PERIOD, note="Carrier invoice 8812")
    assert (settled.status_code, settled.json()["supporting_minor"]) == (200, -1_000), settled.text
    _refused(_on(client, "accrued", august["line_id"], "settle", settled_in=PERIOD), 409, "The accrual is settled")
    september = next(x["line_id"] for x in schedule["lines"] if x["description"] == "September's labels")
    _refused(_on(client, "accrued", september, "settle", settled_in=OCTOBER), 422,
             "An accrual settles in a month up to the period")  # fmt: skip
    _refused(_on(client, "accrued", september, "settle", settled_in="2026-08"), 422,
             "An accrual can't settle before it is accrued")  # fmt: skip
    _refused(_line(client, "accrued", **SEPTEMBER | {"starts": OCTOBER, "expected_by": OCTOBER}), 422,
             "An accrual can't be accrued after the period")  # fmt: skip
    _refused(_line(client, "accrued", **SEPTEMBER | {"expected_by": "2026-08"}), 422,
             "An accrual can't settle before it is accrued")  # fmt: skip
    _refused(_line(client, "accrued", **SEPTEMBER | {"months": 3}), 422, "Only a prepaid line has a term")
    _refused(_line(client, "accrued", description="x", amount_minor=1, starts=PERIOD), 422,
             "An accrual needs the month it is expected to settle")  # fmt: skip
    found = detail(client, "accrued")
    by = {x["description"]: x for x in found["schedule"]["lines"]}
    assert (by["August's labels"]["open"], by["August's labels"]["overdue"]) == (False, False)  # settled
    assert (by["August's labels"]["settled_in"], by["August's labels"]["settled_by"]) == (PERIOD, PREPARER)
    settle = next(e for e in found["history"] if e["action"] == "settle_line")
    assert settle["note"] == "Carrier invoice 8812"
    _certified(client, "accrued")  # the GL's accrual equals what is open


def test_the_live_lines_carry_to_the_next_period(client: TestClient, ready: None) -> None:
    generate(client)
    for line in (INSURANCE, LICENCE, RENT, ENDING):
        _added(client, "prepaid", **line)
    august = _added(client, "accrued", **AUGUST)
    _added(client, "accrued", **SEPTEMBER)
    _on(client, "accrued", august["line_id"], "settle", settled_in=PERIOD)
    _certified(client, "prepaid")
    _certified(client, "accrued")
    made = described(api_models.GeneratedReconciliations, generate(client, OCTOBER).json())
    assert made["carried_lines"] == 3 + 1  # not the prepaid line fully amortized, nor the settled accrual
    prepaid = detail(client, "prepaid", OCTOBER)
    lines = prepaid["schedule"]["lines"]
    carried = {x["description"]: (x["unamortized_minor"], x["amortized_in_minor"]) for x in lines}
    assert carried == {"Insurance": (800, 100), "Software licence": (334, 333), "Rent paid ahead": (500, 100)}
    assert prepaid["supporting_minor"] == 800 + 334 + 500
    assert all(x["carried_from"] for x in lines)
    accrued = detail(client, "accrued", OCTOBER)
    assert [(x["description"], x["open"]) for x in accrued["schedule"]["lines"]] == [("September's labels", True)]
    assert accrued["supporting_minor"] == -1_000


def test_only_the_preparer_changes_an_open_schedule(client: TestClient, ready: None) -> None:
    generate(client)
    someone_else = "The reconciliation's preparer is someone else"
    _refused(_line(client, "accrued", user=PREPARER_2, **SEPTEMBER), 409, someone_else)
    line = _added(client, "accrued", **SEPTEMBER)
    _refused(_on(client, "accrued", line["line_id"], "remove", user=PREPARER_2), 409, someone_else)
    _refused(_on(client, "accrued", "00000000-0000-0000-0000-000000000017", "remove"), 404, "Not found")
    bank = detail(client, "bank")
    assert (bank["template"], bank["supporting_source"], bank["schedule"]) == ("bank", "entered", None)
    _refused(_line(client, "bank", **SEPTEMBER), 409, "The reconciliation has no schedule")
    done(client, "bank", "support", PREPARER, supporting_minor=50_000, note="September's statement, closing balance")
    done(client, "accrued", "refresh", PREPARER)
    done(client, "accrued", "prepare", PREPARER)
    _refused(_line(client, "accrued", **SEPTEMBER), 409, "Cannot change a prepared reconciliation")


def test_the_evidence_pack_holds_the_schedule(client: TestClient, ready: None) -> None:
    generate(client)
    kept = _added(client, "accrued", **SEPTEMBER)
    gone = _added(client, "accrued", **AUGUST)
    _on(client, "accrued", gone["line_id"], "remove")
    r = download(client, CONTROLLER)
    assert r.status_code == 200, r.text
    lines = {x["line_id"]: x for x in rows(r.content, "reconciliation_schedule_lines.csv")}
    assert set(lines) == {kept["line_id"], gone["line_id"]}
    assert (lines[gone["line_id"]]["removed_by"], lines[kept["line_id"]]["removed_by"]) == (PREPARER, "")
    assert lines[kept["line_id"]]["expected_by"] == "2026-10"
