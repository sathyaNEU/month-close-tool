"""The ERP adapter in the app (Gate 16c-1), with a fake ERP behind the adapter's three calls.

- **Checking before posting:** a posting run asks the ERP about its journals first; one it refuses stays approved,
  with the ERP's reason on it, and the rest post. A batch posts whole or waits whole. A journal that changed since it
  was checked, or that the ERP couldn't be asked about, waits for the next run.
- **Sending:** the journals the GL took are sent; an accepted one is confirmed with the ERP's document and link, a
  rejected one is ``erp_rejected`` with its message. While the ERP is down, they stay posted and are sent again later.
- **Correcting:** a rejected journal is reversed in the GL, and the reversal is never sent; its copy is a new draft. A
  confirmed journal's reversal is sent as a reversal of its document.
- **The write-back** takes a rejection beside a confirmation; the same answer again is a no-op, another is refused.
- **Every answer** is kept, read back per journal, and in the period's evidence pack.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import AUDITOR, CONTROLLER, PREPARER, approved, create, get, h
from sqlalchemy import Engine, text
from test_evidence_pack import download, rows
from test_journal_posting import ERP, approved_batch, play_job, ready, relay, start_run

from close_app import api_models
from close_app.context import AppContext
from close_app.erp import ErpAnswer, ErpJournal, failed
from close_app.erp import flow as erp_flow
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.query.reference import ReferenceBackend

pytestmark = pytest.mark.pg
__all__ = ["ready", "relay"]  # the posting tests' fixtures, used here by name
UNKNOWN = (("5021", "DR", 500), ("2410", "CR", 500))  # an account the fake ERP's chart lacks


class FakeErp:
    """An ERP that refuses account 5021, rejects journals above ``limit``, and can be down."""

    name = "fake"

    def __init__(self) -> None:
        self.limit: int | None = None
        self.down = False
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.documents: dict[str, str] = {}

    def check(self, journals: Sequence[ErpJournal]) -> list[ErpAnswer]:
        self.calls.append(("check", tuple(j.journal_id for j in journals)))
        if self.down:
            return failed(journals, "the ERP couldn't be reached: TimeoutError")
        return [
            ErpAnswer(j.journal_id, "refused", "unknown_account", "account 5021 isn't in the ERP's chart")
            if any(line.account == "5021" for line in j.lines)
            else ErpAnswer(j.journal_id, "accepted")
            for j in journals
        ]

    def post(self, journals: Sequence[ErpJournal]) -> list[ErpAnswer]:
        self.calls.append(("post", tuple(j.journal_id for j in journals)))
        if self.down:
            return failed(journals, "the ERP couldn't be reached: TimeoutError")
        out = []
        for j in journals:
            if self.limit is not None and j.total_minor > self.limit:
                out.append(ErpAnswer(j.journal_id, "rejected", "over_limit", "above the ERP's approval limit"))
                continue
            doc = self.documents.setdefault(f"{j.journal_id}:{j.revision}", f"DOC-{len(self.documents) + 1}")
            out.append(ErpAnswer(j.journal_id, "accepted", document_id=doc, url=f"https://erp.example/{doc}"))
        return out

    def reverse(self, journal_id: str, revision: int, document_id: str) -> ErpAnswer:
        self.calls.append(("reverse", (journal_id,)))
        doc = f"REV-{document_id}"
        return ErpAnswer(journal_id, "accepted", document_id=doc, url=f"https://erp.example/{doc}")


@pytest.fixture
def erp(ctx: AppContext) -> FakeErp:
    fake = FakeErp()
    ctx.erp = fake
    return fake


def send(ctx: AppContext) -> int:
    assert ctx.erp is not None
    return erp_flow.send_posted(ctx.erp, ctx.engine, frozenset())


def answers(client: TestClient, journal_id: str) -> list[dict[str, Any]]:
    r = client.get(f"/api/v1/journals/{journal_id}/erp-answers", headers=h(AUDITOR))
    assert r.status_code == 200, r.text
    items: list[dict[str, Any]] = described(api_models.ErpPostingList, r.json())["items"]
    return items


def test_the_erps_check_leaves_what_it_refuses_approved_with_why_and_the_rest_post(
    client: TestClient, engine: Engine, ctx: AppContext, erp: FakeErp, ready: None
) -> None:
    fine = approved(client, create(client))
    refused = approved(client, create(client, lines=UNKNOWN))
    run = start_run(client)
    assert run.status_code == 202, run.text
    started = run.json()
    assert started["journal_count"] == 1
    assert {s["number"]: s["reason"] for s in started["skipped"]} == {
        refused["number"]: "the ERP refused it: account 5021 isn't in the ERP's chart"
    }
    left = get(client, refused)
    assert (left["status"], left["erp_check_reason"]) == ("approved", "account 5021 isn't in the ERP's chart")
    assert left["erp_checked_at"] is not None
    assert get(client, fine)["status"] == "posting"
    assert [(a["call"], a["outcome"], a["code"]) for a in answers(client, refused["journal_id"])] == [
        ("check", "refused", "unknown_account")
    ]
    erp.down = True  # the next run can't ask the ERP: nothing posts, and the run says why
    again = start_run(client)
    assert again.status_code == 409
    assert again.json()["skipped"][0]["reason"].startswith("the ERP couldn't check it")


def test_a_batch_posts_whole_or_waits_whole_for_the_erp(
    client: TestClient, engine: Engine, ctx: AppContext, erp: FakeErp, ready: None
) -> None:
    batch = approved_batch(client, create(client), create(client, lines=UNKNOWN))
    single = approved(client, create(client))
    run = start_run(client).json()
    assert run["journal_count"] == 1  # the single journal; the batch waits whole
    reasons = {s["number"]: s["reason"] for s in run["skipped"]}
    numbers = sorted(j["number"] for j in batch["journals"])
    assert reasons[numbers[1]].startswith("the ERP refused it")
    assert reasons[numbers[0]] == "another journal in its batch can't post yet"
    assert get(client, single)["status"] == "posting"


def test_posted_journals_are_sent_confirmed_or_rejected_and_sent_again_after_an_outage(
    client: TestClient,
    engine: Engine,
    ctx: AppContext,
    fake: FakeComputeBackend,
    lake: ReferenceBackend,
    relay: Relay,
    erp: FakeErp,
    ready: None,
) -> None:
    small = approved(client, create(client))
    big = approved(client, create(client, lines=(("5020", "DR", 90_000), ("2410", "CR", 90_000))))
    run = start_run(client).json()
    play_job(engine, relay, ctx, fake, lake, run["run_id"])
    erp.down = True
    assert send(ctx) == 0  # the ERP is down: both stay posted, claimed until the retry interval passes
    assert {get(client, j)["status"] for j in (small, big)} == {"posted"}
    assert send(ctx) == 0  # claimed: not sent again at once
    erp.down, erp.limit = False, 50_000
    with engine.begin() as tx:
        tx.execute(text("UPDATE journals SET erp_sent_at = erp_sent_at - INTERVAL '6 minutes'"))
    assert send(ctx) == 2
    confirmed, rejected = get(client, small), get(client, big)
    assert (confirmed["status"], confirmed["erp_document_id"], confirmed["erp_document_url"]) == (
        "erp_confirmed", "DOC-1", "https://erp.example/DOC-1",
    )  # fmt: skip
    assert (rejected["status"], rejected["erp_message"]) == ("erp_rejected", "above the ERP's approval limit")
    assert [(a["call"], a["outcome"]) for a in answers(client, big["journal_id"])] == [
        ("check", "accepted"), ("post", "failed"), ("post", "rejected"),
    ]  # fmt: skip
    assert send(ctx) == 0  # nothing more to send

    # The rejected journal is reversed in the GL, and the reversal is never sent; its copy is a new draft.
    reversal = client.post(f"/api/v1/journals/{big['journal_id']}:reverse", json={}, headers=h(PREPARER))
    assert reversal.status_code == 201, reversal.text
    assert reversal.json()["erp_skip"] is True
    copy = client.post(f"/api/v1/journals/{big['journal_id']}:copy", headers=h(PREPARER))
    assert copy.status_code == 201, copy.text
    copied = copy.json()
    assert (copied["status"], copied["source"], copied["created_by"]) == ("draft", "manual", PREPARER)
    assert copied["description"].startswith(f"Copy of US01-{big['number']}: ")
    assert [(ln["account"], ln["side"], ln["amount_minor"]) for ln in copied["lines"]] == [
        ("5020", "DR", 90_000), ("2410", "CR", 90_000),
    ]  # fmt: skip

    # A confirmed journal's reversal goes to the ERP as a reversal of its document.
    undo = client.post(f"/api/v1/journals/{small['journal_id']}:reverse", json={}, headers=h(PREPARER)).json()
    assert undo["erp_skip"] is False
    approved(client, get(client, undo))
    later = start_run(client).json()
    play_job(engine, relay, ctx, fake, lake, later["run_id"])
    assert send(ctx) == 1
    assert ("reverse", (small["journal_id"],)) in erp.calls
    assert get(client, undo)["erp_document_id"] == "REV-DOC-1"
    for period, wanted in (("2026-09", ("post", "rejected")), ("2026-10", ("reverse", "accepted"))):
        pack = download(client, CONTROLLER, period=period)  # each period's evidence holds its journals' answers
        assert pack.status_code == 200, pack.text
        assert wanted in {(r["call"], r["outcome"]) for r in rows(pack.content, "erp_postings.csv")}


def test_the_write_back_takes_a_rejection_beside_a_confirmation(
    client: TestClient,
    engine: Engine,
    ctx: AppContext,
    fake: FakeComputeBackend,
    lake: ReferenceBackend,
    relay: Relay,
    ready: None,
) -> None:
    first, second = approved(client, create(client)), approved(client, create(client))
    run = start_run(client).json()
    play_job(engine, relay, ctx, fake, lake, run["run_id"])
    entries = [
        {"journal_id": first["journal_id"], "document_id": "ERP-1", "url": "https://erp.example/ERP-1"},
        {"journal_id": second["journal_id"], "status": "rejected", "message": "Cost center 40 is blocked"},
    ]
    r = client.post("/api/v1/posting/status", json={"entries": entries}, headers=h(ERP))
    assert r.status_code == 200, r.text
    assert (get(client, first)["erp_document_url"], get(client, second)["status"]) == (
        "https://erp.example/ERP-1", "erp_rejected",
    )  # fmt: skip
    assert client.post("/api/v1/posting/status", json={"entries": entries}, headers=h(ERP)).status_code == 200
    flipped = [{"journal_id": second["journal_id"], "document_id": "ERP-2"}]
    refused = client.post("/api/v1/posting/status", json={"entries": flipped}, headers=h(ERP))
    assert refused.status_code == 409
    assert refused.json()["issues"][0]["code"] == "already_rejected"
    for bad in (
        {"journal_id": first["journal_id"], "status": "rejected"},  # a rejection gives the ERP's message
        {"journal_id": first["journal_id"], "document_id": "ERP-1", "url": "javascript:alert(1)"},  # a link is http(s)
    ):
        assert client.post("/api/v1/posting/status", json={"entries": [bad]}, headers=h(ERP)).status_code == 422
    with engine.connect() as conn:
        audited = conn.execute(text("SELECT action FROM audit_events WHERE action LIKE 'journal.erp_%' ORDER BY seq"))
        assert [a for (a,) in audited] == ["journal.erp_confirm", "journal.erp_reject"]


def test_without_an_adapter_nothing_is_checked_or_sent(
    client: TestClient, engine: Engine, ctx: AppContext, ready: None
) -> None:
    assert ctx.erp is None
    refused_by_an_erp = approved(client, create(client, lines=UNKNOWN))
    run = start_run(client).json()
    assert run["journal_count"] == 1  # no ERP to ask: an outside feed writes back
    assert get(client, refused_by_an_erp)["erp_checked_at"] is None
    assert answers(client, refused_by_an_erp["journal_id"]) == []
