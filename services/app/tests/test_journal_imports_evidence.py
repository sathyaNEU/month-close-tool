"""CSV import and the evidence for auditors (Gate 7a): an import is all or nothing with row-numbered issues, numbers
are gapless per entity, the population export ties to the journal table, and the exception report lists what
went wrong or skipped approval."""

from __future__ import annotations

import csv
import hashlib
import io

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import APPROVER_1, AUDITOR, CONTROLLER, PREPARER, body, create, h, moved, open_period, set_up
from sqlalchemy import Engine, text

from close_app.api_models import JournalImport, JournalImportRecord
from close_app.journals import imports

pytestmark = pytest.mark.pg

GOOD = "\n".join(
    (
        "journal_key,template_id,accounting_date,description,account,side,amount,line_description,"
        "header:reference,value:reason_code,dim:program",
        "J1,sample_standard_journal,2026-09-10,Carrier accrual true-up,5020,DR,1234.50,September labels,TRUEUP-9,,",
        "J1,,,,2410,CR,1234.50,,,,",
        "J2,sample_reclass,2026-09-11,Fees booked to the wrong line,6030,DR,10.00,,,misposting,",
        "J2,sample_reclass,2026-09-11,Fees booked to the wrong line,5030,CR,10.00,,,misposting,",
        "",
    )
)
BAD = """journal_key,template_id,accounting_date,description,account,side,amount
J1,sample_standard_journal,2026-09-10,Carrier accrual true-up,5020,DR,10.00
J1,,,,2410,CR,9.00
J2,sample_standard_journal,2026-09-10,Unknown account used here,0000,DR,5.00
J2,,,,2410,CR,5.00
J3,sample_standard_journal,2026-10-03,October isn't open yet,5020,DR,5.00
J3,,,,2410,CR,5.00
J4,sample_standard_journal,2026-09-10,Too many decimals here,5020,DR,5.001
"""


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)
    open_period(engine)


def upload(client: TestClient, content: str, user: str = PREPARER) -> object:
    headers = h(user) | {"Content-Type": "text/csv"}
    return client.post("/api/v1/journal-imports?entity_id=US01", content=content.encode(), headers=headers)


def test_a_valid_file_creates_every_journal(client: TestClient, ready: None) -> None:
    r = upload(client, GOOD)
    assert r.status_code == 201, r.text  # type: ignore[attr-defined]
    out = described(JournalImport, r.json())  # type: ignore[attr-defined]
    assert (out["status"], out["rows"], len(out["journals"])) == ("created", 4, 2)
    items = client.get("/api/v1/journals?entity_id=US01", headers=h(PREPARER)).json()["items"]
    by_number = {j["number"]: j for j in items}
    assert {j["source"] for j in items} == {"import"}
    first = client.get(f"/api/v1/journals/{by_number[1]['journal_id']}", headers=h(PREPARER)).json()
    assert (first["header"], [ln["amount_minor"] for ln in first["lines"]]) == (
        {"reference": "TRUEUP-9"},
        [123_450, 123_450],
    )
    second = client.get(f"/api/v1/journals/{by_number[2]['journal_id']}", headers=h(PREPARER)).json()
    assert [ln["values"] for ln in second["lines"]] == [{"reason_code": "misposting"}] * 2
    assert upload(client, GOOD).status_code == 201  # type: ignore[attr-defined]  # a new key imports again...
    record = described(
        JournalImportRecord, client.get(f"/api/v1/journal-imports/{out['import_id']}", headers=h(PREPARER)).json()
    )
    assert (record["status"], record["journal_count"]) == ("created", 2)


def test_the_list_finds_an_imports_journals(client: TestClient, ready: None) -> None:
    first = upload(client, GOOD).json()  # type: ignore[attr-defined]
    upload(client, GOOD)
    create(client)

    def numbers(query: str) -> list[int]:
        r = client.get(f"/api/v1/journals?entity_id=US01&{query}", headers=h(PREPARER))
        assert r.status_code == 200, r.text
        return sorted(j["number"] for j in r.json()["items"])

    assert numbers(f"import_id={first['import_id']}") == [1, 2]
    assert numbers("source=import") == [1, 2, 3, 4]
    assert numbers("source=manual") == [5]
    assert numbers(f"batch_id={first['import_id']}") == []  # no such batch
    assert client.get("/api/v1/journals?source=other", headers=h(PREPARER)).status_code == 422


