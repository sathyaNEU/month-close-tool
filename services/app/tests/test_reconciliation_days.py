"""Daily reconciliations (Stage 17d-3, ADR-0047).

- **Days from the calendar:** a daily profile's reconciliation is generated with a day for each business day of the
  entity's calendar in the period (September 2026 on US_FED: 21, Labor Day out). Generating refuses without a calendar
  for the entity, or one that doesn't cover the period.
- **A day's GL balance** is the period's closing balance less what the ledger's detail (subledger and posted journal
  lines) dates after it; a prior-period adjustment counts from the first day. A read whose detail doesn't tie to the
  GL's activity isn't recorded on the days, and the refresh says why.
- **A bank day** is explained by its preparer with the statement's balance, once its balances were read after it
  ended. **A match set's day** is certified by the matched rule (its run settled after the day, no difference, no
  stale item), or explained.
- **The month waits for its days:** it isn't prepared, and its rule doesn't certify it, while a day is open. A done
  day whose balances move is open again, and in the evidence pack each day is a row.
"""

from __future__ import annotations

import io
import uuid
import zipfile
from datetime import date
from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import CONTROLLER, PERIOD, PREPARER, activate, h, open_period, set_up
from sqlalchemy import Engine, text
from test_evidence_pack import download
from test_evidence_pack import rows as pack_rows
from test_ledger import rollup
from test_matching_results import readable
from test_reconciliations import PEOPLE, RC, act, detail, done, generate
from test_reconciliations_matching import MS, item, matching_run

from close_app import api_models
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.reconciliation import MatchingSupport, ReconProfile, ReconProfiles
from close_contracts.queryable import MATCH_ITEMS
from close_platform.query.calendars import ReferenceCalendars
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
PROFILES = ReconProfiles(
    profiles_id="daily_reconciliations",
    name="Daily reconciliations",
    profiles=(
        ReconProfile(profile_id="bank", name="Operating cash, day by day", account="1010", template="bank",
                     frequency="daily", tolerance_minor={"USD": 100}, **PEOPLE),
        ReconProfile(profile_id="clearing", name="PSP clearing, day by day", account="1110", frequency="daily",
                     supporting="match_set", matching=MatchingSupport(match_set_id=MS, side="a"),
                     auto_certify="matched", stale_after_days=40, **PEOPLE),
        ReconProfile(profile_id="payables", name="Seller payables", account="2010", **PEOPLE),
    ),
)  # fmt: skip
SEPTEMBER = [date(2026, 9, d) for d in (1, 2, 3, 4, 8, 9, 10, 11, 14, 15, 16, 17, 18, 21, 22, 23, 24, 25, 28, 29, 30)]


def line(account: str, side: str, amount: int, on: str, period: str = PERIOD) -> dict[str, Any]:
    """A subledger line as the read path reads it."""
    return {
        "line_id": uuid.uuid4().hex,
        "entity_id": "US01",
        "period": period,
        "account": account,
        "accounting_date": on,
        "side": side,
        "functional_amount_minor": amount,
    }


def journal(account: str, side: str, amount: int, on: str, line_no: int) -> dict[str, Any]:
    """A posted journal's line as the read path reads it."""
    return {
        "journal_id": "j-" + on, "number": 1, "line_no": line_no, "period": PERIOD, "account": account, "side": side,
        "amount_minor": amount, "currency": "USD", "debit_minor": amount if side == "DR" else 0,
        "credit_minor": amount if side == "CR" else 0, "line_description": "", "journal_description": "",
        "source": "manual", "entity_id": "US01", "run_id": "p" * 32, "functional_amount_minor": amount,
        "functional_currency": "USD", "line_kind": "entry", "accounting_date": on,
    }  # fmt: skip


def ledger(lake: ReferenceBackend, *, journals: tuple[dict[str, Any], ...] = (), drop: str | None = None) -> None:
    """Operating cash (1010): 50,000 before September; in it 4,000 in and 1,000 out on the 3rd, 6,000 in on the 15th,
    a prior-period adjustment of 500 dated in August, and the journals given. PSP clearing (1110): 1,000 before
    September; a 2,000 payout on the 10th, in the bank on the 14th. ``drop`` leaves the subledger line of that day out
    of the detail, as a half-written journaling run would."""
    lake.load(
        "ledger.gl_rollup_lines",
        [
            rollup("2026-08", "1010", "DR", 50_000),
            rollup(PERIOD, "1010", "DR", 4_000 + 6_000 + 500),
            rollup(PERIOD, "1010", "CR", 1_000),
            rollup("2026-08", "1110", "DR", 1_000),
            rollup(PERIOD, "1110", "DR", 2_000),
            rollup(PERIOD, "1110", "CR", 2_000),
        ],
    )
    lines = [
        line("1010", "DR", 4_000, "2026-09-03"),
        line("1010", "CR", 1_000, "2026-09-03"),
        line("1010", "DR", 6_000, "2026-09-15"),
        line("1010", "DR", 500, "2026-08-20"),  # a late August event, booked in September
        line("1110", "DR", 2_000, "2026-09-10"),
        line("1110", "CR", 2_000, "2026-09-14"),
        line("1010", "DR", 999, "2026-08-31", period="2026-08"),  # another period's: not September's
    ]
    lake.load("ledger.subledger_lines", [ln for ln in lines if ln["accounting_date"] != drop])
    lake.load("ledger.journal_lines", list(journals))


