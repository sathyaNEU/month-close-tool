"""Journal file extracts (Gate 16c-2): the posted journals an ERP without a connector takes as files.

- **What an extract takes:** the period's posted journals the ERP hasn't answered for, that it would take, and that no
  extract holds, in number order and up to its limits; the next extract takes the rest, and none left is a 409.
- **Its files and manifest agree:** journals and ledger lines as CSV and as JSON lines (a foreign-currency journal's
  functional amounts and FX rounding line as the GL took them), each file's rows, bytes and SHA-256 in the manifest;
  text that starts like a formula is guarded in the CSV and exact in the JSON lines.
- **Made again on download:** the same bytes every time and in any session time zone; a journal or a record that
  changed refuses the download.
- **Once to the ERP:** an entity whose journals go through the ERP's connector has no extracts, and the connector
  never sends a journal an extract holds.
- **Kept:** listed newest first a page at a time, each with the journals it holds, audited, and in the period's
  evidence pack.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from journalkit import AUDITOR, CONTROLLER, PREPARER, approved, create, get, h
from sqlalchemy import Engine, text
from test_erp import FakeErp
from test_evidence_pack import download as evidence_pack
from test_evidence_pack import rows as pack_rows
from test_journal_fx import euro
from test_journal_posting import ERP, play_job, ready, relay, start_run

from close_app.context import AppContext
from close_app.erp import flow as erp_flow
from close_app.journals import extracts
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
__all__ = ["ready", "relay"]  # the posting tests' fixtures, used here by name
XT = "/api/v1/journal-extracts"
FILES = {"manifest.json", "journals.csv", "journal_lines.csv", "journals.jsonl"}


@pytest.fixture
def post(
    client: TestClient, engine: Engine, ctx: AppContext, fake: FakeComputeBackend, lake: ReferenceBackend, relay: Relay
) -> Any:
    """Approve journals and post them in one run, its job played."""

    def posting(*journals: dict[str, Any]) -> None:
        for journal in journals:
            approved(client, journal)
        run = start_run(client)
        assert run.status_code == 202, run.text
        play_job(engine, relay, ctx, fake, lake, run.json()["run_id"])
        assert {get(client, j)["status"] for j in journals} == {"posted"}

    return posting


def make(client: TestClient, period: str = "2026-09", user: str = CONTROLLER) -> Any:
    return client.post(XT, json={"entity_id": "US01", "period": period}, headers=h(user))


def made(client: TestClient, period: str = "2026-09") -> dict[str, Any]:
    r = make(client, period)
    assert r.status_code == 201, r.text
    out: dict[str, Any] = r.json()
    return out


def download(client: TestClient, extract: dict[str, Any], user: str = AUDITOR) -> Any:
    return client.get(f"{XT}/{extract['extract_id']}/download", headers=h(user))


def unzip(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def table(body: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(body.decode("utf-8"))))


def numbers(client: TestClient, extract: dict[str, Any]) -> list[int]:
    one = client.get(f"{XT}/{extract['extract_id']}", headers=h(AUDITOR))
    assert one.status_code == 200, one.text
    return [j["number"] for j in one.json()["journals"]]


def waiting(client: TestClient, period: str = "2026-09") -> dict[str, Any]:
    r = client.get(f"{XT}/waiting?entity_id=US01&period={period}", headers=h(AUDITOR))
    assert r.status_code == 200, r.text
    out: dict[str, Any] = r.json()
    return out


def test_an_extract_holds_the_periods_posted_journals_and_its_files_agree_with_its_manifest(
    client: TestClient, engine: Engine, post: Any, ready: None
) -> None:
    usd = create(client, description="=SUM(A1) carrier reclass")  # text that starts like a formula
    eur = euro(client)  # converts with a cent of rounding: one more ledger line
    post(usd, eur)
    usd, eur = get(client, usd), get(client, eur)
    assert waiting(client) == {"entity_id": "US01", "period": "2026-09", "journals": 2, "lines": 6, "connector": False}
    assert usd["extract_id"] is None

    x = made(client)
    assert get(client, usd)["extract_id"] == get(client, eur)["extract_id"] == x["extract_id"]  # each says so
    assert (x["entity_id"], x["period"], x["layout_version"], x["journal_count"], x["line_count"]) == (
        "US01", "2026-09", 1, 2, 6,
    )  # fmt: skip
    assert x["totals"] == {
        "USD": {"journals": 1, "debit_minor": 12_345, "credit_minor": 12_345},
        "EUR": {"journals": 1, "debit_minor": 2_002, "credit_minor": 2_002},
    }
    functional = 12_345 + eur["functional_debit_minor"]
    assert x["functional_totals"] == {"USD": {"journals": 2, "debit_minor": functional, "credit_minor": functional}}
    assert waiting(client)["journals"] == 0

    got = download(client, x)
    assert got.status_code == 200, got.text
    assert got.headers["content-type"] == "application/zip"
    assert got.headers["x-content-sha256"] == hashlib.sha256(got.content).hexdigest()
    assert f"journal-extract-US01-2026-09-{x['extract_id'][:8]}.zip" in got.headers["content-disposition"]
    files = unzip(got.content)
    assert set(files) == FILES
    assert hashlib.sha256(files["manifest.json"]).hexdigest() == x["manifest_sha256"]
    manifest = json.loads(files["manifest.json"])
    assert manifest["files"] == x["files"]
    assert (manifest["extract_id"], manifest["made_by"], manifest["journal_count"]) == (x["extract_id"], CONTROLLER, 2)
    for name, file in manifest["files"].items():
        assert (hashlib.sha256(files[name]).hexdigest(), len(files[name])) == (file["sha256"], file["bytes"])

    journals, lines = table(files["journals.csv"]), table(files["journal_lines.csv"])
    assert [int(j["number"]) for j in journals] == [usd["number"], eur["number"]]
    assert journals[0]["description"] == "'=SUM(A1) carrier reclass"  # a spreadsheet won't run it
    assert (journals[0]["revision"], journals[0]["content_hash"]) == (str(usd["revision"]), usd["content_hash"])
    assert journals[0]["posted_at"].endswith("+00:00")
    assert [(ln["number"], ln["line_no"], ln["line_kind"]) for ln in lines] == [
        (str(usd["number"]), "1", "entry"), (str(usd["number"]), "2", "entry"),
        (str(eur["number"]), "1", "entry"), (str(eur["number"]), "2", "entry"), (str(eur["number"]), "3", "entry"),
        (str(eur["number"]), "4", "fx_rounding"),
    ]  # fmt: skip
    assert len(lines) == manifest["files"]["journal_lines.csv"]["rows"] == x["line_count"]

    as_json = [json.loads(line) for line in files["journals.jsonl"].decode("utf-8").splitlines()]
    assert as_json[0]["description"] == "=SUM(A1) carrier reclass"  # exactly as typed
    assert (as_json[0]["fx"], as_json[1]["fx"]["rate"][:8]) == (None, "1.084213")
    euro_lines = as_json[1]["lines"]
    assert [ln["line_kind"] for ln in euro_lines] == ["entry", "entry", "entry", "fx_rounding"]
    for side, total in (("DR", "functional_debit_minor"), ("CR", "functional_credit_minor")):
        assert sum(ln["functional_amount_minor"] for ln in euro_lines if ln["side"] == side) == as_json[1][total]

    again = download(client, x, CONTROLLER)
    assert again.content == got.content  # made again, the same bytes
    with engine.connect() as conn:
        actions = conn.execute(
            text("SELECT action FROM audit_events WHERE target = :t ORDER BY seq"),
            {"t": f"journal_extract:{x['extract_id']}"},
        ).scalars()
        assert list(actions) == ["journal.extract", "journal.extract_download", "journal.extract_download"]


def test_each_journal_goes_into_one_extract_and_the_next_takes_the_rest(
    client: TestClient, post: Any, ready: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second, third = (create(client) for _ in range(3))
    post(first, second, third)
    assert waiting(client)["journals"] == 3

    monkeypatch.setattr(extracts, "MAX_JOURNALS", 2)
    one = made(client)
    assert numbers(client, one) == [first["number"], second["number"]]
    assert waiting(client) == {"entity_id": "US01", "period": "2026-09", "journals": 1, "lines": 2, "connector": False}
    two = made(client)
    assert numbers(client, two) == [third["number"]]

    nothing = make(client)
    assert (nothing.status_code, nothing.json()["title"]) == (409, "Nothing to extract")

    fourth, fifth = create(client), create(client)
    post(fourth, fifth)
    monkeypatch.setattr(extracts, "MAX_LINES", 3)  # two lines each: the second would go over
    assert numbers(client, made(client)) == [fourth["number"]]
    assert numbers(client, made(client)) == [fifth["number"]]

    elsewhere = make(client, period="2027-05")
    assert (elsewhere.status_code, elsewhere.json()["title"]) == (404, "No such period")


def test_what_the_erp_answered_for_or_never_takes_is_left_out(
    client: TestClient, engine: Engine, post: Any, ready: None
) -> None:
    confirmed, rejected, skipped, waits = (create(client) for _ in range(4))
    post(confirmed, rejected, skipped, waits)
    entries = [
        {"journal_id": confirmed["journal_id"], "document_id": "ERP-1"},
        {"journal_id": rejected["journal_id"], "status": "rejected", "message": "the period is closed in the ERP"},
    ]
    r = client.post("/api/v1/posting/status", json={"entries": entries}, headers=h(ERP))
    assert r.status_code == 200, r.text
    with engine.begin() as tx:  # as the reversal of a rejected journal is: the ERP never took the original
        tx.execute(text("UPDATE journals SET erp_skip = true WHERE journal_id = :id"), {"id": skipped["journal_id"]})
    assert numbers(client, made(client)) == [waits["number"]]


def test_an_extract_that_no_longer_matches_its_record_refuses_its_download(
    client: TestClient, engine: Engine, admin_engine: Engine, post: Any, ready: None
) -> None:
    journal = create(client)
    post(journal)
    x = made(client)
    assert download(client, x).status_code == 200

    def refused(why: str) -> None:
        r = download(client, x)
        assert (r.status_code, r.json()["title"]) == (409, "The extract can't be made again as it was"), r.text
        assert why in r.json()["detail"]

    change = "UPDATE journals SET description = :d WHERE journal_id = :id"
    with engine.begin() as tx:  # a posted journal's text changed under it
        tx.execute(text(change), {"d": "changed", "id": journal["journal_id"]})
    refused("journals.csv isn't the file it was made as")
    with engine.begin() as tx:
        tx.execute(text(change), {"d": journal["description"], "id": journal["journal_id"]})
    assert download(client, x).status_code == 200

    with admin_engine.begin() as tx:  # only the database's owner can change the record: the app can't
        tx.execute(
            text("UPDATE journal_extract_journals SET content_hash = repeat('0', 64) WHERE extract_id = :x"),
            {"x": x["extract_id"]},
        )
    refused(f"journal {journal['journal_id']} isn't the one it holds")
    with admin_engine.begin() as tx:
        tx.execute(
            text("UPDATE journal_extracts SET manifest = jsonb_set(manifest, '{journal_count}', '5') "
                 "WHERE extract_id = :x"),
            {"x": x["extract_id"]},
        )  # fmt: skip
    refused("its manifest isn't the one it was made with")


def test_an_entity_whose_journals_go_through_the_connector_has_no_extracts_and_it_never_sends_an_extracted_one(
    client: TestClient, ctx: AppContext, post: Any, ready: None
) -> None:
    extracted, later = create(client), create(client)
    post(extracted)
    made(client)  # while US01 has no connector
    post(later)
    erp = FakeErp()
    ctx.erp = erp  # every entity's journals now go through it
    refused = make(client)
    assert (refused.status_code, refused.json()["title"]) == (
        409,
        "This entity's journals go to the ERP through its connector",
    )
    assert waiting(client)["connector"] is True
    assert erp_flow.send_posted(erp, ctx.engine, frozenset()) == 1  # the later one; never the extracted one
    assert erp.calls == [("post", (later["journal_id"],))]
    assert (get(client, extracted)["status"], get(client, later)["status"]) == ("posted", "erp_confirmed")


def test_the_files_are_made_the_same_in_any_session_time_zone(
    client: TestClient, engine: Engine, post: Any, ready: None
) -> None:
    post(create(client), euro(client))
    x = made(client)
    for zone in ("Pacific/Auckland", "America/Los_Angeles"):
        with engine.begin() as conn:
            conn.execute(text(f"SET LOCAL TIME ZONE '{zone}'"))
            row = extracts.load(conn, UUID(x["extract_id"]))
            assert row is not None
            remade = extracts.remake(conn, row)  # refuses anything that differs from what it was made as
        assert remade.manifest["files"] == x["files"]


def test_extracts_are_listed_newest_first_with_the_journals_each_holds_and_in_the_evidence_pack(
    client: TestClient, post: Any, ready: None
) -> None:
    a = create(client)
    post(a)
    first = made(client)
    b = create(client)
    post(b)
    second = made(client)

    page = client.get(f"{XT}?entity_id=US01&limit=1", headers=h(AUDITOR)).json()
    assert [i["extract_id"] for i in page["items"]] == [second["extract_id"]]
    rest = client.get(f"{XT}?entity_id=US01&limit=1&cursor={page['next_cursor']}", headers=h(AUDITOR)).json()
    assert ([i["extract_id"] for i in rest["items"]], rest["next_cursor"]) == ([first["extract_id"]], None)
    assert client.get(f"{XT}?entity_id=US01&period=2026-10", headers=h(AUDITOR)).json()["items"] == []
    other = client.get(f"{XT}?entity_id=US01&limit=1&cursor={page['next_cursor']}", headers=h(CONTROLLER))
    assert other.status_code == 422  # a cursor is its caller's own

    one = client.get(f"{XT}/{first['extract_id']}", headers=h(AUDITOR)).json()
    held = get(client, a)
    assert one["journals"] == [
        {"journal_id": a["journal_id"], "number": a["number"], "revision": held["revision"],
         "content_hash": held["content_hash"]},
    ]  # fmt: skip
    assert {k: v for k, v in one.items() if k != "journals"} == first
    assert client.get(f"{XT}/{first['extract_id']}", headers=h(PREPARER)).status_code == 403  # journal.export

    pack = evidence_pack(client, AUDITOR)
    assert pack.status_code == 200, pack.text
    kept = pack_rows(pack.content, "journal_extracts.csv")
    assert [r["extract_id"] for r in kept] == [first["extract_id"], second["extract_id"]]
    assert [r["journal_id"] for r in pack_rows(pack.content, "journal_extract_journals.csv")] == [
        a["journal_id"], b["journal_id"],
    ]  # fmt: skip