def test_a_bad_file_creates_nothing_and_says_where(client: TestClient, engine: Engine, ready: None) -> None:
    r = upload(client, BAD)
    assert r.status_code == 422  # type: ignore[attr-defined]
    problem = r.json()  # type: ignore[attr-defined]
    assert (problem["status"], problem["journals"], problem["rows"]) == (422, [], 7)  # RFC 9457: the HTTP status
    issues = {(i["path"], i["code"]) for i in problem["issues"]}
    assert issues == {
        ("/rows/2/lines", "unbalanced"),  # a journal's own problem sits on its first row
        ("/rows/4/account", "unknown_account"),  # a line's problem on that line's row
        ("/rows/6/accounting_date", "period_not_open"),
        ("/rows/8/amount", "invalid_amount"),
        ("/rows/8/lines", "too_short"),  # its only line was refused, so the journal has none
    }
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM journals")).scalar_one() == 0
        assert conn.execute(text("SELECT status FROM journal_imports")).scalar_one() == "rejected"
    record = client.get(f"/api/v1/journal-imports/{problem['import_id']}", headers=h(PREPARER)).json()
    assert described(JournalImportRecord, record)["status"] == "rejected"
    assert {(i["path"], i["code"]) for i in record["issues"]} == issues
    headers_only = upload(client, "journal_key,account\n")
    assert headers_only.status_code == 422  # type: ignore[attr-defined]
    assert headers_only.json()["issues"][0]["code"] == "bad_columns"  # type: ignore[attr-defined]
    exceptions = client.get("/api/v1/journal-exceptions?entity_id=US01", headers=h(AUDITOR)).json()["items"]
    assert [e["kind"] for e in exceptions] == ["import_rejected", "import_rejected"]


def test_numbers_are_gapless_and_the_population_ties_out(client: TestClient, ready: None) -> None:
    first = create(client)
    bad = client.post("/api/v1/journals", json=body(("5020", "DR", 1), ("2410", "CR", 2)), headers=h(PREPARER))
    assert bad.status_code == 422  # a refused journal takes no number
    second = create(client)
    assert (first["number"], second["number"]) == (1, 2)
    moved(client, moved(client, second, "submit", PREPARER), "approve", APPROVER_1)
    moved(client, first, "cancel", PREPARER)  # a cancelled journal stays in the population
    third = create(client)
    assert third["number"] == 3
    summary = client.get("/api/v1/journal-population/summary?entity_id=US01", headers=h(AUDITOR)).json()["items"]
    assert summary == [
        {
            "entity_id": "US01",
            "journals": 3,
            "first_number": 1,
            "last_number": 3,
            "gapless": True,
            "counter_agrees": True,
            "by_status": {"cancelled": 1, "approved": 1, "draft": 1},
        }
    ]
    exported = client.get("/api/v1/journal-population?entity_id=US01", headers=h(CONTROLLER))
    assert exported.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(exported.text)))
    assert [(r["number"], r["status"]) for r in rows] == [("1", "cancelled"), ("2", "approved"), ("3", "draft")]
    assert rows[1]["approvals"] == f"1:{APPROVER_1}"
    assert rows[1]["risk_factors"] == "infrequent_preparer;seldom_used_account"
    assert client.get("/api/v1/journal-population?entity_id=US01", headers=h(PREPARER)).status_code == 403
    cancelled = client.get("/api/v1/journal-exceptions?entity_id=US01", headers=h(AUDITOR)).json()["items"]
    assert [(e["kind"], e["number"]) for e in cancelled] == [("cancel", 1)]


