"""Files uploaded to data sources in the control plane (Gate 15e-1).

- **A file is checked against its data source's layout** before anything is kept: the header names the columns (case
  and spaces aside), a required one missing refuses the file, and each row is checked by type. A row with a required
  value empty, a value of the wrong type, or its identity key on an earlier line is rejected, with why; a file with no
  row accepted is refused. A workbook's first sheet reads as CSV does. Uploading needs ``matching.upload``.
- **What is kept:** the upload, its accepted rows in canonical text and its rejects, which download as CSV; audited.
- **Its ingest:** the upload_ref job lands the rows, one upload of a source and entity at a time (another waits).
  When the job reports every row written the upload is ingested, and each active match set reading the source in the
  entity runs; a refusal or a short count is recorded as such. Each outcome is audited.
"""

from __future__ import annotations

import io
from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import AUDITOR, OUTSIDER, activate, h, set_up
from openpyxl import Workbook
from sqlalchemy import Engine, text
from test_matching import _active, submitted
from test_matching_commands import MATCHER, REVIEWER, SOURCES
from test_matching_review import _events

from close_app.context import AppContext
from close_app.journals.xlsx import CONTENT_TYPE as XLSX
from close_app.matching import uploads
from close_contracts.config.data_source import DataSource
from close_contracts.config.envelope import ConfigKind
from close_contracts.enums import JobStatus
from close_contracts.templates import BY_ID
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay

pytestmark = [pytest.mark.pg, pytest.mark.usefixtures("loaded")]
UPLOADS = "/api/v1/matching/uploads"
SOURCE = DataSource.model_validate(
    {
        "source_id": "card_settlements",
        "kind": "upload",
        "landing_table": "landing.matching_uploads",
        "file_columns": [
            {"name": "settlement_id", "header": "Settlement ID", "type": "text", "required": True},
            {"name": "settled_on", "header": "Settled on", "type": "date", "required": True},
            {"name": "amount", "header": "Amount", "type": "amount", "required": True},
            {"name": "currency", "header": "Currency", "type": "text", "required": True},
            {"name": "memo", "header": "Memo", "type": "text"},
        ],
        "identity_key": ["settlement_id"],
        "mapping": {
            "entity_id": {"col": "entity_id"},
            "currency": {"col": "currency"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
            "transaction_date": {"col": "settled_on"},
            "reference": {"col": "settlement_id"},
            "description": {"col": "memo"},
        },
    }
)
READER = "t3_card_settlements"  # a match set whose side b is the upload source
FEED = "erp-feed"  # an integration client that sends files
FILE = (
    "Settlement ID, settled ON ,Amount,Currency,Memo,Ignored\n"  # a header's case and spaces don't matter
    'S-1,2026-11-02,"1,250.00",USD,first,x\n'  # line 2: accepted
    "S-2,2026-11-03,abc,USD,a bad amount,x\n"  # 3
    "S-3,,10.00,USD,no date,x\n"  # 4
    "S-1,2026-11-04,5.00,USD,the same key again,x\n"  # 5
    ",,,,,\n"  # 6: blank
    "S-4,2026-11-05,(12.00),USD,parentheses,x\n"  # 7
    "S-5,2026-02-30,1.00,USD,no such day,x\n"  # 8
    "S-6,2026-11-06,-7.5,USD,,x\n"  # 9: accepted, the memo empty
)


@pytest.fixture
def loaded(engine: Engine) -> None:
    """The upload source and a match set reading it, active; and the people."""
    set_up(engine)
    activate(engine, ConfigKind.DATA_SOURCE, SOURCE.source_id, SOURCE)
    if "stripe_payouts" not in _active(engine):
        activate(engine, ConfigKind.DATA_SOURCE, "stripe_payouts", SOURCES["stripe_payouts"])
    template = BY_ID["t3_stripe_bank_bai2_us01"]
    sources = tuple(b.model_copy(update={"source_id": SOURCE.source_id, "scope": None}) if b.role.value == "b" else b
                    for b in template.sources)  # fmt: skip
    activate(engine, ConfigKind.MATCH_SET, READER, template.model_copy(update={"match_set_id": READER,
                                                                                "sources": sources}))  # fmt: skip
    assign(engine, MATCHER, "match_preparer", "US01")
    assign(engine, REVIEWER, "match_approver", "US01")


def upload(client: TestClient, body: bytes | str, *, user: str = MATCHER, source: str = SOURCE.source_id,
           entity: str = "US01", content_type: str = "text/csv", name: str = "settlements.csv") -> Any:  # fmt: skip
    data = body.encode() if isinstance(body, str) else body
    url = f"{UPLOADS}?data_source_id={source}&entity_id={entity}&file_name={name}"
    return client.post(url, content=data, headers=h(user) | {"Content-Type": content_type})


def _rows(engine: Engine, upload_id: str) -> dict[int, dict[str, Any]]:
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT row_number, row_values FROM matching_upload_rows WHERE upload_id = :id"), {"id": upload_id}
        ).all()
    return {int(n): dict(v) for n, v in found}