ITEMS = [
    item("o1", "open", "2026-08-25", 1_000),  # open since August
    item("p1", "matched", "2026-09-10", 2_000, cleared_on="2026-09-14"),  # in the bank on the 14th
    item("p2", "open", "2026-09-22", 300),  # no GL line for it: the days from the 22nd differ
]


@pytest.fixture
def ready(engine: Engine, lake: ReferenceBackend) -> ReferenceBackend:
    set_up(engine)
    for period in ("2026-08", PERIOD):
        open_period(engine, period=period)
    activate(engine, ConfigKind.RECONCILIATION_PROFILES, PROFILES.profiles_id, PROFILES)
    ledger(lake)
    lake.load(MATCH_ITEMS.key, readable(MATCH_ITEMS, ITEMS))
    return lake


def generated(client: TestClient) -> list[str]:
    r = generate(client)
    assert r.status_code == 201, r.text
    return sorted(r.json()["generated"])


def days_of(client: TestClient, profile_id: str) -> dict[str, dict[str, Any]]:
    return {d["day"]: d for d in detail(client, profile_id)["days"]}


def explain(client: TestClient, profile_id: str, day: str, **body: Any) -> Any:
    return client.post(f"{RC}/US01/{PERIOD}/{profile_id}/days/{day}:explain", json=body, headers=h(PREPARER))


def test_a_daily_reconciliation_has_a_day_for_each_business_day(client: TestClient, ready: ReferenceBackend) -> None:
    assert generated(client) == ["bank", "clearing", "payables"]
    found = described(api_models.ReconciliationDetail, detail(client, "bank"))
    assert (found["frequency"], found["calendar_code"], found["calendar_version"]) == ("daily", "US_FED", 1)
    assert [d["day"] for d in found["days"]] == [d.isoformat() for d in SEPTEMBER]  # Labor Day isn't one
    assert {d["status"] for d in found["days"]} == {"open"}
    assert (found["days_total"], found["days_open"]) == (21, 21)
    payables = detail(client, "payables")
    assert (payables["days"], payables["days_total"], payables["calendar_code"]) == ([], 0, None)
    listed = client.get(f"{RC}?entity_id=US01&period={PERIOD}", headers=h(PREPARER)).json()["items"]
    assert {r["profile_id"]: (r["days_total"], r["days_open"]) for r in listed} == {
        "bank": (21, 21), "clearing": (21, 21), "payables": (0, 0),
    }  # fmt: skip
    made = next(e for e in found["history"] if e["action"] == "generate")["detail"]
    assert (made["calendar"], made["days"]) == ("US_FED", 21)


def test_generating_needs_the_entitys_calendar(
    client: TestClient, ready: ReferenceBackend, calendars: ReferenceCalendars
) -> None:
    us_fed = calendars.entities.pop("US01")
    r = client.post(
        RC,
        json={"entity_id": "US01", "period": PERIOD},
        headers=h(CONTROLLER) | {"Idempotency-Key": f"k-{uuid.uuid4()}"},
    )
    assert (r.status_code, r.json()["title"]) == (422, "The entity has no business calendar")
    calendars.entities["US01"] = us_fed
    september = calendars.days["US_FED"]
    calendars.days["US_FED"] = {d: b for d, b in september.items() if d != date(2026, 9, 30)}
    r = client.post(
        RC,
        json={"entity_id": "US01", "period": PERIOD},
        headers=h(CONTROLLER) | {"Idempotency-Key": f"k-{uuid.uuid4()}"},
    )
    assert (r.status_code, r.json()["title"]) == (422, "The calendar doesn't cover the period")
    assert "2026-09-30" in r.json()["detail"]
    calendars.days["US_FED"] = september
    assert generated(client) == ["bank", "clearing", "payables"]


