"""The journal workflow's scheduled tasks (Gate 7a), driven by an as-of time instead of sleeping: recurring
journals once per period, reminders and escalation at the matrix's intervals."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from apptestkit import assign, described
from fastapi.testclient import TestClient
from journalkit import (
    APPROVER_1,
    APPROVER_2,
    APPROVER_3,
    CONTROLLER,
    OUTSIDER,
    PREPARER,
    PREPARER_2,
    activate,
    create,
    h,
    moved,
    open_period,
    set_up,
)
from sqlalchemy import Engine, event, text

from close_app.api_models import RecurringSchedule
from close_app.journals import tasks, workflow
from close_contracts.config.envelope import ConfigKind
from close_contracts.samples.journal_workflow import SAMPLE_RECURRING

pytestmark = pytest.mark.pg


def notes(engine: Engine, kind: str | None = None) -> list[tuple[str, str]]:
    sql = "SELECT user_id, dedup_key FROM notifications" + (" WHERE kind = :k" if kind else "") + " ORDER BY dedup_key"
    with engine.connect() as conn:
        return [(str(u), str(k)) for u, k in conn.execute(text(sql), {"k": kind})]


def test_recurring_journals_are_created_once_per_period(client: TestClient, engine: Engine) -> None:
    set_up(engine)
    open_period(engine)  # September only
    monthly = SAMPLE_RECURRING[0].model_copy(update={"preparer": PREPARER})
    quarterly = SAMPLE_RECURRING[1].model_copy(update={"preparer": OUTSIDER})
    activate(engine, ConfigKind.RECURRING_JOURNAL, monthly.recurring_id, monthly)
    activate(engine, ConfigKind.RECURRING_JOURNAL, quarterly.recurring_id, quarterly)
    assert tasks.run_recurring(engine, as_of=datetime(2026, 9, 27, 12, tzinfo=UTC)) == 0  # September's day is the 28th
    at = datetime(2026, 9, 29, 12, tzinfo=UTC)
    assert tasks.run_recurring(engine, as_of=at) == 1
    assert tasks.run_recurring(engine, as_of=at) == 0  # once per period, however often it runs
    items = client.get("/api/v1/journals?entity_id=US01", headers=h(PREPARER)).json()["items"]
    assert [(j["recurring_period"], j["source"], j["status"], j["created_by"]) for j in items] == [
        ("2026-09", "recurring", "approved", PREPARER)
    ]
    assert items[0]["bypass_reason"].startswith("recurring journal")
    skipped = [key for _, key in notes(engine, "recurring_skipped")]
    assert skipped == [
        "recurring_skipped:sample_dispute_fee_accrual:2026-07",  # EU01 has no open period
        "recurring_skipped:sample_reserve_top_up:2026-07",
        "recurring_skipped:sample_reserve_top_up:2026-08",
    ]
    tasks.run_recurring(engine, as_of=at)
    assert len(notes(engine, "recurring_skipped")) == 3  # each skip is reported once
    kinds = [
        e["kind"]
        for e in client.get("/api/v1/journal-exceptions?entity_id=US01", headers=h(CONTROLLER)).json()["items"]
    ]
    assert sorted(kinds) == ["bypass", "recurring_skipped", "recurring_skipped"]


def test_the_schedule_shows_each_recurring_journal_and_what_it_made(
    client: TestClient, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_up(engine)
    open_period(engine)  # September only
    monthly = SAMPLE_RECURRING[0].model_copy(update={"preparer": PREPARER})  # US01, from July, on the 28th
    quarterly = SAMPLE_RECURRING[1].model_copy(update={"preparer": OUTSIDER})  # EU01's
    activate(engine, ConfigKind.RECURRING_JOURNAL, monthly.recurring_id, monthly)
    activate(engine, ConfigKind.RECURRING_JOURNAL, quarterly.recurring_id, quarterly)
    at = datetime(2026, 9, 29, 12, tzinfo=UTC)
    tasks.run_recurring(engine, as_of=at)
    monkeypatch.setattr(workflow, "now", lambda _conn: at)
    r = client.get("/api/v1/recurring-schedule?entity_id=US01", headers=h(PREPARER))
    assert r.status_code == 200, r.text
    [item] = described(RecurringSchedule, r.json())["items"]  # EU01's isn't listed
    assert (item["recurring_id"], item["frequency"], item["currency"]) == (monthly.recurring_id, "monthly", "USD")
    assert item["amount_minor"] == sum(ln.amount_minor for ln in monthly.lines if ln.side == "DR")
    assert [(j["period"], j["status"]) for j in item["journals"]] == [("2026-09", "approved")]
    assert (item["missed"], item["next_due"]) == (["2026-07", "2026-08"], "2026-10")  # skipped: no open period
    monkeypatch.setattr(workflow, "now", lambda _conn: datetime(2026, 9, 20, 12, tzinfo=UTC))
    early = client.get("/api/v1/recurring-schedule?entity_id=US01", headers=h(PREPARER)).json()["items"][0]
    assert (early["missed"], early["next_due"]) == (["2026-07", "2026-08"], "2026-10")  # September's was made
    assert client.get("/api/v1/recurring-schedule?entity_id=EU01", headers=h(PREPARER)).status_code in (403, 404)


def _submitted_at(engine: Engine, journal: dict[str, Any]) -> datetime:
    with engine.connect() as conn:
        since: datetime = conn.execute(
            text("SELECT level_since FROM journals WHERE journal_id = :id"), {"id": journal["journal_id"]}
        ).scalar_one()
    return since


def test_reminders_and_escalation(client: TestClient, engine: Engine) -> None:
    set_up(engine)
    open_period(engine)
    waiting = moved(client, create(client), "submit", PREPARER)
    since = _submitted_at(engine, waiting)
    assert tasks.run_reminders(engine, as_of=since + timedelta(hours=23)) == 0
    level_1 = {APPROVER_1, APPROVER_2, APPROVER_3}  # L2 and L3 approvers may approve level 1
    assert tasks.run_reminders(engine, as_of=since + timedelta(hours=25)) == len(level_1)
    assert tasks.run_reminders(engine, as_of=since + timedelta(hours=25)) == 0
    assert {u for u, _ in notes(engine, "reminder")} == level_1
    # At 73 hours: reminders 2 and 3 are due, and the third escalates (after two reminders). Stage 12a: only the
    # latest is written: a tick that comes late (the scheduler was away) sends one reminder, not a burst of them.
    written = tasks.run_reminders(engine, as_of=since + timedelta(hours=73))
    escalated = {u for u, _ in notes(engine, "escalation")}
    assert escalated == {APPROVER_2, APPROVER_3, CONTROLLER}  # the next level's approvers and the controller
    assert written == len(level_1) + len(escalated)
    assert {key.split(":")[5] for _, key in notes(engine, "reminder")} == {"1", "3"}
    assert tasks.run_reminders(engine, as_of=since + timedelta(hours=74)) == 0
    listed = client.get("/api/v1/notifications", headers=h(APPROVER_1)).json()["items"]
    assert sorted(n["kind"] for n in listed) == ["approval_needed", "reminder", "reminder"]  # 16d-2: told at submit
    mine = [n for n in listed if n["kind"] == "reminder"]
    read = client.post(f"/api/v1/notifications/{mine[0]['notification_id']}:read", headers=h(APPROVER_1))
    assert read.status_code == 200
    assert read.json()["read_at"] is not None
    stranger = client.post(f"/api/v1/notifications/{mine[1]['notification_id']}:read", headers=h(APPROVER_2))
    assert stranger.status_code == 404  # someone else's notification
    moved(client, waiting, "approve", APPROVER_1)
    assert tasks.run_reminders(engine, as_of=since + timedelta(hours=200)) == 0  # nothing waits any more


def _statements(engine: Engine, at: datetime) -> tuple[int, int]:
    """The statements one reminders tick runs, and the notifications it writes."""
    ran: list[str] = []

    def count(*args: Any) -> None:
        ran.append(args[2])

    event.listen(engine, "before_cursor_execute", count)
    try:
        written = tasks.run_reminders(engine, as_of=at)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return len(ran), written


def test_a_ticks_statements_do_not_grow_with_what_waits(client: TestClient, engine: Engine) -> None:
    """Stage 12a: approvers are looked up once per entity and a tick's notifications are written in one statement,
    so five waiting journals take the statements one does; only the rows grow."""
    set_up(engine)
    open_period(engine)
    level_1 = 3  # APPROVER_1, APPROVER_2 and APPROVER_3 may approve level 1
    first = _submitted_at(engine, moved(client, create(client), "submit", PREPARER))
    one, written = _statements(engine, first + timedelta(hours=25))
    assert written == level_1
    waiting = [_submitted_at(engine, moved(client, create(client), "submit", PREPARER)) for _ in range(4)]
    five, written = _statements(engine, max(waiting) + timedelta(hours=25))
    assert (five, written) == (one, 4 * level_1)  # the first journal's reminder was written the tick before
    again, written = _statements(engine, max(waiting) + timedelta(hours=26))
    assert (again, written) == (one, 0)


def test_a_waiting_batch_is_reminded_too(client: TestClient, engine: Engine) -> None:
    set_up(engine)
    open_period(engine)
    assign(engine, PREPARER_2, "journal_approver_l1", "US01")  # prepares a member, so is never reminded
    batch = client.post(
        "/api/v1/journal-batches", json={"entity_id": "US01", "description": "Reminded"}, headers=h(PREPARER)
    ).json()
    for user in (PREPARER, PREPARER_2):
        member = create(client, user=user)
        url = f"/api/v1/journal-batches/{batch['batch_id']}/journals"
        batch = client.post(url, json={"journal_id": member["journal_id"]}, headers=h(user, batch["etag"])).json()
    submitted = client.post(f"/api/v1/journal-batches/{batch['batch_id']}:submit", headers=h(PREPARER, batch["etag"]))
    assert submitted.status_code == 200, submitted.text
    with engine.connect() as conn:
        since: datetime = conn.execute(
            text("SELECT level_since FROM journal_batches WHERE batch_id = :b"), {"b": batch["batch_id"]}
        ).scalar_one()
    assert tasks.run_reminders(engine, as_of=since + timedelta(hours=25)) == 3
    reminded = notes(engine, "reminder")
    assert {u for u, _ in reminded} == {APPROVER_1, APPROVER_2, APPROVER_3}
    assert all(key.startswith(f"reminder:batch:{batch['batch_id']}:1:1:1:") for _, key in reminded)
