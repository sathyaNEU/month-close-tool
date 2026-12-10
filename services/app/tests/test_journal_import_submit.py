"""Imports that submit (Gate 16c-3): an import may submit every journal it creates, each routed as if it were
submitted by hand, in the same transaction. Still all or nothing: one journal that can't be submitted refuses the
import, which creates nothing and is recorded with why, at the row the journal starts on."""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import PREPARER, get, h, open_period, set_up
from sqlalchemy import Engine, text

from close_app.api_models import JournalImport, JournalImportRecord

pytestmark = pytest.mark.pg

HEADER = "journal_key,template_id,accounting_date,description,account,side,amount,currency\n"
GOOD = HEADER + (
    "J1,sample_standard_journal,2026-09-10,Carrier accrual true-up,5020,DR,1234.50,\n"
    "J1,,,,2410,CR,1234.50,\n"
    "E1,sample_fx_journal,2026-09-15,Euro carrier invoice accrued,5020,DR,100.00,EUR\n"
    "E1,,,,2410,CR,100.00,\n"
)
# 60,000.00 on the standard template needs an attachment to be submitted, which an import can't give it
TOO_BIG = GOOD + (
    "BIG,sample_standard_journal,2026-09-12,A large carrier settlement,5020,DR,60000.00,\nBIG,,,,2410,CR,60000.00,\n"
)
NO_RATE = HEADER + (  # November has no published rate yet
    "N1,sample_fx_journal,2026-11-02,Euro invoice for November,5020,DR,10.00,EUR\nN1,,,,2410,CR,10.00,\n"
)


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)
    open_period(engine)
    open_period(engine, period="2026-11")


def upload(client: TestClient, content: str, *, submit: bool) -> Any:
    headers = h(PREPARER) | {"Content-Type": "text/csv"}
    url = "/api/v1/journal-imports?entity_id=US01" + ("&submit=true" if submit else "")
    return client.post(url, content=content.encode(), headers=headers)


def journal_count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM journals")).scalar_one())


def record(client: TestClient, import_id: str) -> dict[str, Any]:
    r = client.get(f"/api/v1/journal-imports/{import_id}", headers=h(PREPARER))
    assert r.status_code == 200, r.text
    return described(JournalImportRecord, r.json())


def test_an_import_that_submits_routes_each_journal_as_if_submitted_by_hand(
    client: TestClient, engine: Engine, ready: None
) -> None:
    r = upload(client, GOOD, submit=True)
    assert r.status_code == 201, r.text
    out = described(JournalImport, r.json())
    assert [j["status"] for j in out["journals"]] == ["pending_approval", "pending_approval"]
    usd, eur = (get(client, j) for j in out["journals"])
    assert (usd["status"], usd["current_level"], usd["submitted_by"]) == ("pending_approval", 1, PREPARER)
    assert usd["required_levels"] >= 1
    assert eur["conversion"] is not None  # its rate looked up before the transaction, and frozen at submit
    assert eur["conversion"]["rate"]["rate"].startswith("1.084213")
    assert eur["functional_debit_minor"] == eur["functional_credit_minor"]
    assert (record(client, out["import_id"])["status"], record(client, out["import_id"])["journal_count"]) == (
        "created",
        2,
    )
    with engine.connect() as conn:
        actions = conn.execute(
            text("SELECT action, payload FROM audit_events WHERE actor = :u ORDER BY seq"), {"u": PREPARER}
        ).all()
    assert [a for a, _ in actions].count("journal.submit") == 2
    assert next(p for a, p in actions if a == "journal.import")["submit"] is True

    plain = upload(client, GOOD, submit=False)  # without it, the same file makes drafts, as before
    assert [j["status"] for j in plain.json()["journals"]] == ["draft", "draft"]


def test_one_journal_that_cant_be_submitted_refuses_the_whole_import_with_why(
    client: TestClient, engine: Engine, ready: None
) -> None:
    before = journal_count(engine)
    r = upload(client, TOO_BIG, submit=True)
    assert r.status_code == 422, r.text
    problem = r.json()
    assert (problem["status"], problem["title"], problem["journals"]) == (422, "The file was not imported", [])
    (issue,) = problem["issues"]
    assert (issue["code"], issue["path"]) == ("not_submitted", "/rows/6")
    assert issue["message"].startswith("journal BIG can't be submitted: An attachment is required")
    assert journal_count(engine) == before  # the two journals that could be submitted were taken back too
    rejected = record(client, problem["import_id"])
    assert (rejected["status"], rejected["journal_count"], rejected["issues"]) == ("rejected", 0, [issue])

    drafts = upload(client, TOO_BIG, submit=False)  # as drafts, an attachment can still be added before submitting
    assert (drafts.status_code, len(drafts.json()["journals"])) == (201, 3)


def test_a_journal_whose_rate_isnt_published_refuses_an_import_that_submits(
    client: TestClient, engine: Engine, ready: None
) -> None:
    before = journal_count(engine)
    r = upload(client, NO_RATE, submit=True)
    assert r.status_code == 422, r.text
    (issue,) = r.json()["issues"]
    assert (issue["code"], issue["path"]) == ("not_submitted", "/rows/2")
    assert "journal N1 can't be submitted: No exchange rate" in issue["message"]
    assert "EUR" in issue["message"]
    assert journal_count(engine) == before