def test_a_days_gl_balance_is_the_closing_less_what_is_dated_after_it(
    client: TestClient, ready: ReferenceBackend
) -> None:
    generated(client)
    month = done(client, "bank", "refresh", PREPARER)
    assert month["gl_minor"] == 50_000 + 4_000 - 1_000 + 6_000 + 500
    days = days_of(client, "bank")
    expected = {"2026-09-01": 50_500, "2026-09-02": 50_500, "2026-09-03": 53_500, "2026-09-14": 53_500,
                "2026-09-15": 59_500, "2026-09-30": 59_500}  # fmt: skip
    assert {d: days[d]["gl_minor"] for d in expected} == expected
    assert all(d["reached"] and d["supporting_minor"] is None for d in days.values())  # a bank day's is entered
    refreshed = next(e for e in detail(client, "bank")["history"] if e["action"] == "refresh")["detail"]["days"]
    assert (refreshed["days"], refreshed["gl"], refreshed["open"]) == (21, "read", 21)

    # A journal dated the 21st moves the days from it on.
    ledger(
        ready, journals=(journal("1010", "CR", 2_000, "2026-09-21", 1), journal("9999", "DR", 2_000, "2026-09-21", 2))
    )
    done(client, "bank", "refresh", PREPARER)
    days = days_of(client, "bank")
    assert (days["2026-09-18"]["gl_minor"], days["2026-09-21"]["gl_minor"]) == (59_500, 57_500)

    # A half-written journaling run: the detail lacks the 15th's line, so the days keep their last read.
    ledger(
        ready,
        journals=(journal("1010", "CR", 2_000, "2026-09-21", 1), journal("9999", "DR", 2_000, "2026-09-21", 2)),
        drop="2026-09-15",
    )
    done(client, "bank", "refresh", PREPARER)
    assert days_of(client, "bank")["2026-09-15"]["gl_minor"] == 59_500
    why = [e for e in detail(client, "bank")["history"] if e["action"] == "refresh"][-1]["detail"]["days"]["gl"]
    assert "a journaling run may be writing" in why


def test_a_bank_day_is_explained_with_the_statements_balance_and_the_month_waits_for_its_days(
    client: TestClient, engine: Engine, ready: ReferenceBackend
) -> None:
    generated(client)
    done(client, "bank", "refresh", PREPARER)
    assert explain(client, "bank", "2026-09-03", explanation="agrees").status_code == 422  # no statement balance
    assert explain(client, "bank", "2026-09-07", explanation="x", supporting_minor=1).status_code == 404  # a holiday
    r = explain(client, "bank", "2026-09-03", explanation="Agrees with the statement.", supporting_minor=53_450)
    assert r.status_code == 200, r.text
    assert described(api_models.Reconciliation, r.json())["days_open"] == 20
    day = days_of(client, "bank")["2026-09-03"]
    assert (day["status"], day["supporting_minor"], day["difference_minor"]) == ("explained", 53_450, 50)
    assert (day["explained_by"], day["explanation"]) == (PREPARER, "Agrees with the statement.")
    history = detail(client, "bank")["history"]
    assert [e["detail"]["day"] for e in history if e["action"] == "explain_day"] == ["2026-09-03"]

    # A day read before it ended can't be explained on that read.
    with engine.begin() as tx:
        tx.execute(
            text(
                "UPDATE reconciliation_days SET gl_read_at = '2026-09-04T12:00:00Z' WHERE profile_id = 'bank' "
                "AND day = '2026-09-04'"
            )
        )
    r = explain(client, "bank", "2026-09-04", explanation="x", supporting_minor=53_500)
    assert (r.status_code, r.json()["title"]) == (409, "The day's balances weren't read after it ended")

    # The month waits for its days.
    done(client, "bank", "support", PREPARER, supporting_minor=59_500, note="September's statement")
    r = act(client, "bank", "prepare", PREPARER)
    assert (r.status_code, r.json()["title"]) == (409, "The reconciliation's days aren't done")
    assert "prepare" not in detail(client, "bank")["allowed_actions"]
    done(client, "bank", "refresh", PREPARER)  # every day read after it ended again
    for d in SEPTEMBER:
        if d.isoformat() != "2026-09-03":
            gl = days_of(client, "bank")[d.isoformat()]["gl_minor"]
            assert explain(client, "bank", d.isoformat(), explanation="Agrees.", supporting_minor=gl).status_code == 200
    assert detail(client, "bank")["days_open"] == 0
    assert done(client, "bank", "prepare", PREPARER)["status"] == "prepared"
    r = explain(client, "bank", "2026-09-03", explanation="again", supporting_minor=1)
    assert r.status_code == 409  # the month is prepared: send it back to change its days