def test_the_export_neutralises_spreadsheet_formulas(client: TestClient, ready: None) -> None:
    create(client, description='=HYPERLINK("http://example.invalid","click")')
    exported = client.get("/api/v1/journal-population?entity_id=US01", headers=h(AUDITOR)).text
    [row] = list(csv.DictReader(io.StringIO(exported)))
    assert row["description"] == "'" + '=HYPERLINK("http://example.invalid","click")'


def test_an_export_of_the_population_is_audited_with_exactly_what_it_took(
    client: TestClient, engine: Engine, ready: None
) -> None:
    """Stage 11b: the population leaves the app as a file, so who took it, and its SHA-256, are in the audit chain."""
    create(client)
    exported = client.get("/api/v1/journal-population?entity_id=US01", headers=h(AUDITOR))
    assert exported.status_code == 200
    with engine.connect() as conn:
        exports = "SELECT actor, entity_ids, payload FROM audit_events WHERE action = 'journals.export'"
        event = conn.execute(text(exports + " ORDER BY seq DESC")).first()
    assert event is not None
    assert (event.actor, list(event.entity_ids)) == (AUDITOR, ["US01"])
    assert event.payload == {"sha256": hashlib.sha256(exported.content).hexdigest(), "rows": 1}


def test_a_file_over_its_limits_is_refused_whole_and_recorded(client: TestClient, engine: Engine, ready: None) -> None:
    """Stage 11b: the import's own limits, 50,000 rows and 5 MiB, refuse a file whole, before any journal is made."""
    header = "journal_key,template_id,accounting_date,description,account,side,amount\n"
    line = "J1,sample_standard_journal,2026-09-10,Carrier accrual true-up,5020,DR,10.00\n"
    rows = upload(client, header + line * (imports.MAX_ROWS + 1))
    assert rows.status_code == 422  # type: ignore[attr-defined]
    assert [i["code"] for i in rows.json()["issues"]] == ["too_many_rows"]  # type: ignore[attr-defined]
    padded = header + line.replace("Carrier accrual true-up", "x" * 1000) * (imports.MAX_BYTES // 1000 + 1)
    assert len(padded.encode()) > imports.MAX_BYTES
    large = upload(client, padded)
    assert large.status_code == 422  # type: ignore[attr-defined]
    assert [i["code"] for i in large.json()["issues"]] == ["too_large"]  # type: ignore[attr-defined]
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM journals")).scalar_one() == 0
        statuses = conn.execute(text("SELECT status FROM journal_imports")).scalars().all()
    assert statuses == ["rejected", "rejected"]  # each refusal recorded, with its file's SHA-256


def test_an_issue_names_the_files_own_row_and_column() -> None:
    group = imports._Group(2, {}, {}, rows=[2, 3])
    assert [
        imports._row_path(group, path)
        for path in (
            "/lines/1/amount_minor",
            "/lines/0/description",
            "/lines/1/dimensions/program",
            "/lines/0/values/reason_code",
            "/lines/1/account",
            "/header/reference",
            "/lines",
            "/accounting_date",
        )
    ] == [
        (3, "amount"),
        (2, "line_description"),
        (3, "dim:program"),
        (2, "value:reason_code"),
        (3, "account"),
        (2, "header:reference"),
        (2, "lines"),  # the journal's lines as a whole: unbalanced, too few
        (2, "accounting_date"),
    ]


def test_import_amounts_are_exact_ascii_and_never_crash() -> None:
    minor = imports._minor
    assert [minor(v, 2) for v in ("12.5", "12.50", "12.500", "+5", "1E+3", "0.01")] == [1250, 1250, 1250, 500, 10**5, 1]
    assert minor("100", 0) == 100
    for value in (
        "sNaN",  # was InvalidOperation: a 500, and the import never recorded
        "1e999999",  # was Overflow
        "100.0000000000000000000000000001",  # was rounded to 100.00 (ADR-0017: refused, not rounded)
        "0.001",
        "1e18",  # 10^20 minor units: past the platform's range
        "NaN",
        "Infinity",
        "-5",
        "0",
        "0.00",
        "1_000",
        "\u0661\u0662\u0663",
        "1,000",
        "",
    ):
        assert minor(value, 2) is None, value
