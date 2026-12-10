"""Comments and links on a journal (Gate 16d-1).

- **Comments:** anyone who may read a journal comments on it, at any status, in 1 to 4,000 characters kept as written.
  They are read oldest first, with who wrote each and when, audited, and in the period's evidence pack. Outside the
  journal's entity, the journal isn't there.
- **Links:** its preparer adds and removes ``https://`` links while it is a draft, at most 20 live. A removed one is
  kept, marked removed. Another person, a later status, or another kind of address is refused.
"""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import described
from fastapi.testclient import TestClient
from journalkit import APPROVER_1, AUDITOR, OUTSIDER, PREPARER, PREPARER_2, create, h, moved, open_period, set_up
from sqlalchemy import Engine, text
from test_evidence_pack import download as evidence_pack
from test_evidence_pack import rows as pack_rows

from close_app.api_models import JournalComment, JournalCommentList, JournalLink, JournalLinkList
from close_app.journals import comments

pytestmark = pytest.mark.pg
J = "/api/v1/journals"


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)
    open_period(engine)


def say(client: TestClient, journal: dict[str, Any], body: str, user: str = APPROVER_1) -> Any:
    return client.post(f"{J}/{journal['journal_id']}/comments", json={"body": body}, headers=h(user))


def link(client: TestClient, journal: dict[str, Any], url: str, label: str = "Contract", user: str = PREPARER) -> Any:
    return client.post(f"{J}/{journal['journal_id']}/links", json={"url": url, "label": label}, headers=h(user))


def test_anyone_who_may_read_a_journal_comments_on_it_and_the_comments_are_kept_as_written(
    client: TestClient, engine: Engine, ready: None
) -> None:
    journal = create(client)
    asked = say(client, journal, "Which carrier is this for?\nThe invoice names two.")
    assert asked.status_code == 201, asked.text
    described(JournalComment, asked.json())
    submitted = moved(client, journal, "submit", PREPARER)
    answered = say(client, submitted, "Both: the split is in the attachment.", user=PREPARER)
    assert answered.status_code == 201, answered.text
    noted = say(client, submitted, "Seen for the audit file.", user=AUDITOR)  # an auditor reads, so may comment
    assert noted.status_code == 201, noted.text

    listed = client.get(f"{J}/{journal['journal_id']}/comments", headers=h(PREPARER_2))
    assert listed.status_code == 200, listed.text
    body = described(JournalCommentList, listed.json())
    assert [(c["author"], c["body"]) for c in body["items"]] == [
        (APPROVER_1, "Which carrier is this for?\nThe invoice names two."),
        (PREPARER, "Both: the split is in the attachment."),
        (AUDITOR, "Seen for the audit file."),
    ]
    assert body["total"] == 3

    for bad in ("", "   \n ", "x" * 4001):
        assert say(client, journal, bad).status_code == 422
    assert say(client, journal, "From another entity", user=OUTSIDER).status_code == 404
    assert client.get(f"{J}/{journal['journal_id']}/comments", headers=h(OUTSIDER)).status_code == 404

    with engine.connect() as conn:
        audited = conn.execute(
            text("SELECT actor, payload FROM audit_events WHERE action = 'journal.comment' ORDER BY seq")
        ).all()
    assert [a for a, _ in audited] == [APPROVER_1, PREPARER, AUDITOR]
    assert audited[0][1]["length"] == len("Which carrier is this for?\nThe invoice names two.")

    pack = evidence_pack(client, AUDITOR)
    assert [r["body"] for r in pack_rows(pack.content, "journal_comments.csv")] == [c["body"] for c in body["items"]]


def test_a_journals_comments_are_read_up_to_their_limit_with_how_many_there_are(
    client: TestClient, ready: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = create(client)
    for n in range(3):
        assert say(client, journal, f"Comment {n}").status_code == 201
    monkeypatch.setattr(comments, "MAX_SHOWN", 2)
    listed = client.get(f"{J}/{journal['journal_id']}/comments", headers=h(PREPARER)).json()
    assert ([c["body"] for c in listed["items"]], listed["total"]) == (["Comment 0", "Comment 1"], 3)


def test_its_preparer_adds_and_removes_https_links_on_a_draft(client: TestClient, ready: None) -> None:
    journal = create(client)
    added = link(client, journal, "https://contracts.example/carrier-2026?rev=3", "Carrier contract")
    assert added.status_code == 201, added.text
    first = described(JournalLink, added.json())
    assert (first["url"], first["label"], first["added_by"], first["removed_at"]) == (
        "https://contracts.example/carrier-2026?rev=3", "Carrier contract", PREPARER, None,
    )  # fmt: skip

    for url in ("http://plain.example/x", "javascript:alert(1)", "https://has space.example", "ftp://x.example"):
        assert link(client, journal, url).status_code == 422, url
    assert link(client, journal, "https://contracts.example/a", user=PREPARER_2).status_code == 409  # not theirs

    remove = f"{J}/{journal['journal_id']}/links/{first['link_id']}:remove"
    removed = client.post(remove, headers=h(PREPARER))
    assert removed.status_code == 200, removed.text
    assert (removed.json()["removed_by"], removed.json()["removed_at"] is not None) == (PREPARER, True)
    assert client.post(remove, headers=h(PREPARER)).status_code == 409  # already removed

    kept = described(JournalLinkList, client.get(f"{J}/{journal['journal_id']}/links", headers=h(AUDITOR)).json())
    assert [(lk["link_id"], lk["removed_at"] is not None) for lk in kept["items"]] == [(first["link_id"], True)]

    second = link(client, journal, "https://contracts.example/rates").json()
    submitted = moved(client, journal, "submit", PREPARER)
    assert link(client, submitted, "https://contracts.example/late").status_code == 409  # drafts only
    late = client.post(f"{J}/{journal['journal_id']}/links/{second['link_id']}:remove", headers=h(PREPARER))
    assert late.status_code == 409


def test_a_journal_has_at_most_twenty_live_links(client: TestClient, ready: None) -> None:
    journal = create(client)
    made = [link(client, journal, f"https://docs.example/{n}").json() for n in range(comments.MAX_LINKS)]
    full = link(client, journal, "https://docs.example/one-more")
    assert (full.status_code, full.json()["title"]) == (409, "The journal has as many links as it may")
    client.post(f"{J}/{journal['journal_id']}/links/{made[0]['link_id']}:remove", headers=h(PREPARER))
    assert link(client, journal, "https://docs.example/in-its-place").status_code == 201