def test_a_match_sets_days_are_certified_by_the_matched_rule(
    client: TestClient, engine: Engine, ready: ReferenceBackend
) -> None:
    generated(client)
    done(client, "clearing", "refresh", PREPARER)
    assert {d["supporting_minor"] for d in days_of(client, "clearing").values()} == {None}  # no run yet
    matching_run(engine)
    month = done(client, "clearing", "refresh", PREPARER)
    days = days_of(client, "clearing")
    gl = {d: days[d]["gl_minor"] for d in ("2026-09-09", "2026-09-10", "2026-09-14", "2026-09-22")}
    assert gl == {"2026-09-09": 1_000, "2026-09-10": 3_000, "2026-09-14": 1_000, "2026-09-22": 1_000}
    supporting = {d: days[d]["supporting_minor"] for d in gl}
    assert supporting == {"2026-09-09": 1_000, "2026-09-10": 3_000, "2026-09-14": 1_000, "2026-09-22": 1_300}
    certified = sorted(d for d, x in days.items() if x["status"] == "certified")
    assert certified == [d.isoformat() for d in SEPTEMBER if d < date(2026, 9, 22)]  # 14 days
    open_day = days["2026-09-22"]
    assert (open_day["status"], open_day["evidence"]["reason"]) == ("open", "the difference isn't explained")
    assert days["2026-09-10"]["matching_read"]["open_items"] == 2
    assert (month["status"], month["days_open"]) == ("open", 7)  # the month waits: its days aren't done
    auto = [e for e in detail(client, "clearing")["history"] if e["action"] == "refresh"][-1]["detail"]
    assert auto["auto_certification"]["reason"] == "7 of its 21 days are open"

    # A certified day needs no explanation; a match set's day takes no supporting balance; an open one is explained.
    assert explain(client, "clearing", "2026-09-10", explanation="x").status_code == 409
    assert explain(client, "clearing", "2026-09-22", explanation="x", supporting_minor=1).status_code == 422
    r = explain(client, "clearing", "2026-09-22", explanation="A payout the GL hasn't booked yet: journal 7 books it.")
    assert r.status_code == 200, r.text
    assert days_of(client, "clearing")["2026-09-22"]["status"] == "explained"

    # The GL books the payout on the 22nd: the explained day moved, so it is open again, and the rule certifies it.
    ledger(ready, journals=(journal("1110", "DR", 300, "2026-09-22", 1), journal("9999", "CR", 300, "2026-09-22", 2)))
    month = done(client, "clearing", "refresh", PREPARER)
    days = days_of(client, "clearing")
    assert (days["2026-09-22"]["status"], days["2026-09-22"]["difference_minor"]) == ("certified", 0)
    assert {d["status"] for d in days.values()} == {"certified"}
    refreshed = [e for e in detail(client, "clearing")["history"] if e["action"] == "refresh"][-1]["detail"]["days"]
    assert (refreshed["moved"], refreshed["certified"], refreshed["open"]) == (1, 7, 0)
    assert (month["status"], month["days_open"]) == ("certified", 0)  # its days done, the month's rule certifies it


def test_the_rule_leaves_a_day_after_the_latest_run_or_with_a_stale_item_open(
    client: TestClient, engine: Engine, ready: ReferenceBackend
) -> None:
    generated(client)
    matching_run(engine)
    with engine.begin() as tx:  # the latest run settled on the 15th
        tx.execute(text("UPDATE matching_runs SET settled_at = '2026-09-15T08:00:00Z'"))
        tx.execute(text("UPDATE reconciliations SET stale_after_days = 10 WHERE profile_id = 'clearing'"))
    done(client, "clearing", "refresh", PREPARER)
    days = days_of(client, "clearing")
    assert [d for d, x in days.items() if x["status"] == "certified"] == [
        "2026-09-01",
        "2026-09-02",
        "2026-09-03",
        "2026-09-04",
    ]
    assert days["2026-09-08"]["evidence"]["reason"] == "an item still open was 14 days old when the day ended"
    assert days["2026-09-15"]["evidence"]["reason"] == "the match set's latest run settled before the day ended"


def test_the_evidence_pack_holds_each_day(client: TestClient, ready: ReferenceBackend) -> None:
    generated(client)
    done(client, "bank", "refresh", PREPARER)
    explain(client, "bank", "2026-09-03", explanation="Agrees with the statement.", supporting_minor=53_500)
    r = download(client, CONTROLLER)
    assert r.status_code == 200, r.text
    days = pack_rows(r.content, "reconciliation_days.csv")
    assert len(days) == 42  # bank's and clearing's
    explained = next(d for d in days if d["profile_id"] == "bank" and d["day"] == "2026-09-03")
    assert (explained["status"], explained["supporting_minor"], explained["explained_by"]) == (
        "explained", "53500", PREPARER,
    )  # fmt: skip
    assert zipfile.ZipFile(io.BytesIO(r.content)).getinfo("reconciliation_days.csv").file_size > 0
