"""The stand-in ERP and the adapter's client for it (Gate 16c-1): it keeps what it is sent, refuses what its rules
refuse, answers the same journal and revision the same way, reverses a document once; the client maps its answers,
and an ERP it can't reach answers every journal ``failed``."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient

from close_app.erp import ErpJournal, ErpLine, StandInErp
from close_app.erp.standin import Rules, main, make_app

RULES = Rules(
    unknown_accounts=frozenset({"5021"}),
    closed_periods=frozenset({("EU01", "2026-06")}),
    reject_above={"EU01": 3_000_000},
)


def journal(journal_id: str = "j1", *, account: str = "5020", amount: int = 1_000, period: str = "2026-09",
            revision: int = 1) -> dict[str, Any]:  # fmt: skip
    return {
        "journal_id": journal_id, "revision": revision, "entity_id": "EU01", "number": 7, "period": period,
        "accounting_date": f"{period}-15", "currency": "EUR", "description": "a test journal",
        "lines": [
            {"account": account, "side": "DR", "amount_minor": amount, "dimensions": {}},
            {"account": "2410", "side": "CR", "amount_minor": amount, "dimensions": {}},
        ],
    }  # fmt: skip


@pytest.fixture
def erp() -> TestClient:
    return TestClient(make_app(RULES))


def test_its_rules_come_from_its_environment() -> None:
    rules = Rules.from_env(
        {
            "ERP_STANDIN_UNKNOWN_ACCOUNTS": "5021, 6099",
            "ERP_STANDIN_CLOSED_PERIODS": "EU01:2026-06",
            "ERP_STANDIN_REJECT_ABOVE_MINOR": "EU01:3000000,UK01:10",
        }
    )
    assert rules == Rules(
        frozenset({"5021", "6099"}), frozenset({("EU01", "2026-06")}), {"EU01": 3_000_000, "UK01": 10}
    )


def test_a_check_refuses_an_unknown_account_and_a_closed_period(erp: TestClient) -> None:
    body = {"journals": [journal("ok"), journal("acct", account="5021"), journal("closed", period="2026-06")]}
    answers = erp.post("/v1/journals:check", json=body).json()["answers"]
    assert [(a["journal_id"], a["outcome"], a.get("code")) for a in answers] == [
        ("ok", "accepted", None), ("acct", "refused", "unknown_account"), ("closed", "refused", "period_closed"),
    ]  # fmt: skip


def test_a_post_keeps_the_journal_answers_it_once_and_rejects_above_its_limit(erp: TestClient) -> None:
    first = erp.post("/v1/journals", json={"journals": [journal()]}).json()["answers"][0]
    assert (first["outcome"], first["document_id"]) == ("accepted", "SI-00000001")
    assert first["url"] == "https://erp-standin.invalid/documents/SI-00000001"
    assert erp.post("/v1/journals", json={"journals": [journal()]}).json()["answers"][0] == first  # the same answer
    revised = erp.post("/v1/journals", json={"journals": [journal(revision=2)]}).json()["answers"][0]
    assert revised["document_id"] == "SI-00000002"  # another revision is another journal to the ERP
    big = erp.post("/v1/journals", json={"journals": [journal("big", amount=3_000_001)]}).json()["answers"][0]
    assert (big["outcome"], big["code"]) == ("rejected", "over_limit")
    kept = erp.get("/v1/documents/SI-00000001").json()
    assert (kept["kind"], kept["journal"]["journal_id"], kept["reversed_by"]) == ("journal", "j1", None)
    assert erp.get("/v1/documents/SI-99999999").status_code == 404


def test_a_document_is_reversed_once(erp: TestClient) -> None:
    doc = erp.post("/v1/journals", json={"journals": [journal()]}).json()["answers"][0]["document_id"]
    reversal = erp.post(f"/v1/documents/{doc}:reverse", json={"journal_id": "r1", "revision": 1}).json()
    assert (reversal["outcome"], reversal["journal_id"]) == ("accepted", "r1")
    assert erp.post(f"/v1/documents/{doc}:reverse", json={"journal_id": "r1", "revision": 1}).json() == reversal
    again = erp.post(f"/v1/documents/{doc}:reverse", json={"journal_id": "r2", "revision": 1}).json()
    assert (again["outcome"], again["code"]) == ("rejected", "already_reversed")
    unknown = erp.post("/v1/documents/SI-99999999:reverse", json={"journal_id": "r3", "revision": 1}).json()
    assert (unknown["outcome"], unknown["code"]) == ("rejected", "unknown_document")


def test_it_refuses_to_run_outside_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOSE_ENV", "prod")
    assert main() == 2


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@pytest.fixture
def served() -> Iterator[str]:
    """The stand-in on a local port, for the adapter's own HTTP client."""
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(make_app(RULES), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


def _erp_journal(journal_id: str, account: str = "5020", amount: int = 1_000) -> ErpJournal:
    lines = (ErpLine(account, "DR", amount), ErpLine("2410", "CR", amount))
    return ErpJournal(journal_id, 1, "EU01", 7, "2026-09", "2026-09-15", "EUR", "a test journal", lines)


def test_the_adapters_client_maps_the_stand_ins_answers(served: str) -> None:
    client = StandInErp(served, timeout_s=5)
    checked = client.check([_erp_journal("a"), _erp_journal("b", account="5021")])
    assert [(a.journal_id, a.outcome, a.code) for a in checked] == [
        ("a", "accepted", None),
        ("b", "refused", "unknown_account"),
    ]
    posted = client.post([_erp_journal("a"), _erp_journal("c", amount=5_000_000)])
    assert [(a.outcome, a.document_id is not None) for a in posted] == [("accepted", True), ("rejected", False)]
    doc = posted[0].document_id
    assert doc is not None
    reversed_ = client.reverse("r", 1, doc)
    assert (reversed_.journal_id, reversed_.outcome) == ("r", "accepted")


def test_an_erps_link_is_kept_only_when_it_is_http_or_https() -> None:
    from close_app.erp import _answers

    j = [_erp_journal("a"), _erp_journal("b")]
    body = {"answers": [
        {"journal_id": "a", "outcome": "accepted", "document_id": "D1", "url": "javascript:alert(1)"},
        {"journal_id": "b", "outcome": "accepted", "document_id": "D2", "url": "https://erp.example/D2"},
    ]}  # fmt: skip
    assert [a.url for a in _answers(body, j, {"accepted"})] == [None, "https://erp.example/D2"]
    assert _answers({"answers": "nonsense"}, j, {"accepted"})[0].outcome == "failed"


def test_an_erp_it_cant_reach_answers_every_journal_failed() -> None:
    client = StandInErp(f"http://127.0.0.1:{_free_port()}", timeout_s=1)  # nothing listens there
    answers = client.post([_erp_journal("a"), _erp_journal("b")])
    assert {(a.outcome, a.code) for a in answers} == {("failed", "unavailable")}
    assert client.reverse("r", 1, "SI-1").outcome == "failed"
