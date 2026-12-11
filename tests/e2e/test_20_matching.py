"""Transaction matching through the stack (Gate 15a).

1. alice authors, and dave approves and activates, the bank template's data sources and its match set for US01, under
   names of their own, so the test runs on a stack that already has others.
2. The generator's ``tiny`` data is in the lake (``test_15`` writes it when the lake has none).
3. alice, a match preparer in US01, runs the match set. The app snapshots it, the coordinator starts ``match_ref``
   on the jobs emulator, and the run settles with the reference matcher's decisions: its digest is the one the plan
   worked out in memory on the same rows gives.
4. A rerun matches nothing more and writes nothing. dave sees both runs; carol, with no entities, none.
5. Stage 15b: the results read back through the read path are the plan's: every item with its status, amount and
   date, the matches as the plan grouped the items, a group's members, and an item's moves.
7. Stage 15b-3, on a copy of the payouts template that leaves items open: the run finds them past a day's threshold
   as exceptions; alice takes one, looks into it, comments on its item and resolves it, and the next run leaves the
   resolution as it is; a hold must give one of the match set's reason codes.
8. Stage 15d, on a copy of the bank template whose first rule suggests: alice reads the three suggestions' items in one
   call and confirms them in one batch, which the run it starts applies; the same batch again is refused whole. A
   view she shares is read by dave, then changed with its ETag and removed.
9. Stage 15e-1, on a copy of the bank template whose side b reads files people upload: alice uploads a file with a
   credit for one of tiny's payouts and a row she got wrong. The good row lands in the lake through the upload_ref
   job, the wrong one is kept with why, and the match set reading the source runs by itself and matches the credit
   with its payout. carol, with no entities, can't read the upload.
10. Stage 15e-2, on a copy of the bank template whose side b reads a table already "in Databricks" (on the stack, a
   Delta table under the lake's ``external/``): dave registers the table, its columns read through the read path;
   alice can't. alice's data source reads it, and her match set's first run finds it empty; a credit for one of tiny's
   payouts is appended, and the next run, pinned to the table's new version, matches it with its payout. The table
   can't be removed while the data source names it.
11. Stage 15e-3, on a copy of the bank template whose side b reads a table holding one credit, two months late: the
   late rule suggests it with its payout, and the reconciliation of US01's October supported by the payouts open at
   its end counts all three. alice confirms the suggestion; the next refresh counts the same, the payout now matched
   after October's end. One payout goes to October's cash reconciliation as a timing item (never to the one that
   counts it already), another to a draft journal, which is cancelled; each is linked to what holds it.
6. Stage 15b-2, on a match set of its own: alice unmatches two matches, and each command starts the run that applies
   it (or waits for the one in progress); their items are held, and the waterfall doesn't match them again. She
   matches them across by hand, which leaves a difference: dave, a controller, approves one and declines the other,
   and the next run makes the approved one a manual group with its difference. Each command's outcome is recorded,
   and the moves name the command behind them.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from stacklib import User, external_table, wait_until
from test_13_journals import _active, _make_active, _post, _sample
from test_15_fx_journals import _rates_in_the_lake

from close_contracts.config.data_source import DataSource
from close_contracts.config.match_set import MatchSet
from close_contracts.default_sources import DEFAULT_SOURCES
from close_contracts.personal import TEST_KEY, Tokenizer
from close_contracts.templates import BY_ID
from close_datagen.generate import generate
from close_datagen.profiles import PROFILES
from close_datagen.world import CALENDARS
from close_engine.reference.match_run import SourceRows, State, plan_run

pytestmark = pytest.mark.stack
SOURCES = {s.source_id: s for s in DEFAULT_SOURCES}
TEMPLATE = "t3_stripe_bank_bai2_us01"


def _activate(alice: User, dave: User, resource: str, spec: dict[str, Any]) -> None:
    v = _post(alice, f"/api/v1/{resource}", {"effective_from": "2026-10-01", "spec": spec})
    assert v.status_code == 201, v.text
    body: dict[str, Any] = v.json()
    for verb, who in (("submit", alice), ("approve", dave), ("activate", dave)):
        r = _post(who, f"/api/v1/{resource}/{body['config_id']}/versions/{body['version']}:{verb}", etag=body["etag"])
        assert r.status_code == 200, r.text
        body = r.json()
    assert body["status"] == "active"


def _settled(user: User, run_id: str) -> dict[str, Any] | None:
    run: dict[str, Any] = user.http.get(f"/api/v1/matching/runs/{run_id}").json()
    return run if run["status"] != "running" else None


def _match(alice: User, match_set_id: str) -> dict[str, Any]:
    started = _post(alice, "/api/v1/matching/runs", {"match_set_id": match_set_id, "entity_id": "US01"})
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]
    settled: dict[str, Any] = wait_until(lambda: _settled(alice, run_id), 600, interval=2, what="the matching run")
    return settled


def _own_match_set(
    alice: User, dave: User, *, template_id: str = TEMPLATE, **changes: Any
) -> tuple[MatchSet, dict[str, DataSource]]:
    """A template (the bank's by default) and its data sources under names of their own, active in US01."""
    suffix = uuid.uuid4().hex[:8]
    template = BY_ID[template_id]
    renamed: dict[str, DataSource] = {}
    for binding in template.sources:
        spec = SOURCES[binding.source_id].model_dump(mode="json") | {"source_id": f"{binding.source_id[:12]}_{suffix}"}
        _activate(alice, dave, "data-sources", spec)
        renamed[binding.source_id] = DataSource.model_validate(spec)
    spec = template.model_dump(mode="json") | {"match_set_id": f"{template_id[:2]}_{suffix}", "entity_ids": ["US01"]}
    spec |= changes
    spec["sources"] = [b | {"source_id": renamed[b["source_id"]].source_id} for b in spec["sources"]]
    _activate(alice, dave, "match-sets", spec)
    _rates_in_the_lake(alice)  # the generator's tiny data, written once
    return MatchSet.model_validate(spec), renamed


def test_a_match_set_runs_on_the_stack_as_the_reference_matcher_decides_and_a_rerun_writes_nothing() -> None:
    alice, carol, dave = User("alice"), User("carol"), User("dave")
    match_set, renamed = _own_match_set(alice, dave)

    first = _match(alice, match_set.match_set_id)
    assert first["status"] == "succeeded", first
    rows = generate(11, PROFILES["tiny"], "e2e", tokenizer=Tokenizer(TEST_KEY)).rows
    landing = [SourceRows(s, rows[s.landing_table], 0) for s in renamed.values()]
    at = datetime.fromisoformat(first["requested_at"]).astimezone(UTC)
    expected = plan_run(match_set, "US01", landing, State(), run_id="e2e", at=at, as_of=at.date(), calendars=CALENDARS)
    assert first["digest"] == expected.totals["digest"]
    assert (first["items"], first["matched"], first["open"]) == (
        expected.totals["items"],
        expected.totals["matched"],
        expected.totals["open"],
    )
    assert first["totals"]["groups"] == expected.totals["groups"]
    assert first["items"] > 0

    again = _match(alice, match_set.match_set_id)
    assert again["status"] == "succeeded", again
    assert again["totals"]["rows"] == dict.fromkeys(again["totals"]["rows"], 0)
    assert again["totals"]["held"] == expected.totals["matched"]

    listed = dave.http.get(f"/api/v1/matching/runs?entity_id=US01&match_set_id={match_set.match_set_id}").json()
    assert [r["run_id"] for r in listed["items"]] == [again["run_id"], first["run_id"]]
    assert carol.http.get("/api/v1/matching/runs").status_code == 403  # no entities, no matching.read

    base = f"/api/v1/matching/sets/{match_set.match_set_id}"
    page = alice.http.get(f"{base}/items?entity_id=US01&page_size=500")
    assert page.status_code == 200, page.text
    items = page.json()
    assert items["next_cursor"] is None
    got = {i["item_id"]: (i["status"], i["amount_minor"], i["transaction_date"]) for i in items["items"]}
    want = {i["item_id"]: (i["status"], i["amount_minor"], i["transaction_date"].isoformat()) for i in expected.items}
    assert got == want
    assert sum(t["items"] for t in items["totals"]) == len(want)
    assert _matches(items["items"]) == _matches(expected.items)  # group ids name the run; the items they hold don't
    one = next(i for i in items["items"] if i["status"] == "matched")
    detail = dave.http.get(f"{base}/groups/{one['group_id']}?entity_id=US01")
    assert detail.status_code == 200, detail.text
    held = {i["item_id"] for i in items["items"] if i["group_id"] == one["group_id"]}
    assert {m["item_id"] for m in detail.json()["members"]} == held
    history = alice.http.get(f"{base}/items/{one['item_id']}/history?entity_id=US01")
    assert history.status_code == 200, history.text
    assert [(m["from_status"], m["to_status"], m["reason"]) for m in history.json()["moves"]] == [
        (None, "matched", "auto_rule")
    ]
    assert carol.http.get(f"{base}/items?entity_id=US01").status_code in {403, 404}


def _matches(items: Iterable[Mapping[str, Any]]) -> set[frozenset[str]]:
    """The items each live group holds, as sets of item ids."""
    held: defaultdict[str, set[str]] = defaultdict(set)
    for item in items:
        if item["group_id"]:
            held[str(item["group_id"])].add(str(item["item_id"]))
    return {frozenset(ids) for ids in held.values()}


def _command(user: User, match_set_id: str, body: dict[str, Any]) -> dict[str, Any]:
    made = _post(user, f"/api/v1/matching/sets/{match_set_id}/commands", {"entity_id": "US01", **body})
    assert made.status_code == 201, made.text
    command: dict[str, Any] = made.json()
    return command


def _outcome(user: User, command_id: str) -> dict[str, Any] | None:
    found: dict[str, Any] = user.http.get(f"/api/v1/matching/commands/{command_id}").json()
    return found if found["status"] in {"applied", "refused", "declined", "cancelled"} else None


def _applied(user: User, command_id: str) -> dict[str, Any]:
    done: dict[str, Any] = wait_until(lambda: _outcome(user, command_id), 600, interval=2, what="the command's run")
    assert done["status"] == "applied", done
    return done


def _items(user: User, match_set_id: str) -> dict[str, dict[str, Any]]:
    page = user.http.get(f"/api/v1/matching/sets/{match_set_id}/items?entity_id=US01&page_size=500")
    assert page.status_code == 200, page.text
    return {i["item_id"]: i for i in page.json()["items"]}


def test_peoples_commands_are_applied_by_the_next_run_and_read_back() -> None:
    alice, dave = User("alice"), User("dave")
    limits: dict[str, Any] = {
        "manual_match": {"max_difference_minor": 10**9, "one_currency": True, "second_person": "with_difference"}
    }
    match_set, _ = _own_match_set(alice, dave, **limits)
    ms = match_set.match_set_id
    assert _match(alice, ms)["status"] == "succeeded"
    items = _items(alice, ms)
    pairs = sorted(
        (group, *sorted(ids, key=lambda i: items[i]["role"]))
        for group, ids in {g: [i for i, r in items.items() if r["group_id"] == g] for g in
                           {r["group_id"] for r in items.values() if r["group_id"]}}.items()
    )  # fmt: skip
    (g1, a1, b1), (g2, a2, b2) = pairs[:2]

    # Unmatching: the first command starts a run; the second waits for it, then the settling starts the next.
    unmatched = [
        _command(alice, ms, {"kind": "unmatch", "group_id": g, "reason_code": "wrong_pair",
                             "items": [{"item_id": i, "item_version": items[i]["item_version"]} for i in (a, b)]})
        for g, a, b in ((g1, a1, b1), (g2, a2, b2))
    ]  # fmt: skip
    for made in unmatched:
        assert made["needs_approval"] is False
        _applied(alice, made["command_id"])
    held = _items(alice, ms)
    assert {i: held[i]["status"] for i in (a1, b1, a2, b2)} == dict.fromkeys((a1, b1, a2, b2), "held")
    history = alice.http.get(f"/api/v1/matching/sets/{ms}/items/{a1}/history?entity_id=US01").json()
    last = history["moves"][-1]
    assert (last["from_status"], last["to_status"], last["reason"], last["command_id"]) == (
        "matched", "held", "unmatched", unmatched[0]["command_id"],
    )  # fmt: skip
    group = dave.http.get(f"/api/v1/matching/sets/{ms}/groups/{g1}?entity_id=US01").json()["group"]
    assert (group["status"], group["reason_code"], group["command_id"]) == (
        "unmatched", "wrong_pair", unmatched[0]["command_id"],
    )  # fmt: skip

    # Across by hand, each leaving a difference: dave approves one and declines the other.
    def by_hand(a: str, b: str) -> dict[str, Any]:
        refs = [{"item_id": i, "item_version": held[i]["item_version"]} for i in (a, b)]
        return _command(alice, ms, {"kind": "manual_match", "items": refs, "reason_code": "timing_difference"})

    first, second = by_hand(a1, b2), by_hand(a2, b1)
    for made in (first, second):
        assert (made["status"], made["needs_approval"]) == ("awaiting_approval", True), made
        assert made["difference_minor"] != 0
    own = _post(alice, f"/api/v1/matching/commands/{first['command_id']}:approve", {"comment": "mine"})
    assert own.status_code == 403, own.text  # a match preparer doesn't approve, let alone their own
    no = _post(dave, f"/api/v1/matching/commands/{second['command_id']}:decline", {"comment": "not the same payout"})
    assert (no.status_code, no.json()["status"]) == (200, "declined"), no.text
    yes = _post(dave, f"/api/v1/matching/commands/{first['command_id']}:approve", {"comment": "agreed"})
    assert yes.status_code == 200, yes.text
    done = _applied(alice, first["command_id"])
    after = _items(alice, ms)
    manual = after[a1]["group_id"]
    assert manual == after[b2]["group_id"] == done["outcome_group_id"]
    made = dave.http.get(f"/api/v1/matching/sets/{ms}/groups/{manual}?entity_id=US01").json()["group"]
    assert (made["match_type"], made["status"], made["difference_minor"], made["command_id"]) == (
        "manual", "confirmed", first["difference_minor"], first["command_id"],
    )  # fmt: skip
    assert (after[a2]["status"], after[b1]["status"]) == ("held", "held")  # the declined one changed nothing

    # A rerun keeps all of it: the holds hold, and the manual group stands.
    again = _match(alice, ms)
    assert again["status"] == "succeeded", again
    assert again["totals"]["rows"] == dict.fromkeys(again["totals"]["rows"], 0)


def test_exceptions_reasons_and_comments_on_the_stack() -> None:
    alice, dave = User("alice"), User("dave")
    reasons: dict[str, Any] = {
        "reason_codes": [{"code": "chasing_the_bank", "label": "Waiting on the bank", "kinds": ["hold"]}],
        "reason_required": ["hold"],
        "exception_after_days": 1,
    }
    match_set, _ = _own_match_set(alice, dave, template_id="t2_stripe_payouts", **reasons)
    ms = match_set.match_set_id
    assert _match(alice, ms)["status"] == "succeeded"
    url = f"/api/v1/matching/exceptions?entity_id=US01&match_set_id={ms}"
    found = alice.http.get(url).json()["items"]
    open_items = {i: r for i, r in _items(alice, ms).items() if r["status"] == "open"}
    assert found, "tiny leaves items of the payouts template open"
    assert {e["item_id"] for e in found} == set(open_items)  # every open item: tiny's are months old
    assert [e["transaction_date"] for e in found] == sorted(e["transaction_date"] for e in found)

    first = found[0]
    one = f"/api/v1/matching/exceptions/{first['exception_id']}"
    assert _post(alice, one + ":assign", {"owner": "me"}).json()["owner"]
    assert _post(alice, one + ":investigate").json()["status"] == "investigating"
    comments = f"/api/v1/matching/sets/{ms}/comments"
    said = _post(alice, comments, {"entity_id": "US01", "item_id": first["item_id"], "body": "Asked Stripe."})
    assert said.status_code == 201, said.text
    listed = dave.http.get(f"{comments}?entity_id=US01&item_id={first['item_id']}").json()["items"]
    assert [c["body"] for c in listed] == ["Asked Stripe."]
    done = _post(alice, one + ":resolve", {"resolution": "A payout Stripe reversed; written off"})
    assert done.json()["status"] == "resolved", done.text

    # A hold must give the match set's reason; with it, the next run applies it.
    other = found[1]["item_id"]
    ref = {"item_id": other, "item_version": open_items[other]["item_version"]}
    bare = _post(alice, f"/api/v1/matching/sets/{ms}/commands", {"entity_id": "US01", "kind": "hold", "items": [ref]})
    assert bare.status_code == 422, bare.text
    held = _command(alice, ms, {"kind": "hold", "items": [ref], "reason_code": "chasing_the_bank"})
    _applied(alice, held["command_id"])
    assert _items(alice, ms)[other]["status"] == "held"

    # The next run finds the resolved item still open: a person's resolution of an unchanged item stands.
    assert _match(alice, ms)["status"] == "succeeded"
    again = {e["item_id"]: e for e in alice.http.get(url).json()["items"]}
    assert again[first["item_id"]]["status"] == "resolved"


def test_suggestions_confirmed_in_one_batch_and_a_shared_view_on_the_stack() -> None:
    alice, dave = User("alice"), User("dave")
    rules = [r.model_dump(mode="json") for r in BY_ID[TEMPLATE].pass_rules]
    rules[0]["outcome"] = "suggested"
    match_set, _ = _own_match_set(alice, dave, pass_rules=rules)
    ms = match_set.match_set_id
    assert _match(alice, ms)["status"] == "succeeded"
    pending = alice.http.get(f"/api/v1/matching/sets/{ms}/groups?entity_id=US01&status=pending").json()["items"]
    assert len(pending) == 3, pending  # tiny's three payouts, each with its bank line, wait for a person
    ids = sorted(g["group_id"] for g in pending)
    asked = "&".join(f"group_id={g}" for g in ids)
    members = alice.http.get(f"/api/v1/matching/sets/{ms}/members?entity_id=US01&{asked}").json()["items"]
    named: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in members:
        named[m["group_id"]].append({"item_id": m["item_id"], "item_version": m["item_version"]})
    assert sorted(named) == ids
    assert all(len(items) == 2 for items in named.values())  # a payout and its bank line
    batch = {"entity_id": "US01", "commands": [{"kind": "confirm", "group_id": g, "items": named[g]} for g in ids]}
    made = _post(alice, f"/api/v1/matching/sets/{ms}/commands:batch", batch)
    assert made.status_code == 201, made.text
    for command in made.json()["items"]:
        _applied(alice, command["command_id"])
    confirmed = alice.http.get(f"/api/v1/matching/sets/{ms}/groups?entity_id=US01&status=confirmed").json()["items"]
    assert sorted(g["group_id"] for g in confirmed) == ids
    again = _post(alice, f"/api/v1/matching/sets/{ms}/commands:batch", batch)  # the groups are confirmed now
    assert again.status_code == 409, again.text
    assert [r["index"] for r in again.json()["refusals"]] == [0, 1, 2]

    views = f"/api/v1/matching/sets/{ms}/views"
    spec = {"sides": [{"role": "a"}, {"role": "b", "sort": "amount_minor", "descending": True}]}
    saved = _post(alice, views, {"entity_id": "US01", "name": "Largest lines first", "shared": True, "spec": spec})
    assert saved.status_code == 201, saved.text
    view = saved.json()
    assert [v["name"] for v in dave.http.get(f"{views}?entity_id=US01").json()["items"]] == ["Largest lines first"]
    url = f"/api/v1/matching/views/{view['view_id']}"
    change = {"name": "Largest lines first", "shared": False, "spec": spec}
    assert dave.http.put(url, json=change, headers={"If-Match": view["etag"]}).status_code == 403  # not his
    changed = alice.http.put(url, json=change, headers={"If-Match": view["etag"]})
    assert changed.status_code == 200, changed.text
    assert dave.http.get(f"{views}?entity_id=US01").json()["items"] == []  # no longer shared
    removed = _post(alice, url + ":remove", etag=changed.json()["etag"])
    assert removed.status_code == 200, removed.text


UPLOAD_SOURCE: dict[str, Any] = {  # Stage 15e-1: bank credits, uploaded as files
    "source_id": "credits",
    "kind": "upload",
    "landing_table": "landing.matching_uploads",
    "file_columns": [
        {"name": "payout", "header": "Payout", "type": "text", "required": True},
        {"name": "credited_on", "header": "Credited on", "type": "date", "required": True},
        {"name": "amount", "header": "Amount", "type": "amount", "required": True},
        {"name": "currency", "header": "Currency", "type": "text", "required": True},
    ],
    "identity_key": ["payout"],
    "mapping": {
        "entity_id": {"col": "entity_id"},
        "currency": {"col": "currency"},
        "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
        "transaction_date": {"col": "credited_on"},
        "value_date": {"col": "credited_on"},
        "reference": {"col": "payout"},
    },
}


def _ingested(user: User, upload_id: str) -> dict[str, Any] | None:
    upload: dict[str, Any] = user.http.get(f"/api/v1/matching/uploads/{upload_id}").json()
    return upload if upload["status"] not in {"received", "ingesting"} else None


def _run_after(user: User, match_set_id: str, before: set[str]) -> dict[str, Any] | None:
    runs = user.http.get(f"/api/v1/matching/runs?entity_id=US01&match_set_id={match_set_id}").json()["items"]
    started = [r for r in runs if r["run_id"] not in before and r["status"] != "running"]
    return started[0] if started else None


def test_an_uploaded_file_lands_and_the_match_set_reading_it_runs_on_the_stack() -> None:
    alice, carol, dave = User("alice"), User("carol"), User("dave")
    suffix = uuid.uuid4().hex[:8]
    credits = UPLOAD_SOURCE | {"source_id": f"credits_{suffix}"}
    payouts = SOURCES["stripe_payouts"].model_dump(mode="json") | {"source_id": f"stripe_payo_{suffix}"}
    for spec in (credits, payouts):
        _activate(alice, dave, "data-sources", spec)
    match_set = BY_ID[TEMPLATE].model_dump(mode="json") | {"match_set_id": f"t3_up_{suffix}", "entity_ids": ["US01"]}
    match_set["sources"] = [{"role": "a", "source_id": payouts["source_id"], "scope": None},
                            {"role": "b", "source_id": credits["source_id"], "scope": None}]  # fmt: skip
    _activate(alice, dave, "match-sets", match_set)
    _rates_in_the_lake(alice)  # the generator's tiny data, written once
    ms = match_set["match_set_id"]
    first = _match(alice, ms)  # the payouts alone: no file uploaded yet
    assert first["status"] == "succeeded", first
    items = alice.http.get(f"/api/v1/matching/sets/{ms}/items?entity_id=US01&page_size=500").json()["items"]
    payout = next(i for i in sorted(items, key=lambda i: i["item_id"]) if i["reference_2"] and i["currency"] == "USD")
    amount = Decimal(payout["amount_minor"]).scaleb(-2)  # USD's two decimals
    file = (
        f"Payout,Credited on,Amount,Currency\n{payout['reference_2']},{payout['value_date']},{amount},USD\nX,,abc,USD\n"
    )

    url = f"/api/v1/matching/uploads?data_source_id={credits['source_id']}&entity_id=US01&file_name=credits.csv"
    headers = {"Content-Type": "text/csv", "Idempotency-Key": f"e2e-{uuid.uuid4()}"}
    sent = alice.http.post(url, content=file.encode(), headers=headers)
    assert sent.status_code == 201, sent.text
    upload = sent.json()
    assert (upload["rows_accepted"], upload["rows_rejected"]) == (1, 1)
    landed = wait_until(lambda: _ingested(alice, upload["upload_id"]), 600, interval=2, what="the upload's ingest")
    assert landed["status"] == "ingested", landed
    rejects = alice.http.get(f"/api/v1/matching/uploads/{upload['upload_id']}/rejects.csv")
    assert rejects.status_code == 200, rejects.text
    assert rejects.text.splitlines()[1].startswith("3,")
    run = wait_until(
        lambda: _run_after(alice, ms, {first["run_id"]}), 600, interval=2, what="the run the upload starts"
    )
    assert run["status"] == "succeeded", run

    items = alice.http.get(f"/api/v1/matching/sets/{ms}/items?entity_id=US01&page_size=500").json()["items"]
    [credit] = [i for i in items if i["data_source_id"] == credits["source_id"]]
    assert (credit["status"], credit["amount_minor"], credit["reference"]) == (
        "matched", payout["amount_minor"], payout["reference_2"]
    )  # fmt: skip
    matched = next(i for i in items if i["item_id"] == payout["item_id"])
    assert (matched["status"], matched["group_id"]) == ("matched", credit["group_id"])
    listed = dave.http.get(f"/api/v1/matching/uploads?entity_id=US01&data_source_id={credits['source_id']}").json()
    assert [u["upload_id"] for u in listed["items"]] == [upload["upload_id"]]
    assert carol.http.get(f"/api/v1/matching/uploads/{upload['upload_id']}").status_code in {403, 404}


REGISTERED_COLUMNS = (  # Stage 15e-2: bank credits in a table already in Databricks
    "entity_code STRING, line_id BIGINT, credited_on DATE, amount DECIMAL(18,2), currency STRING, payout STRING, "
    "rate DOUBLE"
)


def _credits(source_id: str, table: str) -> dict[str, Any]:
    """A data source of the bank credits in ``table``, a table with ``REGISTERED_COLUMNS``."""
    return {
        "source_id": source_id,
        "landing_table": table,
        "identity_key": ["line_id"],
        "mapping": {
            "entity_id": {"col": "entity_code"},
            "currency": {"col": "currency"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
            "transaction_date": {"col": "credited_on"},
            "value_date": {"col": "credited_on"},
            "reference": {"col": "payout"},
        },
    }


def _reading(alice: User, dave: User, match_set_id: str, credits: dict[str, Any]) -> str:
    """The bank template in US01 under ``match_set_id``, matching tiny's Stripe payouts (side a, a data source of its
    own) with ``credits`` (side b), both active."""
    payouts = SOURCES["stripe_payouts"].model_dump(mode="json") | {"source_id": f"stripe_payo_{match_set_id[-8:]}"}
    for spec in (credits, payouts):
        _activate(alice, dave, "data-sources", spec)
    match_set = BY_ID[TEMPLATE].model_dump(mode="json") | {"match_set_id": match_set_id, "entity_ids": ["US01"]}
    match_set["sources"] = [{"role": "a", "source_id": payouts["source_id"], "scope": None},
                            {"role": "b", "source_id": credits["source_id"], "scope": None}]  # fmt: skip
    _activate(alice, dave, "match-sets", match_set)
    _rates_in_the_lake(alice)  # the generator's tiny data, written once
    return match_set_id


def test_a_registered_table_is_read_by_a_data_source_and_its_match_set_runs_on_the_stack() -> None:
    alice, dave = User("alice"), User("dave")
    suffix = uuid.uuid4().hex[:8]
    table = f"e2e_ext_{suffix}.bank.credits"
    first_version = external_table(table, REGISTERED_COLUMNS, [])
    assert first_version == 0

    assert _post(alice, "/api/v1/matching/tables", {"table_name": table}).status_code == 403  # an author registers none
    made = _post(dave, "/api/v1/matching/tables", {"table_name": table})
    assert made.status_code == 201, made.text
    assert made.json()["column_count"] == 7
    one = alice.http.get(f"/api/v1/matching/tables/{table}").json()
    assert {c["name"]: c["dsl_type"] for c in one["columns"]} == {
        "entity_code": "string", "line_id": "bigint", "credited_on": "date", "amount": "decimal", "currency": "string",
        "payout": "string", "rate": None,
    }  # fmt: skip
    nothing = _post(dave, "/api/v1/matching/tables", {"table_name": f"e2e_ext_{suffix}.bank.nothing"})
    assert nothing.status_code == 404, nothing.text  # no Delta table there

    credits = _credits(f"credits_tb_{suffix}", table)
    ms = _reading(alice, dave, f"t3_tb_{suffix}", credits)
    first = _match(alice, ms)  # the table is empty
    assert first["status"] == "succeeded", first
    items = alice.http.get(f"/api/v1/matching/sets/{ms}/items?entity_id=US01&page_size=500").json()["items"]
    assert not [i for i in items if i["data_source_id"] == credits["source_id"]]
    payout = next(i for i in sorted(items, key=lambda i: i["item_id"]) if i["reference_2"] and i["currency"] == "USD")

    amount = float(Decimal(payout["amount_minor"]).scaleb(-2))  # USD's two decimals, sent as a JSON number
    row = {"entity_code": "US01", "line_id": 1, "credited_on": payout["value_date"], "amount": amount,
           "currency": "USD", "payout": payout["reference_2"], "rate": 1.0}  # fmt: skip
    assert external_table(table, REGISTERED_COLUMNS, [row]) == 1
    second = _match(alice, ms)
    assert second["status"] == "succeeded", second
    items = alice.http.get(f"/api/v1/matching/sets/{ms}/items?entity_id=US01&page_size=500").json()["items"]
    [credit] = [i for i in items if i["data_source_id"] == credits["source_id"]]
    assert (credit["status"], credit["amount_minor"], credit["reference"]) == (
        "matched", payout["amount_minor"], payout["reference_2"]
    )  # fmt: skip
    matched = next(i for i in items if i["item_id"] == payout["item_id"])
    assert (matched["status"], matched["group_id"]) == ("matched", credit["group_id"])

    listed = dave.http.get("/api/v1/matching/tables").json()["items"]
    [summary] = [t for t in listed if t["table_name"] == table]
    busy = _post(dave, f"/api/v1/matching/tables/{table}:remove", None, etag=summary["etag"])
    assert busy.status_code == 409, busy.text  # the data source names it


# Stage 15e-3: a period no other test opens (tiny's payouts are July's), and a credit after its end.
OCTOBER = "2026-10"
LATE = "2026-11-02"
RECON_PROFILES = "/api/v1/reconciliation-profiles"


def _tiny_payouts() -> list[dict[str, Any]]:
    """tiny's USD payouts in US01 as the bank template reads them (side a), the earliest first: the rows the stack's
    lake holds, planned in memory as the first test plans them."""
    rows = generate(11, PROFILES["tiny"], "e2e", tokenizer=Tokenizer(TEST_KEY)).rows
    template = BY_ID[TEMPLATE]
    landing = [SourceRows(SOURCES[b.source_id], rows[SOURCES[b.source_id].landing_table], 0) for b in template.sources]
    at = datetime.now(UTC)
    planned = plan_run(template, "US01", landing, State(), run_id="e2e", at=at, as_of=at.date(), calendars=CALENDARS)
    payouts = [i for i in planned.items if i["role"] == "a" and i["currency"] == "USD"]
    return sorted(payouts, key=lambda i: (i["transaction_date"], i["item_id"]))


def _journaling_ready(alice: User, dave: User) -> None:
    """The sample chart, entities, dimensions, approval matrix and standard journal, active if none of each is."""
    for resource, prefix, config_id in (
        ("accounts", "accounts-sample_chart", None),
        ("entities", "entities-sample_entities", None),
        ("dimensions", "dimensions-sample_dimensions", None),
        ("approval-matrices", "approval-matrices-sample_approval_matrix", None),
        ("journal-templates", "journal-templates-sample_standard_journal", "sample_standard_journal"),
    ):
        if not _active(alice, resource, config_id):
            _make_active(alice, dave, resource, _sample(prefix))


def _profiles_with(alice: User, dave: User, profile: dict[str, Any]) -> None:
    """The active reconciliation profiles (the sample's if none are) with ``profile`` in place of an earlier run's (of
    its id's prefix: ``e2e_ms_``, or 17d-3's ``e2e_day_``), as their next version: one set is active at a time, and
    the browser suite's sample data keeps the one it finds."""
    body = _sample("reconciliation-profiles-sample_reconciliations")
    spec, effective = body["spec"], date.fromisoformat(body["effective_from"])
    for config in alice.http.get(RECON_PROFILES).json()["items"]:
        versions = alice.http.get(f"{RECON_PROFILES}/{config['config_id']}/versions").json()["items"]
        for v in versions:
            if v["status"] == "active":
                url = f"{RECON_PROFILES}/{v['config_id']}/versions/{v['version']}"
                spec = alice.http.get(url).json()["spec"]
                effective = date.fromisoformat(v["effective_from"]) + timedelta(days=1)  # a new version starts later
    prefix = profile["profile_id"].rsplit("_", 1)[0] + "_"
    spec["profiles"] = [p for p in spec["profiles"] if not p["profile_id"].startswith(prefix)] + [profile]
    _make_active(alice, dave, "reconciliation-profiles", {"effective_from": effective.isoformat(), "spec": spec})


def _picked(items: Mapping[str, Mapping[str, Any]], *ids: str) -> list[dict[str, Any]]:
    return [{"item_id": i, "item_version": items[i]["item_version"]} for i in ids]


def _links(user: User, match_set_id: str, item_id: str) -> list[tuple[str, bool, str | None]]:
    found = user.http.get(f"/api/v1/matching/sets/{match_set_id}/items/{item_id}/links?entity_id=US01")
    assert found.status_code == 200, found.text
    return [(link["kind"], link["live"], link["profile_id"]) for link in found.json()["items"]]


def _late_credit(alice: User, dave: User, suffix: str) -> tuple[str, list[dict[str, Any]], list[str]]:
    """The bank template reading a registered table that holds one credit for tiny's first payout, two months late:
    its first run. The match set's id, tiny's three payouts and their item ids, in that order."""
    payouts = _tiny_payouts()
    amount = float(Decimal(payouts[0]["amount_minor"]).scaleb(-2))  # USD's two decimals, sent as a JSON number
    late = {"entity_code": "US01", "line_id": 1, "credited_on": LATE, "amount": amount, "currency": "USD",
            "payout": payouts[0]["reference_2"], "rate": 1.0}  # fmt: skip
    table = f"e2e_rc_{suffix}.bank.credits"
    external_table(table, REGISTERED_COLUMNS, [late])
    registered = _post(dave, "/api/v1/matching/tables", {"table_name": table})
    assert registered.status_code == 201, registered.text
    ms = _reading(alice, dave, f"t3_rc_{suffix}", _credits(f"credits_rc_{suffix}", table))
    run = _match(alice, ms)
    assert run["status"] == "succeeded", run
    items = _items(alice, ms)
    by_reference = {i["reference_2"]: i["item_id"] for i in items.values() if i["role"] == "a"}
    ids = [by_reference[p["reference_2"]] for p in payouts]
    assert [items[i]["status"] for i in ids] == ["suggested", "open", "open"]  # the late rule suggests, no more
    return ms, payouts, ids


def _october(alice: User, dave: User, ms: str, profile_id: str) -> str:
    """A reconciliation of the payouts not yet in the bank (a profile of its own, on a free account), generated for
    US01's October with the rest: its URL."""
    _profiles_with(alice, dave, {
        "profile_id": profile_id, "name": "Stripe payouts not yet in the bank", "account": "1120",
        "entities": ["US01"], "frequency": "monthly", "risk": "medium", "preparer": "1001", "reviewer": "1004",
        "approver": None, "auto_certify": None, "supporting": "match_set", "tolerance_minor": {},
        "instructions": "", "matching": {"match_set_id": ms, "side": "a", "negate": False},
    })  # fmt: skip
    if dave.http.get(f"/api/v1/periods/US01/{OCTOBER}").status_code == 404:
        assert _post(dave, "/api/v1/periods", {"entity_id": "US01", "period": OCTOBER}).status_code == 201
    made = _post(dave, "/api/v1/reconciliations", {"entity_id": "US01", "period": OCTOBER})
    assert made.status_code == 201, made.text
    assert profile_id in made.json()["generated"]
    return f"/api/v1/reconciliations/US01/{OCTOBER}/{profile_id}"


def _refreshed(alice: User, one: str) -> dict[str, Any]:
    r = _post(alice, f"{one}:refresh")
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


def _listed(alice: User, one: str, section: str) -> list[str]:
    r = alice.http.get(f"{one}/matching-items?section={section}")
    assert r.status_code == 200, r.text
    return [i["item_id"] for i in r.json()["items"]]


def _confirmed(alice: User, ms: str) -> dict[str, Any]:
    """The match set's one suggestion confirmed by alice, and the command once its run applied it."""
    [pending] = alice.http.get(f"/api/v1/matching/sets/{ms}/groups?entity_id=US01&status=pending").json()["items"]
    members = alice.http.get(f"/api/v1/matching/sets/{ms}/members?entity_id=US01&group_id={pending['group_id']}")
    pair = [{"item_id": m["item_id"], "item_version": m["item_version"]} for m in members.json()["items"]]
    command = _command(alice, ms, {"kind": "confirm", "group_id": pending["group_id"], "items": pair})
    return _applied(alice, command["command_id"])


def test_a_reconciliation_counts_a_match_sets_items_open_at_its_end() -> None:
    alice, carol, dave = User("alice"), User("carol"), User("dave")
    suffix = uuid.uuid4().hex[:8]
    _journaling_ready(alice, dave)
    ms, payouts, (p1, p2, p3) = _late_credit(alice, dave, suffix)
    first_run = alice.http.get(f"/api/v1/matching/runs?entity_id=US01&match_set_id={ms}").json()["items"][0]
    profile_id = f"e2e_ms_{suffix}"
    one = _october(alice, dave, ms, profile_id)
    total = sum(int(p["amount_minor"]) for p in payouts)

    before = _refreshed(alice, one)
    assert (before["supporting_source"], before["supporting_minor"]) == ("match_set", total)
    read = before["matching_read"]
    assert (read["period_end"], read["open_items"], read["cleared_items"]) == ("2026-10-31", 3, 0)
    assert read["latest_run_id"] == first_run["run_id"]
    assert (_listed(alice, one, "open"), _listed(alice, one, "cleared")) == ([p1, p2, p3], [])
    assert carol.http.get(f"{one}/matching-items?section=open").status_code in {403, 404}

    # alice confirms the suggestion; its run matches the first payout in November, after October's end.
    confirmed = _confirmed(alice, ms)
    items = _items(alice, ms)
    assert (items[p1]["status"], items[p1]["cleared_on"]) == ("matched", LATE)
    after = _refreshed(alice, one)
    assert after["supporting_minor"] == total  # October still counts the payout: it cleared after the period's end
    read = after["matching_read"]
    assert (read["open_items"], read["cleared_items"], read["latest_run_id"]) == (2, 1, confirmed["run_id"])
    assert (_listed(alice, one, "open"), _listed(alice, one, "cleared")) == ([p2, p3], [p1])

    # Picked payouts handed on: not to the reconciliation that counts them, a timing item on October's cash one.
    to_recon = f"/api/v1/matching/sets/{ms}/to-reconciliation"
    timing = {"entity_id": "US01", "period": OCTOBER, "profile_id": "cash_operating", "kind": "timing",
              "description": "A Stripe payout not yet in the bank at the month's end",
              "expected_clear_on": "2026-11-05", "items": _picked(items, p3)}  # fmt: skip
    counted = _post(alice, to_recon, timing | {"profile_id": profile_id})
    assert counted.status_code == 422, counted.text
    handed = _post(alice, to_recon, timing)
    assert handed.status_code == 201, handed.text
    assert (handed.json()["items"], handed.json()["amount_minor"]) == (1, int(payouts[2]["amount_minor"]))
    assert _post(alice, to_recon, timing).status_code == 409  # handed on already
    assert _links(alice, ms, p3) == [("reconciliation", True, "cash_operating")]
    assert carol.http.get(f"/api/v1/matching/sets/{ms}/items/{p3}/links?entity_id=US01").status_code in {403, 404}

    # Another to a draft journal: a payout Stripe returned, parked in suspense; cancelled, it lets the payout go.
    journal = _post(alice, f"/api/v1/matching/sets/{ms}/to-journal", {
        "entity_id": "US01", "template_id": "sample_standard_journal", "accounting_date": f"{OCTOBER}-30",
        "description": "A payout Stripe returned, in suspense until it is paid again", "account": "9999",
        "offset_account": "1120", "offset_dimensions": {"psp": "stripe"}, "items": _picked(items, p2),
    })  # fmt: skip
    assert journal.status_code == 201, journal.text
    drafted = journal.json()
    assert (drafted["status"], drafted["source"]) == ("draft", "matching")
    amount = int(payouts[1]["amount_minor"])
    lines = [(ln["account"], ln["side"], ln["amount_minor"]) for ln in drafted["lines"]]
    assert lines == [("9999", "DR", amount), ("1120", "CR", amount)]
    assert _links(alice, ms, p2) == [("journal", True, None)]
    url = f"/api/v1/journals/{drafted['journal_id']}"
    cancelled = _post(alice, f"{url}:cancel", etag=alice.http.get(url).headers["ETag"])
    assert cancelled.status_code == 200, cancelled.text
    assert _links(alice, ms, p2) == [("journal", False, None)]


def test_a_daily_reconciliations_days_are_read_on_spark() -> None:
    """Stage 17d-3: a daily reconciliation of the payouts not yet in the bank (a profile of its own, on a free account)
    has a day for each of October's business days on US01's calendar in the lake. A refresh reads each day's GL
    balance from the ledger's detail and the payouts open at each day's end, through Spark Connect; the month waits for
    its days, and a day is explained by its preparer."""
    alice, dave = User("alice"), User("dave")
    suffix = uuid.uuid4().hex[:8]
    _journaling_ready(alice, dave)
    ms, payouts, _ = _late_credit(alice, dave, f"d{suffix}")
    profile_id = f"e2e_day_{suffix}"
    _profiles_with(alice, dave, {
        "profile_id": profile_id, "name": "Stripe payouts not yet in the bank, each business day", "account": "1130",
        "entities": ["US01"], "frequency": "daily", "risk": "medium", "preparer": "1001", "reviewer": "1004",
        "approver": None, "auto_certify": "matched", "stale_after_days": 3650, "supporting": "match_set",
        "tolerance_minor": {}, "instructions": "", "matching": {"match_set_id": ms, "side": "a", "negate": False},
    })  # fmt: skip
    if dave.http.get(f"/api/v1/periods/US01/{OCTOBER}").status_code == 404:
        assert _post(dave, "/api/v1/periods", {"entity_id": "US01", "period": OCTOBER}).status_code == 201
    made = _post(dave, "/api/v1/reconciliations", {"entity_id": "US01", "period": OCTOBER})
    assert made.status_code == 201, made.text
    assert profile_id in made.json()["generated"]
    one = f"/api/v1/reconciliations/US01/{OCTOBER}/{profile_id}"

    month = _refreshed(alice, one)
    found = alice.http.get(one).json()
    days = found["days"]
    weekdays = [d for d in range(1, 32) if date(2026, 10, d).weekday() < 5]
    assert 20 <= len(days) <= len(weekdays) == 22  # October's weekdays, less US_FED's holidays in it
    assert all(date.fromisoformat(d["day"]).weekday() < 5 for d in days)
    assert (found["calendar_code"], found["days_total"]) == ("US_FED", len(days))
    refreshed = [e for e in found["history"] if e["action"] == "refresh"][-1]["detail"]["days"]
    assert refreshed["gl"] == "read", refreshed  # the ledger's detail ties to its GL for 1130
    assert all(d["gl_minor"] is not None and d["reached"] for d in days)
    if month["activity_minor"] == 0:  # nothing dated in October: every day's balance is the month's
        assert {d["gl_minor"] for d in days} == {month["gl_minor"]}
    total = sum(int(p["amount_minor"]) for p in payouts)
    assert {d["supporting_minor"] for d in days} == {total}  # tiny's payouts are July's, open all October
    assert {d["matching_read"]["open_items"] for d in days} == {3}
    assert month["days_open"] == sum(1 for d in days if d["status"] == "open")
    first = days[0]
    if first["status"] == "open":  # unless the GL holds exactly the payouts, the day differs, and is explained
        assert _post(alice, f"{one}:prepare").status_code == 409  # the month waits for its days
        explained = _post(alice, f"{one}/days/{first['day']}:explain", {"explanation": "Payouts in transit."})
        assert explained.status_code == 200, explained.text
        assert explained.json()["days_open"] == month["days_open"] - 1
