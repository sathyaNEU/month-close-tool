"""The next approvers told (Gate 16d-2).

- **At once:** a journal submitted tells each person who may approve its first level, and each level's approval tells
  those who may approve the next; the last one tells no one. A step replayed tells no one twice, and a new
  submission tells them again.
- **Who:** approvers by their own roles, through a group, or as a delegate; never the preparer, anyone who has already
  approved this submission, or anyone the workspace says is gone.
- **A batch** tells its approvers once, about the batch, not about each journal in it.
- **Email waits for a transport:** each notification puts an event on the outbox, which the app's handler takes and
  sends nothing for.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from journalkit import APPROVER_1, APPROVER_2, APPROVER_3, PREPARER, PREPARER_2, create, h, moved, open_period, set_up
from sqlalchemy import Engine, text
from test_journal_batches import acted, add, new_batch

from close_app.journals import notices
from close_platform.outbox import Relay

pytestmark = pytest.mark.pg
LARGE = (("5020", "DR", 2_000_000), ("2410", "CR", 2_000_000))  # 20,000.00: two levels of approval


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)
    open_period(engine)


def told(engine: Engine) -> list[tuple[str, str, Any, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT user_id, message, journal_id, batch_id FROM notifications WHERE kind = 'approval_needed' "
                "ORDER BY created_at, user_id"
            )
        ).all()
    return [(str(u), str(m), str(j) if j else None, str(b) if b else None) for u, m, j, b in rows]


def test_a_submitted_journal_tells_its_first_levels_approvers_and_each_approval_the_next(
    client: TestClient, engine: Engine, ready: None
) -> None:
    journal = moved(client, create(client, lines=LARGE), "submit", PREPARER)
    first = told(engine)
    assert {u for u, *_ in first} == {APPROVER_1, APPROVER_2, APPROVER_3}  # each may approve level 1
    assert first[0][1] == f"US01 journal {journal['number']} waits for your level 1 approval"
    assert {j for *_, j, _ in first} == {journal["journal_id"]}

    journal = moved(client, journal, "approve", APPROVER_1)
    second = told(engine)[len(first) :]
    assert {u for u, *_ in second} == {APPROVER_2, APPROVER_3}  # level 2; not the one who approved level 1
    assert all("level 2" in m for _, m, *_ in second)

    journal = moved(client, journal, "approve", APPROVER_2)
    assert journal["status"] == "approved"
    assert len(told(engine)) == len(first) + len(second)  # the last level tells no one

    with engine.connect() as conn:
        events = conn.execute(
            text("SELECT aggregate_id, payload FROM outbox WHERE topic = :t ORDER BY id"), {"t": notices.TOPIC}
        ).all()
    assert sorted(a for a, _ in events) == sorted(f"person:{u}" for u, *_ in told(engine))
    assert {p["kind"] for _, p in events} == {"approval_needed"}


def test_a_new_submission_tells_them_again_and_a_replay_tells_no_one_twice(
    client: TestClient, engine: Engine, ready: None
) -> None:
    journal = create(client)
    url = f"/api/v1/journals/{journal['journal_id']}:submit"
    headers = h(PREPARER, journal["etag"])
    first = client.post(url, headers=headers)
    again = client.post(url, headers=headers)  # the same key: a replay
    assert (first.status_code, again.headers["Idempotent-Replayed"]) == (200, "true")
    once = told(engine)
    assert len(once) == 3
    recalled = moved(client, first.json(), "recall", PREPARER)
    moved(client, recalled, "submit", PREPARER)
    assert len(told(engine)) == 6  # submission 2 is news again


def test_delegates_and_group_holders_are_told_and_the_gone_are_not(
    client: TestClient, engine: Engine, ready: None
) -> None:
    window = {"starts_on": "2026-01-01", "ends_on": "2027-12-31"}
    given = client.post(
        "/api/v1/delegations", json={"delegate": PREPARER_2, "entity_ids": ["US01"], **window}, headers=h(APPROVER_1)
    )
    assert given.status_code == 201, given.text
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO group_role_assignments (assignment_id, group_name, role, scope, granted_by) "
                "VALUES (gen_random_uuid(), 'Approvers US', 'journal_approver_l1', 'US01', 'test')"
            )
        )
        tx.execute(  # 7099's groups, as the app last read them with their token
            text(
                "INSERT INTO group_memberships (user_id, groups, stands_until) "
                "VALUES ('7099', ARRAY['Approvers US'], clock_timestamp() + interval '1 hour')"
            )
        )
        tx.execute(
            text(
                "INSERT INTO people (user_id, email, display_name, gone_since, gone_reason) "
                "VALUES (:u, 'gone@x', 'Gone Approver', clock_timestamp(), 'inactive') "
                "ON CONFLICT (user_id) DO UPDATE SET gone_since = clock_timestamp(), gone_reason = 'inactive'"
            ),
            {"u": APPROVER_3},
        )
    moved(client, create(client), "submit", PREPARER)
    assert {u for u, *_ in told(engine)} == {APPROVER_1, APPROVER_2, PREPARER_2, "7099"}


def test_a_batch_tells_its_approvers_once_about_the_batch(client: TestClient, engine: Engine, ready: None) -> None:
    batch = new_batch(client)
    for journal in (create(client), create(client, user=PREPARER_2)):
        batch = add(client, batch, journal, user=journal["created_by"]).json()
    acted(client, batch, "submit", PREPARER)
    batch_notices = told(engine)
    assert {u for u, *_ in batch_notices} == {APPROVER_1, APPROVER_2, APPROVER_3}  # its preparers are never told
    assert {(j, b) for *_, j, b in batch_notices} == {(None, batch["batch_id"])}  # about the batch, not its journals
    assert batch_notices[0][1] == 'US01 batch "September close" waits for your level 1 approval'


def test_the_email_handler_takes_each_event_and_sends_nothing_until_an_email_service_is_chosen(
    client: TestClient, engine: Engine, ready: None
) -> None:
    moved(client, create(client), "submit", PREPARER)
    relay = Relay(engine, {notices.TOPIC: notices.deliver}, instance_id="notices-test")
    assert relay.run_once() == 3
    with engine.connect() as conn:
        left = conn.execute(
            text("SELECT count(*) FROM outbox WHERE topic = :t AND delivered_at IS NULL"), {"t": notices.TOPIC}
        ).scalar_one()
    assert left == 0