def test_a_file_is_checked_against_its_layout_and_its_rejects_kept(client: TestClient, engine: Engine) -> None:
    made = upload(client, FILE)
    assert made.status_code == 201, made.text
    up = made.json()
    assert (up["rows_accepted"], up["rows_rejected"], up["status"]) == (2, 5, "ingesting")
    assert (up["file_name"], up["source_version"], up["uploaded_by"]) == ("settlements.csv", 1, MATCHER)
    assert _rows(engine, up["upload_id"]) == {
        2: {"settlement_id": "S-1", "settled_on": "2026-11-02", "amount": "1250.00", "currency": "USD",
            "memo": "first"},
        9: {"settlement_id": "S-6", "settled_on": "2026-11-06", "amount": "-7.5", "currency": "USD", "memo": None},
    }  # fmt: skip
    rejects = client.get(f"{UPLOADS}/{up['upload_id']}/rejects.csv", headers=h(AUDITOR))
    assert rejects.status_code == 200, rejects.text
    lines = rejects.text.splitlines()
    assert lines[0] == "line,reason"
    assert [line.split(",", 1)[0] for line in lines[1:]] == ["3", "4", "5", "7", "8"]
    assert "Amount isn't an amount: 'abc'" in lines[1]
    assert "Settled on is empty" in lines[2]
    assert "the identity key is on line 2 too" in lines[3]
    assert "isn't a date as YYYY-MM-DD" in lines[5]
    with engine.begin() as tx:  # a reason quotes the file, so it can start like a formula: a spreadsheet won't run it
        tx.execute(
            text("INSERT INTO matching_upload_rejects (upload_id, row_number, reason) VALUES (:id, 10, '=1+2')"),
            {"id": up["upload_id"]},
        )
    guarded = client.get(f"{UPLOADS}/{up['upload_id']}/rejects.csv", headers=h(AUDITOR)).text.splitlines()
    assert guarded[-1] == "10,'=1+2"
    assert _events(engine, f"matching_upload:{up['upload_id']}") == [(MATCHER, "matching.upload")]

    missing = upload(client, "Settlement ID,Amount\nS-9,1.00\n")
    assert (missing.status_code, missing.json()["issues"][0]["code"]) == (422, "missing_column")
    none = upload(client, "Settlement ID,Settled on,Amount,Currency\nS-9,nope,1.00,USD\n")
    assert none.status_code == 422, none.text
    assert none.json()["issues"][0] == {"code": "rejected", "path": "/line/2",
                                         "message": "Settled on isn't a date as YYYY-MM-DD: 'nope'"}  # fmt: skip
    assert upload(client, b"\xff\xfe not utf-8").status_code == 422

    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["Settlement ID", "Settled on", "Amount", "Currency"])
    sheet.append(["X-1", "2026-11-07", "3.25", "EUR"])
    buffer = io.BytesIO()
    book.save(buffer)
    workbook = upload(client, buffer.getvalue(), content_type=XLSX, name="settlements.xlsx")
    assert workbook.status_code == 201, workbook.text
    assert workbook.json()["status"] == "received"  # the first upload of the source and entity is ingesting
    [row] = _rows(engine, workbook.json()["upload_id"]).values()
    assert (row["settlement_id"], row["amount"], row["currency"]) == ("X-1", "3.25", "EUR")


def _report(relay: Relay, ctx: AppContext, fake: FakeComputeBackend, up: dict[str, Any], result: dict[str, Any] | None,
            status: JobStatus = JobStatus.SUCCEEDED) -> None:  # fmt: skip
    ext, params = submitted(relay, fake, up["run_id"])
    assert params["upload_id"] == up["upload_id"]
    fake.advance(ext, status, result=result)
    assert ctx.coordinator.poll() == 1
    assert uploads.reconcile(ctx.engine, ctx.coordinator) == 1


