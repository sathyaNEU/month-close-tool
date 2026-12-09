"""The writer check in the app (Stage 11a, ADR-0024).

The close checklist's ``ledger_writers`` task passes while only the engine's jobs committed to the engine's tables from
a day before the period's first day, and fails, naming the commit, once anyone else did. The evidence pack lists every
commit in that window, and its manifest and its audit event say whether the check passed. Without a read path the check
can't run, and the pack says it wasn't checked.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import UTC, datetime
from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import CONTROLLER, PERIOD, activate, h, open_period, set_up
from sqlalchemy import Engine, text

from close_app import api_models
from close_app.close.evidence_pack import manifest_of
from close_app.close.ledger_writers import period_window_start, window_start
from close_app.context import AppContext
from close_contracts.config.close import CloseChecklist, CloseTask, TaskReminders
from close_contracts.config.envelope import ConfigKind
from close_platform.query.writers import Commit, ReferenceHistory

pytestmark = pytest.mark.pg
ENGINE = json.dumps({"run_id": "e" * 32, "attempt": 1, "fencing_token": 4, "engine_version": "0.11.0"})
LINES = "ledger.journal_lines"
CHECKLIST = CloseChecklist(
    checklist_id="writers_only",
    name="Writers",
    tasks=(CloseTask(task_id="writers", name="Only the engine wrote its tables", due_day=1, check="ledger_writers"),),
    reminders=TaskReminders(escalate_after_days=2),
)


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)
    for period in (PERIOD, "2026-10"):
        open_period(engine, period=period)
    activate(engine, ConfigKind.CLOSE_CHECKLIST, CHECKLIST.checklist_id, CHECKLIST)


def check(client: TestClient, period: str) -> dict[str, Any]:
    made = client.post("/api/v1/close/checklists", json={"entity_id": "US01", "period": period}, headers=h(CONTROLLER))
    assert made.status_code == 201, made.text
    checked = client.post(f"/api/v1/close/tasks/US01/{period}/writers:check", headers=h(CONTROLLER))
    assert checked.status_code == 200, checked.text
    found: dict[str, Any] = described(api_models.CheckedTask, checked.json())
    return found


def pack(client: TestClient) -> bytes:
    r = client.get(f"/api/v1/evidence-packs?entity_id=US01&period={PERIOD}", headers=h(CONTROLLER))
    assert r.status_code == 200, r.text
    return r.content


def test_the_check_fails_naming_a_commit_by_anyone_but_the_engine_in_its_window_and_passes_a_period_without_one(
    client: TestClient, history: ReferenceHistory, ready: None
) -> None:
    history.add(
        Commit(LINES, 1, datetime(2026, 8, 31, 12, tzinfo=UTC), "MERGE", metadata=ENGINE),  # inside: a day's lead
        Commit(LINES, 2, datetime(2026, 9, 4, 9, tzinfo=UTC), "WRITE"),  # names no engine run
        Commit(LINES, 3, datetime(2026, 10, 2, 9, tzinfo=UTC), "MERGE", metadata=ENGINE),
    )
    september = check(client, PERIOD)
    assert (september["passed"], september["status"]) == (False, "open")
    evidence = september["evidence"]
    assert (evidence["commits"], evidence["exception_count"], evidence["incomplete"]) == (3, 1, [])
    assert evidence["since"] == "2026-08-31T00:00:00+00:00"
    assert evidence["checked_against"] == "the engine's run metadata"
    (exception,) = evidence["exceptions"]
    assert (exception["table"], exception["version"], exception["operation"]) == (LINES, 2, "WRITE")
    assert (exception["by"], exception["why"]) == ("unknown", "names no engine run")
    october = check(client, "2026-10")  # its window starts on 30 September, after the commit outside the engine
    assert (october["passed"], october["status"]) == (True, "done")
    assert (october["evidence"]["commits"], october["evidence"]["exception_count"]) == (1, 0)


def test_the_pack_lists_every_commit_in_its_window_and_whether_the_engine_made_it(
    client: TestClient, engine: Engine, history: ReferenceHistory, ready: None
) -> None:
    assert manifest_of(pack(client))["ledger_writers"]["passed"] is True  # nothing written in the window yet
    history.add(
        Commit(LINES, 1, datetime(2026, 9, 3, tzinfo=UTC), "MERGE", metadata=ENGINE),
        Commit(LINES, 2, datetime(2026, 9, 4, tzinfo=UTC), "RESTORE", user_name="someone@example.com"),
        Commit(LINES, 3, datetime(2026, 9, 5, tzinfo=UTC), "OPTIMIZE"),
    )
    content = pack(client)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        written = list(csv.DictReader(io.StringIO(archive.read("ledger_writers.csv").decode("utf-8"))))
    assert [(w["table"], w["version"], w["operation"], w["committed_by"], w["allowed"]) for w in written] == [
        (LINES, "1", "MERGE", f"run {'e' * 32}", "True"),
        (LINES, "2", "RESTORE", "someone@example.com", "False"),
        (LINES, "3", "OPTIMIZE", "unknown", "True"),
    ]
    assert written[0]["commit_metadata"] == ENGINE
    manifest = manifest_of(content)
    summary = manifest["ledger_writers"]
    assert (summary["checked"], summary["passed"], summary["exception_count"], summary["maintenance"]) == (
        True,
        False,
        1,
        1,
    )
    assert manifest["files"]["ledger_writers.csv"]["rows"] == 3
    with engine.connect() as conn:
        recorded = conn.execute(
            text("SELECT payload FROM audit_events WHERE action = 'evidence.pack' ORDER BY seq DESC LIMIT 1")
        ).scalar_one()
    assert recorded["ledger_writers_passed"] is False


def test_without_a_read_path_the_check_is_refused_and_the_pack_says_it_wasnt_checked(
    client: TestClient, ctx: AppContext, ready: None
) -> None:
    ctx.history = None
    made = client.post("/api/v1/close/checklists", json={"entity_id": "US01", "period": PERIOD}, headers=h(CONTROLLER))
    assert made.status_code == 201, made.text
    refused = client.post(f"/api/v1/close/tasks/US01/{PERIOD}/writers:check", headers=h(CONTROLLER))
    assert refused.status_code == 503
    assert refused.json()["title"] == "The engine's tables can't be read"
    manifest = manifest_of(pack(client))
    assert manifest["ledger_writers"] == {
        "checked": False,
        "reason": "no read path to the engine's tables is configured",
    }
    assert "ledger_writers.csv" not in manifest["files"]


def test_a_window_starts_a_day_before_the_periods_first_day(engine: Engine, ready: None) -> None:
    assert window_start(datetime(2026, 9, 1, tzinfo=UTC).date()) == datetime(2026, 8, 31, tzinfo=UTC)
    with engine.connect() as conn:
        assert period_window_start(conn, "US01", PERIOD) == datetime(2026, 8, 31, tzinfo=UTC)
        assert period_window_start(conn, "US01", "2027-03") == datetime(2027, 2, 28, tzinfo=UTC)  # no such period yet
