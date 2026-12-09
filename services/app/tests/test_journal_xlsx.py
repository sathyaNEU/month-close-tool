"""XLSX import (Gate 7b): a workbook imports exactly like its CSV, and what could hurt the server, or silently
change an amount, is refused before or while it is read."""

from __future__ import annotations

import ast
import hashlib
import io
import sys
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from journalkit import PREPARER, h, open_period, set_up
from openpyxl import Workbook
from sqlalchemy import Engine, text

from close_app.journals import xlsx, xlsx_child

pytestmark = pytest.mark.pg
HEADER = ["journal_key", "template_id", "accounting_date", "description", "account", "side", "amount"]


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)
    open_period(engine)


def workbook(rows: list[list[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    for row in [HEADER, *rows]:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def as_excel_stores(data: bytes, old: str, new: str) -> bytes:
    """openpyxl writes a float's short form; Excel writes 17 significant digits, so put those back in the sheet."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            body = src.read(item)
            if item.filename == "xl/worksheets/sheet1.xml":
                assert old.encode() in body
                body = body.replace(old.encode(), new.encode(), 1)
            dst.writestr(item, body)
    return out.getvalue()


def upload(client: TestClient, data: bytes) -> Any:
    headers = h(PREPARER) | {"Content-Type": xlsx.CONTENT_TYPE}
    return client.post("/api/v1/journal-imports?entity_id=US01", content=data, headers=headers)


def test_a_workbook_imports_like_its_csv(client: TestClient, engine: Engine, ready: None) -> None:
    day = date(2026, 9, 10)
    data = workbook(
        [
            ["J1", "sample_standard_journal", day, "Carrier accrual true-up", 5020, "DR", Decimal("1234.50")],
            ["J1", None, None, None, 2410, "CR", 1234.5],
        ]
    )
    r = upload(client, data)
    assert r.status_code == 201, r.text
    out = r.json()
    assert (out["status"], out["rows"], len(out["journals"]), out["sha256"]) == (
        "created",
        2,
        1,
        hashlib.sha256(data).hexdigest(),  # the workbook's own hash is recorded
    )
    journal = client.get(f"/api/v1/journals/{out['journals'][0]['journal_id']}", headers=h(PREPARER)).json()
    assert [(ln["account"], ln["side"], ln["amount_minor"]) for ln in journal["lines"]] == [
        ("5020", "DR", 123_450),
        ("2410", "CR", 123_450),
    ]
    assert (journal["accounting_date"], journal["source"]) == ("2026-09-10", "import")


def test_what_a_workbook_cannot_do(client: TestClient, engine: Engine, ready: None) -> None:
    formula = workbook([["J1", "sample_standard_journal", "2026-09-10", "Computed amounts", 5020, "DR", "=1+1"]])
    r = upload(client, formula)
    assert r.status_code == 422
    assert "formula has no calculated value" in r.json()["issues"][0]["message"]
    noisy = workbook(
        [
            ["J1", "sample_standard_journal", "2026-09-10", "Floating point amounts", 5020, "DR", 0.3],
            ["J1", None, None, None, 2410, "CR", 0.3],
        ]
    )
    noisy = as_excel_stores(noisy, "<v>0.3</v>", "<v>0.30000000000000004</v>")  # =0.1+0.2, as Excel saves it
    issues = {(i["path"], i["code"]): i["message"] for i in upload(client, noisy).json()["issues"]}
    assert "0.30000000000000004" in issues["/rows/2/amount", "invalid_amount"]  # not rounded to 0.30 behind your back
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"0" * 20_000_000)
    r = upload(client, bomb.getvalue())
    assert (r.status_code, r.json()["issues"][0]["code"]) == (422, "zip_bomb")
    r = upload(client, b"not a workbook at all")
    assert (r.status_code, r.json()["issues"][0]["code"]) == (422, "invalid_workbook")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM journals")).scalar_one() == 0
        statuses = conn.execute(text("SELECT status FROM journal_imports")).scalars().all()
    assert statuses == ["rejected"] * 4  # every refused file is still recorded


def _sheet_with(data: bytes, sheet: bytes) -> bytes:
    """The workbook with its first sheet's XML replaced."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            dst.writestr(item, sheet if item.filename == "xl/worksheets/sheet1.xml" else src.read(item))
    return out.getvalue()


LAUGHS = b"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE worksheet [
<!ENTITY a "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa">
<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;"><!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">
<!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;"><!ENTITY e "&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;">
<!ENTITY f "&e;&e;&e;&e;&e;&e;&e;&e;&e;&e;"><!ENTITY g "&f;&f;&f;&f;&f;&f;&f;&f;&f;&f;">
<!ENTITY h "&g;&g;&g;&g;&g;&g;&g;&g;&g;&g;"><!ENTITY i "&h;&h;&h;&h;&h;&h;&h;&h;&h;&h;">
]>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
<row r="1"><c r="A1" t="inlineStr"><is><t>&i;</t></is></c></row></sheetData></worksheet>"""


def test_a_workbook_of_too_many_parts_or_too_large_or_of_nested_entities_is_refused_and_the_app_stays_up(
    client: TestClient, engine: Engine, ready: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stage 11b: the archive's limits before any XML is read (here lowered, so the test needs no large file), and a
    workbook whose XML expands an entity a billion times: the parser refuses the amplification in the child, which
    also has its own memory and CPU limits."""
    data = workbook([["J1", "sample_standard_journal", "2026-09-10", "Accrual", 5020, "DR", 10]])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        parts = len(archive.infolist())
        size = sum(e.file_size for e in archive.infolist())
    monkeypatch.setattr(xlsx, "MAX_ENTRIES", parts - 1)
    r = upload(client, data)
    assert (r.status_code, r.json()["issues"][0]["code"]) == (422, "zip_bomb")
    assert "more than" in r.json()["issues"][0]["message"]
    monkeypatch.setattr(xlsx, "MAX_ENTRIES", parts)
    monkeypatch.setattr(xlsx, "MAX_UNCOMPRESSED", size - 1)
    r = upload(client, data)
    assert (r.status_code, r.json()["issues"][0]["code"]) == (422, "zip_bomb")
    monkeypatch.undo()
    r = upload(client, _sheet_with(data, LAUGHS))
    assert r.status_code == 422
    assert r.json()["issues"][0]["code"] == "invalid_workbook"
    assert client.get("/healthz").status_code == 200  # the app carries on
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM journals")).scalar_one() == 0


def test_one_workbook_is_read_at_a_time(
    client: TestClient, engine: Engine, ready: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second upload waits for the parsing slot, and gets a 503 (not recorded as an import) if it stays taken."""
    monkeypatch.setattr(xlsx, "SLOT_WAIT_S", 0.1)
    assert xlsx._SLOTS.acquire(timeout=1)
    try:
        busy = upload(client, workbook([["J1", "sample_standard_journal", "2026-09-10", "Busy", 5020, "DR", 1]]))
    finally:
        xlsx._SLOTS.release()
    assert (busy.status_code, busy.json()["title"]) == (503, "Another workbook is being read")
    assert busy.headers["retry-after"] == "2"  # Stage 12a: every busy answer says when to send it again
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM journal_imports")).scalar_one() == 0


def test_the_parsing_child_reads_a_workbook_well_inside_its_address_space(monkeypatch: pytest.MonkeyPatch) -> None:
    """The child imported the app (FastAPI, pydantic, SQLAlchemy) and, through openpyxl, numpy, whose OpenBLAS
    reserves address space for a thread per CPU: it peaked at 247 MiB of its 256 MiB on two rows, and on a GitHub
    runner it ran out ("SystemError: error return without exception set"). It now reads them within 96 MiB, which
    Linux enforces (macOS doesn't enforce the limit, so there this only reads the workbook)."""
    monkeypatch.setattr(xlsx, "MEMORY_LIMIT", 96 * 1024 * 1024)
    data = workbook([["J1", "sample_standard_journal", "2026-09-10", "Accrual", 5020, "DR", 12.5]])
    assert xlsx.to_csv(data).decode().splitlines()[-1] == "J1,sample_standard_journal,2026-09-10,Accrual,5020,DR,12.5"


def test_the_parsing_child_imports_nothing_of_the_app() -> None:
    tree = ast.parse(Path(xlsx_child.__file__).read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert imported - set(sys.stdlib_module_names) == {"openpyxl"}