def _matching_runs(engine: Engine) -> list[tuple[str, str]]:
    with engine.connect() as conn:
        found = conn.execute(text("SELECT match_set_id, requested_by FROM matching_runs ORDER BY requested_at")).all()
    return [(str(a), str(b)) for a, b in found]


def test_an_ingest_lands_the_rows_and_the_match_sets_reading_them_run(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, relay: Relay
) -> None:
    first = upload(client, FILE).json()
    second = upload(client, FILE.replace("S-6", "S-7")).json()  # waits for the first
    assert (first["status"], second["status"], second["run_id"]) == ("ingesting", "received", None)

    result = {"job": "upload_ref", "fenced": False, "upload_id": first["upload_id"], "rows": 2}
    _report(relay, ctx, fake, first, result)
    landed = client.get(f"{UPLOADS}/{first['upload_id']}", headers=h(MATCHER)).json()
    assert (landed["status"], landed["reason"]) == ("ingested", None)
    assert _matching_runs(engine) == [(READER, "system:matching")]  # the match set reading the source runs
    assert _events(engine, f"matching_upload:{first['upload_id']}") == [
        (MATCHER, "matching.upload"),
        ("system:matching", "matching.upload.ingested"),
    ]
    following = client.get(f"{UPLOADS}/{second['upload_id']}", headers=h(MATCHER)).json()
    assert following["status"] == "ingesting"  # the waiting upload started once the first landed

    short = {"job": "upload_ref", "fenced": False, "upload_id": second["upload_id"], "rows": 1}
    _report(relay, ctx, fake, following, short)
    failed = client.get(f"{UPLOADS}/{second['upload_id']}", headers=h(MATCHER)).json()
    assert (failed["status"], failed["reason"]) == ("failed", "the job wrote 1 rows of the 2 accepted")

    third = upload(client, FILE.replace("S-6", "S-8")).json()
    refusal = {"job": "upload_ref", "fenced": False, "upload_id": third["upload_id"], "refused": "no rows visible"}
    _report(relay, ctx, fake, third, refusal)
    refused = client.get(f"{UPLOADS}/{third['upload_id']}", headers=h(MATCHER)).json()
    assert (refused["status"], refused["reason"]) == ("refused", "no rows visible")
    listed = client.get(f"{UPLOADS}?entity_id=US01&data_source_id={SOURCE.source_id}", headers=h(AUDITOR)).json()
    assert [u["upload_id"] for u in listed["items"]] == [third["upload_id"], second["upload_id"], first["upload_id"]]


def test_who_may_upload_and_read_uploads(client: TestClient, engine: Engine) -> None:
    assert upload(client, FILE, user=REVIEWER).status_code == 403  # an approver of matching uploads nothing
    assert upload(client, FILE, user=AUDITOR).status_code == 403
    assert upload(client, FILE, user=OUTSIDER).status_code in {403, 404}
    assert upload(client, FILE, source="stripe_payouts").status_code == 409  # a source that reads a table
    assert upload(client, FILE, source="no_such_source").status_code == 404
    up = upload(client, FILE).json()
    assert client.get(f"{UPLOADS}/{up['upload_id']}", headers=h(AUDITOR)).status_code == 200
    assert client.get(f"{UPLOADS}/{up['upload_id']}", headers=h(OUTSIDER)).status_code in {403, 404}
    assert client.get(f"{UPLOADS}?entity_id=EU01", headers=h(MATCHER)).status_code in {403, 404}
    assign(engine, FEED, "integration_client", "US01")  # a feed: it uploads, and reads only what it uploaded
    sent = upload(client, FILE, user=FEED).json()
    assert client.get(f"{UPLOADS}/{sent['upload_id']}", headers=h(FEED)).json()["rows_rejected"] == 5
    assert client.get(f"{UPLOADS}/{sent['upload_id']}/rejects.csv", headers=h(FEED)).status_code == 200
    assert client.get(f"{UPLOADS}/{up['upload_id']}", headers=h(FEED)).status_code == 403  # another's upload
    assert client.get(f"{UPLOADS}?entity_id=US01", headers=h(FEED)).status_code == 403  # no matching.read
