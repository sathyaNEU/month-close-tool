"""Idempotency and audit on every POST (Gate 4).

- The first call writes its audit events: one per change, and two when an activation retires the active version.
- A replay is byte-identical and writes nothing.
- Concurrent duplicates have one effect.
- A key is scoped to its concrete path.
"""

from __future__ import annotations

import base64
import threading
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from apptestkit import assign, journal_samples
from fastapi.testclient import TestClient
from journalkit import body as journal_body
from sqlalchemy import Engine, text
from test_journal_posting import play_job
from test_route_inventory import READS_BY_POST, operations

from close_app.close import supporting
from close_app.context import AppContext
from close_app.groups import Identity, Memberships
from close_app.journals import tasks as journal_tasks
from close_contracts.config.reconciliation import statement_sha256
from close_contracts.default_sources import BY_ID as SOURCES
from close_contracts.queryable import MATCH_GROUPS, MATCH_ITEMS
from close_contracts.samples.reconciliation import SAMPLE_RECON_PROFILES
from close_contracts.templates import BY_ID as TEMPLATES
from close_platform.compute.base import JobStatus
from close_platform.compute.fake import FakeComputeBackend
from close_platform.outbox import Relay
from close_platform.query.reference import ReferenceBackend
from close_platform.query.tables import TableColumn

pytestmark = pytest.mark.pg

AUTHOR, APPROVER, ADMIN, RUNNER, ERP = "4001", "4002", "4003", "4004", "4005"
OFFICER = "4006"  # Stage 11d: a privacy officer


@pytest.fixture
def people(engine: Engine) -> None:
    for scope in ("US01", "GLOBAL"):
        assign(engine, AUTHOR, "config_author", scope)
        assign(engine, APPROVER, "config_approver", scope)
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assign(engine, RUNNER, "match_preparer", "US01")
    assign(engine, AUTHOR, "journal_preparer", "US01")  # Stage 7: prepares journals...
    assign(engine, APPROVER, "journal_approver_l3", "US01")  # ...another approves them...
    assign(engine, ADMIN, "controller", "US01")  # ...and the controller manages periods and posts
    assign(engine, ERP, "integration_client", "US01")  # Stage 7b: the ERP confirms what was posted
    assign(engine, "1001", "journal_preparer", "US01")  # the sample recurring journal's preparer
    assign(engine, "1004", "controller", "US01")  # Stage 8b: the sample checklist's other preparer and reviewers
    assign(engine, "1005", "controller", "US01")  # close.review, without joining the journal approvers


def _events(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM audit_events")).scalar_one())


class Replayer:
    """Sends each POST twice with one key: the first call writes ``events`` audit events, the second is a pure
    replay that writes none."""

    def __init__(self, client: TestClient, engine: Engine) -> None:
        self.client, self.engine = client, engine
        self.seen: set[tuple[str, str]] = set()

    def post(
        self,
        template: str,
        url: str,
        user: str,
        body: Any = None,
        if_match: str | None = None,
        *,
        writes: int = 1,
        csv: str | None = None,
    ) -> Any:
        headers = {
            "X-Forwarded-User": user,
            "X-Forwarded-Email": f"{user}@x",
            "X-Forwarded-Access-Token": f"token-for-{user}",  # read only once the test gives the app groups (13a)
            "Idempotency-Key": f"k-{uuid.uuid4()}",
        }
        if if_match:
            headers["If-Match"] = if_match
        if csv is not None:
            headers["Content-Type"] = "text/csv"
        before = _events(self.engine)
        send = {"content": csv.encode()} if csv is not None else {"json": body}
        first = self.client.post(url, headers=headers, **send)
        assert first.status_code < 300, (url, first.status_code, first.text)
        events = _events(self.engine)
        assert events - before == writes, f"{url}: wrote {events - before} audit events, expected {writes}"
        again = self.client.post(url, headers=headers, **send)
        assert again.content == first.content, url
        assert again.status_code == first.status_code
        assert again.headers["Idempotent-Replayed"] == "true"
        assert _events(self.engine) == events, f"{url}: the replay had an effect"
        self.seen.add(("POST", template))
        return first.json()


class _OwnGroup:
    """Stage 13a: the identity endpoint as this test plays it: each person is in one group, named after them."""

    def identity(self, token: str) -> Identity:
        user = token.removeprefix("token-for-")
        return Identity(f"{user}@x", frozenset({f"g:{user}"}))


DS, MS = "/api/v1/data-sources", "/api/v1/match-sets"
UPLOAD_SOURCE: dict[str, Any] = {  # Stage 15e-1: a data source of files people upload
    "source_id": "replay_uploads",
    "kind": "upload",
    "landing_table": "landing.matching_uploads",
    "file_columns": [
        {"name": "reference", "header": "Reference", "type": "text", "required": True},
        {"name": "booked_on", "header": "Booked on", "type": "date", "required": True},
        {"name": "amount", "header": "Amount", "type": "amount", "required": True},
    ],
    "identity_key": ["reference"],
    "mapping": {
        "entity_id": {"col": "entity_id"},
        "currency": {"lit": "USD", "type": "string"},
        "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"lit": "USD", "type": "string"}]},
        "transaction_date": {"col": "booked_on"},
    },
}
V = "/{config_id}/versions/{version}"


def _flow(r: Replayer, base: str, config_id: str, spec: dict[str, Any], day: str) -> dict[str, Any]:
    v = r.post(base, base, AUTHOR, {"effective_from": day, "spec": spec})
    for verb, user in (("submit", AUTHOR), ("approve", APPROVER), ("activate", APPROVER)):
        v = r.post(f"{base}{V}:{verb}", f"{base}/{config_id}/versions/{v['version']}:{verb}", user, None, v["etag"])
    return v


def _journaling_body(resource: str, config_id: str) -> dict[str, Any]:
    ids = ("rule_id", "recurring_id", "type_id", "definition_id", "mapping_id", "chart_id", "dimension_set_id",
           "entity_set_id", "matrix_id", "template_id", "checklist_id", "rules_id", "profiles_id")  # fmt: skip
    for res, body in journal_samples():
        spec_id = next((body["spec"][k] for k in ids if k in body["spec"]), "accounting_policy")
        if res == resource and spec_id == config_id:
            return body
    raise KeyError((resource, config_id))


# In activation order: a definition needs the chart, the dimensions, the policy, its mapping and its event type to
# be active; retiring in reverse order retires each user before what it uses.
JOURNALING = [
    (resource, config_id, _journaling_body(resource, config_id))
    for resource, config_id in (
        ("accounts", "sample_chart"),
        ("dimensions", "sample_dimensions"),
        ("programs", "accounting_policy"),
        ("account-mappings", "sample_psp_receivable_account"),
        ("event-types", "sample_order_captured"),
        ("auto-journal-definitions", "sample_order_capture"),
    )
]


def _journaling_flows(r: Replayer, between: Callable[[], None] | None = None) -> None:
    """Activate each journaling configuration in dependency order, run ``between``, then (in reverse) add a version,
    reject it, and retire the first one."""
    active = {}
    for resource, config_id, body in JOURNALING:
        active[resource] = _flow(r, f"/api/v1/{resource}", config_id, body["spec"], body["effective_from"])
    if between is not None:
        between()
    for resource, config_id, body in reversed(JOURNALING):
        base = f"/api/v1/{resource}"
        v2 = r.post(
            f"{base}/{{config_id}}/versions",
            f"{base}/{config_id}/versions",
            AUTHOR,
            body | {"effective_from": "2026-11-01"},
        )
        v2 = r.post(f"{base}{V}:submit", f"{base}/{config_id}/versions/2:submit", AUTHOR, None, v2["etag"])
        r.post(
            f"{base}{V}:reject", f"{base}/{config_id}/versions/2:reject", APPROVER, {"reason": "not yet"}, v2["etag"]
        )
        retire = {"effective_to": "2027-01-01"}
        r.post(f"{base}{V}:retire", f"{base}/{config_id}/versions/1:retire", APPROVER, retire, active[resource]["etag"])


def _versions_and_rejection(r: Replayer, resource: str, config_id: str, body: dict[str, Any], version: int) -> None:
    base = f"/api/v1/{resource}"
    new = r.post(
        f"{base}/{{config_id}}/versions",
        f"{base}/{config_id}/versions",
        AUTHOR,
        body | {"effective_from": "2026-11-01"},
    )
    new = r.post(f"{base}{V}:submit", f"{base}/{config_id}/versions/{version}:submit", AUTHOR, None, new["etag"])
    r.post(
        f"{base}{V}:reject", f"{base}/{config_id}/versions/{version}:reject", APPROVER, {"reason": "later"}, new["etag"]
    )


def _workflow_configs(r: Replayer) -> dict[str, dict[str, Any]]:
    """The Stage 7 kinds. The entity set is retired while nothing uses it yet, and a second version goes live."""
    entities = _journaling_body("entities", "sample_entities")
    base = "/api/v1/entities"
    v1 = _flow(r, base, "sample_entities", entities["spec"], entities["effective_from"])
    retire = {"effective_to": "2026-07-01"}
    r.post(f"{base}{V}:retire", f"{base}/sample_entities/versions/1:retire", APPROVER, retire, v1["etag"])
    v2 = r.post(
        f"{base}/{{config_id}}/versions",
        f"{base}/sample_entities/versions",
        AUTHOR,
        entities | {"effective_from": "2026-07-01"},
    )
    for verb, user in (("submit", AUTHOR), ("approve", APPROVER), ("activate", APPROVER)):
        v2 = r.post(f"{base}{V}:{verb}", f"{base}/sample_entities/versions/2:{verb}", user, None, v2["etag"])
    _versions_and_rejection(r, "entities", "sample_entities", entities, 3)
    active = {}
    for resource, config_id in (
        ("approval-matrices", "sample_approval_matrix"),
        ("journal-templates", "sample_standard_journal"),
        ("recurring-journals", "sample_reserve_top_up"),
    ):
        body = _journaling_body(resource, config_id)
        active[resource] = _flow(r, f"/api/v1/{resource}", config_id, body["spec"], body["effective_from"])
        _versions_and_rejection(r, resource, config_id, body, 2)
    return active


def _journals(r: Replayer, engine: Engine) -> None:
    """Every journal, batch, period, delegation and notification POST."""
    per = "/api/v1/periods"
    r.post(per, per, ADMIN, {"entity_id": "US01", "period": "2026-09"})
    august = r.post(per, per, ADMIN, {"entity_id": "US01", "period": "2026-08"})
    move = per + "/{entity_id}/{period}:{verb}"
    for verb, extra in (("close", None), ("reopen", {"reason": "a late invoice"}), ("close", None), ("lock", None)):
        august = r.post(move.replace("{verb}", verb), f"{per}/US01/2026-08:{verb}", ADMIN, extra, august["etag"])
    j_ = "/api/v1/journals"
    one = "/api/v1/journals/{journal_id}"
    j = r.post(j_, j_, AUTHOR, journal_body())
    url = f"{j_}/{j['journal_id']}"
    pdf = {
        "file_name": "support.pdf",
        "content_type": "application/pdf",
        "content_base64": base64.b64encode(b"%PDF").decode(),
    }
    att = r.post(one + "/attachments", url + "/attachments", AUTHOR, pdf)
    r.post(one + "/attachments/{attachment_id}:remove", f"{url}/attachments/{att['attachment_id']}:remove", AUTHOR)
    link = {"url": "https://contracts.example/carrier-2026", "label": "Carrier contract"}  # Stage 16d-1
    added = r.post(one + "/links", url + "/links", AUTHOR, link)
    r.post(one + "/links/{link_id}:remove", f"{url}/links/{added['link_id']}:remove", AUTHOR)
    r.post(one + "/comments", url + "/comments", APPROVER, {"body": "Which carrier is this for?"})
    for verb, user, extra in (
        ("submit", AUTHOR, None), ("recall", AUTHOR, None), ("submit", AUTHOR, None),
        ("reject", APPROVER, {"reason": "wrong account"}), ("submit", AUTHOR, None), ("approve", APPROVER, None),
    ):  # fmt: skip
        j = r.post(f"{one}:{verb}", f"{url}:{verb}", user, extra, j["etag"])
    back = r.post(one + ":reverse", url + ":reverse", AUTHOR, {"accounting_date": "2026-09-30"})
    r.post(one + ":cancel", f"{j_}/{back['journal_id']}:cancel", AUTHOR, None, back["etag"])
    r.post(one + ":copy", url + ":copy", AUTHOR)  # Stage 16c: a new draft with its content
    csv = (
        "journal_key,template_id,accounting_date,description,account,side,amount\n"
        "J1,sample_standard_journal,2026-09-10,Imported carrier accrual,5020,DR,12.34\n"
        "J1,,,,2410,CR,12.34\n"
    )
    r.post("/api/v1/journal-imports", "/api/v1/journal-imports?entity_id=US01", AUTHOR, csv=csv, writes=2)
    b_ = "/api/v1/journal-batches"
    batch_one = b_ + "/{batch_id}"
    batch = r.post(b_, b_, AUTHOR, {"entity_id": "US01", "description": "September batch"})
    burl = f"{b_}/{batch['batch_id']}"
    member, spare = r.post(j_, j_, AUTHOR, journal_body()), r.post(j_, j_, AUTHOR, journal_body())
    batch = r.post(
        batch_one + "/journals", burl + "/journals", AUTHOR, {"journal_id": member["journal_id"]}, batch["etag"]
    )
    batch = r.post(
        batch_one + "/journals", burl + "/journals", AUTHOR, {"journal_id": spare["journal_id"]}, batch["etag"]
    )
    remove = f"{burl}/journals/{spare['journal_id']}:remove"
    batch = r.post(batch_one + "/journals/{journal_id}:remove", remove, AUTHOR, None, batch["etag"])
    for verb, user, extra in (
        ("submit", AUTHOR, None), ("recall", AUTHOR, None), ("submit", AUTHOR, None),
        ("reject", APPROVER, {"reason": "split it"}), ("submit", AUTHOR, None), ("approve", APPROVER, None),
    ):  # fmt: skip
        batch = r.post(f"{batch_one}:{verb}", f"{burl}:{verb}", user, extra, batch["etag"], writes=2)
    spare_batch = r.post(b_, b_, AUTHOR, {"entity_id": "US01", "description": "Not needed"})
    r.post(f"{batch_one}:cancel", f"{b_}/{spare_batch['batch_id']}:cancel", AUTHOR, None, spare_batch["etag"])
    window = {"delegate": RUNNER, "entity_ids": ["US01"], "starts_on": "2026-01-01", "ends_on": "2027-12-31"}
    d = r.post("/api/v1/delegations", "/api/v1/delegations", APPROVER, window)
    r.post("/api/v1/delegations/{delegation_id}:revoke", f"/api/v1/delegations/{d['delegation_id']}:revoke", APPROVER)
    waiting = r.post(j_, j_, AUTHOR, journal_body())
    waiting = r.post(f"{one}:submit", f"{j_}/{waiting['journal_id']}:submit", AUTHOR, None, waiting["etag"])
    with engine.connect() as conn:
        since = conn.execute(
            text("SELECT level_since FROM journals WHERE journal_id = :id"), {"id": waiting["journal_id"]}
        ).scalar_one()
    assert journal_tasks.run_reminders(engine, as_of=since + timedelta(hours=25)) == 1  # to the one approver
    with engine.connect() as conn:
        note = conn.execute(
            text("SELECT notification_id FROM notifications WHERE user_id = :u AND kind = 'reminder'"), {"u": APPROVER}
        ).scalar_one()
    r.post("/api/v1/notifications/{notification_id}:read", f"/api/v1/notifications/{note}:read", APPROVER)


def _posting(r: Replayer, ctx: AppContext, fake: FakeComputeBackend, lake: ReferenceBackend) -> None:
    """Stage 7b: a posting run over the approved journals, its job played, a file extract of them (16c-2), then the
    ERP write-back."""
    run = r.post("/api/v1/posting/runs", "/api/v1/posting/runs", ADMIN, {"entity_id": "US01"})
    assert run["journal_count"] >= 1
    relay = Relay(ctx.engine, ctx.coordinator.handlers(), instance_id="idempotency-relay")
    play_job(ctx.engine, relay, ctx, fake, lake, run["run_id"])
    xt = "/api/v1/journal-extracts"  # Stage 16c-2: a file extract of what the GL took, before the ERP answers
    assert r.post(xt, xt, ADMIN, {"entity_id": "US01", "period": "2026-09"})["journal_count"] >= 1
    with ctx.engine.connect() as conn:
        posted = conn.execute(text("SELECT journal_id FROM journals WHERE status = 'posted' LIMIT 1")).scalar_one()
    entries = {"entries": [{"journal_id": str(posted), "document_id": "ERP-US01-000001"}]}
    assert r.post("/api/v1/posting/status", "/api/v1/posting/status", ERP, entries)["confirmed"][0]["document_id"]


def _ledger(r: Replayer) -> None:
    """Stage 8a: a journaling run (the journaling configuration and entity set are active here) and an ERP extract."""
    run = r.post("/api/v1/journaling/runs", "/api/v1/journaling/runs", ADMIN, {"entity_id": "US01"})
    assert run["status"] == "running"
    extract = r.post(
        "/api/v1/erp/trial-balances",
        "/api/v1/erp/trial-balances?entity_id=US01&period=2026-09",
        ERP,
        csv="account,balance\n1110,1.00\n4010,-1.00\n",
    )
    assert (extract["status"], extract["version"]) == ("accepted", 1)


def _close(r: Replayer, client: TestClient) -> None:
    """Stage 8b: the close configuration, an October checklist taken through every task move, a soft close, and
    September's flux explained and reviewed (its posted journals are in the lake)."""
    active = {}
    for resource, config_id in (("close-checklists", "sample_month_end_close"), ("flux-rules", "sample_flux_rules")):
        body = _journaling_body(resource, config_id)
        active[resource] = _flow(r, f"/api/v1/{resource}", config_id, body["spec"], body["effective_from"])
        _versions_and_rejection(r, resource, config_id, body, 2)
    per = "/api/v1/periods"
    october = r.post(per, per, ADMIN, {"entity_id": "US01", "period": "2026-10"})
    made = r.post(
        "/api/v1/close/checklists", "/api/v1/close/checklists", ADMIN, {"entity_id": "US01", "period": "2026-10"}
    )
    assert len(made["tasks"]) == 10
    template = "/api/v1/close/tasks/{entity_id}/{period}/{task_id}"

    def move(task_id: str, verb: str, user: str, body: Any = None) -> Any:
        return r.post(f"{template}:{verb}", f"/api/v1/close/tasks/US01/2026-10/{task_id}:{verb}", user, body)

    move("shipping_label_cutoff", "prepare", "1001", {"note": "labels cut off"})
    move("shipping_label_cutoff", "review", "1004")
    move("carrier_accrual", "prepare", "1001")
    move("carrier_accrual", "send-back", "1005", {"reason": "attach the label count"})
    checked = move("journals_settled", "check", ADMIN)
    assert (checked["passed"], checked["status"]) == (True, "done")
    move("journals_settled", "reopen", ADMIN, {"reason": "check it again after the accrual"})
    move("seller_payables_review", "reassign", ADMIN, {"reviewer": "1005"})
    soft = per + "/{entity_id}/{period}:soft-close"
    r.post(soft, f"{per}/US01/2026-10:soft-close", ADMIN, None, october["etag"])
    reader = {"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x"}
    lines = client.get("/api/v1/flux?entity_id=US01&period=2026-09", headers=reader).json()["lines"]
    assert lines
    for line in lines:
        why = {"entity_id": "US01", "period": "2026-09", "account": line["account"], "explanation": "posted accruals"}
        r.post("/api/v1/flux/explanations", "/api/v1/flux/explanations", AUTHOR, why)
    r.post("/api/v1/flux/reviews", "/api/v1/flux/reviews", APPROVER, {"entity_id": "US01", "period": "2026-09"})
    for resource, config_id in (("close-checklists", "sample_month_end_close"), ("flux-rules", "sample_flux_rules")):
        base = f"/api/v1/{resource}"
        retire = {"effective_to": "2027-01-01"}
        r.post(f"{base}{V}:retire", f"{base}/{config_id}/versions/1:retire", APPROVER, retire, active[resource]["etag"])


def _reconciliations(r: Replayer, client: TestClient, ctx: AppContext, fake: FakeComputeBackend) -> None:
    """Stage 8c: the sample reconciliation profiles, a supporting-balances run, and October's reconciliations taken
    through every move."""
    base, config_id = "/api/v1/reconciliation-profiles", "sample_reconciliations"
    body = _journaling_body("reconciliation-profiles", config_id)
    body["spec"]["profiles"].append(DAILY)  # Stage 17d-3: a daily bank reconciliation, on an account no other has
    active = _flow(r, base, config_id, body["spec"], body["effective_from"])
    _versions_and_rejection(r, "reconciliation-profiles", config_id, body, 2)
    rc, october = "/api/v1/reconciliations", {"entity_id": "US01", "period": "2026-10"}
    made = r.post(rc, rc, ADMIN, october)
    monthly = ["carrier_accrual", "cash_operating", "daily_payouts", "psp_clearing", "seller_payables", "stored_value",
               "suspense"]  # fmt: skip
    assert sorted(made["generated"]) == monthly  # the quarterly reserve isn't due in October
    refreshed = r.post(f"{rc}:refresh", f"{rc}:refresh", ADMIN, october, writes=2)  # the reads; suspense certified
    assert refreshed["auto_certified"] == ["suspense"]
    one, items = rc + "/{entity_id}/{period}/{profile_id}", rc + "/{entity_id}/{period}/{profile_id}/items"

    def move(profile_id: str, verb: str, user: str, body: Any = None) -> Any:
        return r.post(f"{one}:{verb}", f"{rc}/US01/2026-10/{profile_id}:{verb}", user, body)

    # Stage 8c-2: seller payables' supporting balance is computed: a run reports the GL's own balance for it.
    run = r.post("/api/v1/supporting/runs", "/api/v1/supporting/runs", ADMIN, {"entity_id": "US01"})
    gl = move("seller_payables", "refresh", "1001")["gl_minor"]
    relay = Relay(ctx.engine, ctx.coordinator.handlers(), instance_id="idempotency-relay")
    relay.run_once()
    ext = fake.by_token[next(t for t in fake.by_token if uuid.UUID(run["run_id"]).hex in t)]
    computed = {"period": "2026-10", "source": "seller_payables", "currency": "USD", "balance_minor": gl,
                "components": {"open_minor": -gl}}  # fmt: skip
    result = {"job": "supporting_ref", "fenced": False, "entity_id": "US01", "inputs_digest": "e" * 64,
              "balances": [computed]}  # fmt: skip
    fake.advance(ext, JobStatus.SUCCEEDED, result=result)
    assert ctx.coordinator.poll() == 1
    assert supporting.reconcile(ctx.engine) == 1
    assert move("seller_payables", "refresh", "1001")["supporting_minor"] == gl
    gl_cash = move("cash_operating", "refresh", "1001")["gl_minor"]
    move("cash_operating", "support", "1001", {"supporting_minor": gl_cash, "note": "the bank statement"})
    item = {"kind": "timing", "description": "payout in transit", "amount_minor": 5, "arose_on": "2026-10-30",
            "expected_clear_on": "2026-11-02"}  # fmt: skip
    added = r.post(items, f"{rc}/US01/2026-10/seller_payables/items", "1001", item)
    at = f"{rc}/US01/2026-10/seller_payables/items/{added['item_id']}"
    reader = {"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x"}
    journal_id = client.get("/api/v1/journals?entity_id=US01&limit=1", headers=reader).json()["items"][0]["journal_id"]
    r.post(items + "/{item_id}:link", f"{at}:link", "1001", {"journal_id": journal_id})
    r.post(items + "/{item_id}:remove", f"{at}:remove", "1001")
    _sign_offs(move)
    move("psp_clearing", "reassign", ADMIN, {"approver": APPROVER})
    _schedule(r)
    _handoffs(r)
    _days(r)
    _journal_rule(r)  # before the profiles it reads are retired
    retire = {"effective_to": "2027-01-01"}
    r.post(f"{base}{V}:retire", f"{base}/{config_id}/versions/1:retire", APPROVER, retire, active["etag"])


DAILY = {  # Stage 17d-3
    "profile_id": "daily_payouts", "name": "Payout provider account to its daily statement", "account": "1130",
    "entities": ["US01"], "frequency": "daily", "template": "bank", "risk": "medium", "preparer": "1001",
    "reviewer": "1004",
}  # fmt: skip


def _days(r: Replayer) -> None:
    """Stage 17d-3: the daily bank reconciliation's first day of October explained with its statement's balance, read
    after the day ended by the period's refresh."""
    rc = "/api/v1/reconciliations"
    explained = r.post(
        rc + "/{entity_id}/{period}/{profile_id}/days/{day}:explain",
        f"{rc}/US01/2026-10/daily_payouts/days/2026-10-01:explain",
        "1001",
        {"explanation": "Agrees with the provider's statement.", "supporting_minor": 0},
    )
    assert (explained["days_total"], explained["days_open"]) == (21, 20)  # October on US_FED: Columbus Day out


def _journal_rule(r: Replayer) -> None:
    """Stage 16b: the sample cash-adjustments rule through maker-checker, a run of it queued (16b-2), a second version
    rejected, and the first retired."""
    base, config_id = "/api/v1/journal-rules", "sample_cash_adjustments"
    body = _journaling_body("journal-rules", config_id)
    active = _flow(r, base, config_id, body["spec"], body["effective_from"])
    queued = r.post(
        "/api/v1/journal-rules/{rule_id}/runs",
        f"{base}/{config_id}/runs",
        "1001",
        {"entity_id": "US01", "period": "2026-10"},
    )
    assert (queued["status"], queued["rule_version"]) == ("queued", 1)
    _versions_and_rejection(r, "journal-rules", config_id, body, 2)
    retire = {"effective_to": "2027-01-01"}
    r.post(f"{base}{V}:retire", f"{base}/{config_id}/versions/1:retire", APPROVER, retire, active["etag"])


def _sign_offs(move: Callable[..., Any]) -> None:
    """October's sign-offs: seller payables prepared, reviewed, reopened and sent back; operating cash's checklist
    answered (Stage 17c-2), then prepared, reviewed and approved. Each affirms the sample's statement for its step by
    its SHA-256."""
    statements = SAMPLE_RECON_PROFILES.statements.named()
    affirm = {step: {"affirmed": statement_sha256(text)} for step, text in statements.items()}
    move("seller_payables", "prepare", "1001", affirm["prepare"])
    assert move("seller_payables", "review", "1004", affirm["review"])["status"] == "certified"  # medium risk
    move("seller_payables", "reopen", ADMIN, {"reason": "a late payout"})
    move("seller_payables", "prepare", "1001", affirm["prepare"])
    move("seller_payables", "send-back", "1004", {"reason": "attach the payout report"})
    answers = [{"question_id": q.question_id, "answer": "yes"} for q in SAMPLE_RECON_PROFILES.profiles[0].checklist]
    move("cash_operating", "answer", "1001", {"answers": answers})
    move("cash_operating", "prepare", "1001", affirm["prepare"])
    reviewed = move("cash_operating", "review", "1004", affirm["review"])
    assert reviewed["status"] == "reviewed"  # high risk: its approver certifies
    assert move("cash_operating", "approve", "1005", affirm["approve"])["status"] == "certified"


def _schedule(r: Replayer) -> None:
    """Stage 17b: the carrier accrual's schedule in October: September's labels accrued and settled by their invoice,
    and a line added by mistake and removed. Each move computes the supporting balance again."""
    rc = "/api/v1/reconciliations"
    lines, at = rc + "/{entity_id}/{period}/{profile_id}/schedule", f"{rc}/US01/2026-10/carrier_accrual/schedule"
    labels = {"description": "September's labels", "amount_minor": 2_500, "starts": "2026-09", "expected_by": "2026-10"}
    added = r.post(lines, at, "1001", labels)
    assert added["supporting_minor"] == -2_500  # a liability: a credit balance
    invoiced = {"settled_in": "2026-10", "note": "INV-1"}
    settled = r.post(lines + "/{line_id}:settle", f"{at}/{added['line_id']}:settle", "1001", invoiced)
    assert settled["supporting_minor"] == 0
    wrong = r.post(lines, at, "1001", labels | {"description": "entered twice"})
    removed = r.post(lines + "/{line_id}:remove", f"{at}/{wrong['line_id']}:remove", "1001")
    assert removed["supporting_minor"] == 0
    # Stage 17c-1: a required adjustment's action plan, set and marked done
    one = rc + "/{entity_id}/{period}/{profile_id}"
    base = f"{rc}/US01/2026-10/carrier_accrual"
    credit = {"kind": "adjustment", "description": "a carrier credit not yet booked", "amount_minor": 40,
              "arose_on": "2026-10-28"}  # fmt: skip
    item = r.post(one + "/items", f"{base}/items", "1001", credit)
    plan = {"owner": "1001", "due_on": "2026-11-15", "action": "book the carrier's credit note"}
    planned = r.post(one + "/items/{item_id}/plan", f"{base}/items/{item['item_id']}/plan", "1001", plan)
    booked = {"note": "booked"}
    finished = r.post(one + "/plans/{plan_id}:done", f"{base}/plans/{planned['plan_id']}:done", "1001", booked)
    assert finished["status"] == "open"


def _handoffs(r: Replayer) -> None:
    """Stage 15e-3: two of the matching items _matching_commands put in the lake handed on, one to October's PSP
    clearing reconciliation as a reconciling item, the other to a draft journal (each with the step's own audit event
    and the hand-off's)."""
    base = "/api/v1/matching/sets/{match_set_id}"
    url = "/api/v1/matching/sets/t1_orders_stripe"
    recon = {"entity_id": "US01", "period": "2026-10", "profile_id": "psp_clearing", "kind": "timing",
             "description": "a payout in transit", "expected_clear_on": "2026-11-03",
             "items": [{"item_id": "r-a6", "item_version": 1}]}  # fmt: skip
    made = r.post(f"{base}/to-reconciliation", f"{url}/to-reconciliation", "1001", recon, writes=2)
    assert (made["items"], made["amount_minor"]) == (1, 8)
    journal = {"entity_id": "US01", "template_id": "sample_standard_journal", "accounting_date": "2026-10-30",
               "account": "6030", "offset_account": "2430",
               "items": [{"item_id": "r-a7", "item_version": 1}]}  # fmt: skip
    drafted = r.post(f"{base}/to-journal", f"{url}/to-journal", "1001", journal, writes=2)
    assert (drafted["status"], drafted["source"]) == ("draft", "matching")


def _matching_commands(r: Replayer, lake: ReferenceBackend, run_id: str, ctx: AppContext) -> None:
    """Stage 15b-2: commands on the match set's results while its run is in progress, so each waits for the next
    run: matches by hand (one approved by a controller, one declined), an unmatch, and a release its maker cancels."""
    at = 1_790_000_000_000_000  # microseconds since the epoch

    def item(item_id: str, role: str, amount: int, status: str, group: str | None = None) -> dict[str, Any]:
        return {c.name: None for c in MATCH_ITEMS.columns} | {
            "match_set_id": "t1_orders_stripe", "item_id": item_id, "entity_id": "US01", "data_source_id": "orders",
            "role": role, "item_version": 1, "status": status, "group_id": group, "updated_run_id": "r-replay",
            "updated_at": at, "currency": "USD", "amount_minor": amount, "transaction_date": "2026-10-01",
        }  # fmt: skip

    held = [item(f"r-{side}{n}", side, 1000 if side == "a" or n == 1 else 900, "held")
            for n in (1, 2, 5) for side in ("a", "b")]  # fmt: skip
    lake.load(
        MATCH_ITEMS.key,
        [*held, item("r-a3", "a", 50, "matched", "g-replay"), item("r-b3", "b", 50, "matched", "g-replay"),
         item("r-a4", "a", 7, "held"), item("r-a6", "a", 8, "open"), item("r-a7", "a", 9, "open"),
         item("r-b7", "b", 9, "open")],
    )  # fmt: skip
    lake.load(
        MATCH_GROUPS.key,
        [{"match_set_id": "t1_orders_stripe", "group_id": "g-replay", "entity_id": "US01", "rule_id": "exact",
          "match_type": "automatic", "status": "active", "currency": "USD", "difference_minor": 0, "reason_code": None,
          "item_count": 2, "created_run_id": "r-replay", "created_at": at, "updated_run_id": "r-replay",
          "updated_at": at, "command_id": None}],
    )  # fmt: skip
    commands = "/api/v1/matching/sets/{match_set_id}/commands"
    url = "/api/v1/matching/sets/t1_orders_stripe/commands"

    def command(kind: str, *ids: str, group: str | None = None) -> dict[str, Any]:
        body = {"entity_id": "US01", "kind": kind, "group_id": group,
                "items": [{"item_id": i, "item_version": 1} for i in ids]}  # fmt: skip
        made: dict[str, Any] = r.post(commands, url, RUNNER, body)
        return made

    assert command("manual_match", "r-a1", "r-b1")["status"] == "queued"  # the run in progress has started
    assert command("unmatch", "r-a3", "r-b3", group="g-replay")["status"] == "queued"
    assert command("hold", "r-a6")["status"] == "queued"
    decided = "/api/v1/matching/commands/{command_id}"
    approved = command("manual_match", "r-a2", "r-b2")
    assert (approved["status"], approved["difference_minor"]) == ("awaiting_approval", 100)
    one = f"/api/v1/matching/commands/{approved['command_id']}"
    assert r.post(decided + ":approve", one + ":approve", ADMIN, {"comment": "agreed"})["status"] == "queued"
    declined = command("manual_match", "r-a5", "r-b5")
    other = f"/api/v1/matching/commands/{declined['command_id']}"
    assert r.post(decided + ":decline", other + ":decline", ADMIN, {"comment": "no"})["status"] == "declined"
    released = command("release", "r-a4")
    mine = f"/api/v1/matching/commands/{released['command_id']}"
    assert r.post(decided + ":cancel", mine + ":cancel", RUNNER)["status"] == "cancelled"

    # Stage 15b-3: a comment, and an exception the run found, assigned, looked into, resolved and opened again.
    comments = "/api/v1/matching/sets/{match_set_id}/comments"
    on = {"entity_id": "US01", "item_id": "r-a6", "body": "asked the bank"}
    r.post(comments, "/api/v1/matching/sets/t1_orders_stripe/comments", RUNNER, on)
    exception_id = uuid.uuid4()
    with r.engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO matching_exceptions (exception_id, match_set_id, entity_id, item_id, item_version, role, "
                "currency, amount_minor, transaction_date, found_run_id, last_run_id, status) VALUES (:id, "
                "'t1_orders_stripe', 'US01', 'r-a6', 1, 'a', 'USD', 8, '2026-10-01', :run, :run, 'open')"
            ),
            {"id": exception_id, "run": run_id},
        )
    steps = "/api/v1/matching/exceptions/{exception_id}"
    one = f"/api/v1/matching/exceptions/{exception_id}"
    assert r.post(steps + ":assign", one + ":assign", RUNNER, {"owner": "me"})["owner"] == RUNNER
    assert r.post(steps + ":investigate", one + ":investigate", RUNNER)["status"] == "investigating"
    resolved = r.post(steps + ":resolve", one + ":resolve", RUNNER, {"resolution": "a bank error"})
    assert resolved["status"] == "resolved"
    assert r.post(steps + ":reopen", one + ":reopen", RUNNER)["status"] == "open"

    # Stage 15d: a batch of two holds, made together (two audit events); a view saved, then removed.
    holds = [{"kind": "hold", "items": [{"item_id": i, "item_version": 1}]} for i in ("r-a7", "r-b7")]
    batch = r.post(
        "/api/v1/matching/sets/{match_set_id}/commands:batch",
        "/api/v1/matching/sets/t1_orders_stripe/commands:batch",
        RUNNER,
        {"entity_id": "US01", "commands": holds},
        writes=2,
    )
    assert [c["status"] for c in batch["items"]] == ["queued", "queued"]
    views = "/api/v1/matching/sets/{match_set_id}/views"
    saved = {"entity_id": "US01", "name": "replayed", "spec": {"sides": [{"role": "a"}]}}
    view = r.post(views, "/api/v1/matching/sets/t1_orders_stripe/views", RUNNER, saved)
    removed = f"/api/v1/matching/views/{view['view_id']}:remove"
    assert r.post("/api/v1/matching/views/{view_id}:remove", removed, RUNNER, None, view["etag"])["removed"] is True
    _upload(r)
    _registered_tables(r, ctx)


def _upload(r: Replayer) -> None:
    """Stage 15e-1: a file uploaded to an upload data source: kept with its rows and rejects, its ingest started."""
    _flow(r, DS, UPLOAD_SOURCE["source_id"], UPLOAD_SOURCE, "2026-10-01")
    sent = r.post(
        "/api/v1/matching/uploads",
        f"/api/v1/matching/uploads?data_source_id={UPLOAD_SOURCE['source_id']}&entity_id=US01&file_name=replay.csv",
        RUNNER,
        csv="Reference,Booked on,Amount\nR-1,2026-10-01,12.50\nR-2,,1.00\n",
    )
    assert (sent["rows_accepted"], sent["rows_rejected"], sent["status"]) == (1, 1, "ingesting")


class _Workspace:
    """Stage 15e-2: the workspace's tables as the column lookup sees them."""

    def columns(self, name: str) -> list[TableColumn] | None:
        return [TableColumn("line_id", "bigint", False)] if name.startswith("replay.ext.") else None


def _registered_tables(r: Replayer, ctx: AppContext) -> None:
    """Stage 15e-2: a table registered from the workspace, its columns read again, and removed, each with its ETag."""
    ctx.tables = _Workspace()
    made = r.post("/api/v1/matching/tables", "/api/v1/matching/tables", ADMIN, {"table_name": "replay.ext.lines"})
    one = "/api/v1/matching/tables/replay.ext.lines"
    again = r.post("/api/v1/matching/tables/{table_name}:refresh", f"{one}:refresh", ADMIN, None, made["etag"])
    assert r.post("/api/v1/matching/tables/{table_name}:remove", f"{one}:remove", ADMIN, None, again["etag"])["removed"]


def _retire_workflow(r: Replayer, active: dict[str, dict[str, Any]]) -> None:
    """Users before what they use: the recurring journal, the template, then the matrix."""
    for resource, config_id in (
        ("recurring-journals", "sample_reserve_top_up"),
        ("journal-templates", "sample_standard_journal"),
        ("approval-matrices", "sample_approval_matrix"),
    ):
        base = f"/api/v1/{resource}"
        retire = {"effective_to": "2027-01-01"}
        r.post(f"{base}{V}:retire", f"{base}/{config_id}/versions/1:retire", APPROVER, retire, active[resource]["etag"])


def _erasure(r: Replayer, engine: Engine) -> None:
    """Stage 11d: an erasure; a reveal or a search is a read, never replayed (READS_BY_POST)."""
    assign(engine, OFFICER, "privacy_officer", "GLOBAL")
    erasure = {"tokens": ["pii_" + "1" * 32], "case": "REPLAY-0001"}
    r.post("/api/v1/personal-data/erasures", "/api/v1/personal-data/erasures", OFFICER, erasure)


def _bundle_imported_again(r: Replayer, client: TestClient) -> None:
    """Stage 16a: the active data sources exported, and the bundle imported here again: every item is unchanged, so the
    import's one effect is its audit event."""
    reader = {"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x"}
    bundle = client.get("/api/v1/configuration/export", params={"kind": "data_source"}, headers=reader).json()
    assert bundle["items"]
    imported = r.post(
        "/api/v1/configuration/import", "/api/v1/configuration/import", AUTHOR, {"bundle": bundle, "dry_run": False}
    )
    assert {i["outcome"] for i in imported["items"]} == {"unchanged"}


def test_every_post_replays_byte_identically_without_a_second_effect(
    client: TestClient,
    engine: Engine,
    people: None,
    ctx: AppContext,
    fake: FakeComputeBackend,
    lake: ReferenceBackend,
) -> None:
    r = Replayer(client, engine)
    ms_spec = TEMPLATES["t1_orders_stripe"].model_dump(mode="json") | {
        "entity_ids": ["US01"],
        "manual_match": {"max_difference_minor": 1000, "one_currency": True, "second_person": "with_difference"},
    }
    for source_id in ("orders", "stripe_balance_transactions"):
        _flow(r, DS, source_id, SOURCES[source_id].model_dump(mode="json"), "2026-10-01")
    active = _flow(r, MS, "t1_orders_stripe", ms_spec, "2026-10-01")
    # Stage 15a: a matching run of the match set now active, by a match preparer in US01
    started = r.post(
        "/api/v1/matching/runs",
        "/api/v1/matching/runs",
        RUNNER,
        {"match_set_id": "t1_orders_stripe", "entity_id": "US01"},
    )
    assert (started["status"], started["match_set_version"]) == ("running", 1)
    _matching_commands(r, lake, started["run_id"], ctx)
    for base, config_id, spec in (
        (DS, "orders", SOURCES["orders"].model_dump(mode="json")),
        (MS, "t1_orders_stripe", ms_spec),
    ):
        v2 = r.post(
            f"{base}/{{config_id}}/versions",
            f"{base}/{config_id}/versions",
            AUTHOR,
            {"effective_from": "2026-11-01", "spec": spec},
        )
        v2 = r.post(f"{base}{V}:submit", f"{base}/{config_id}/versions/2:submit", AUTHOR, None, v2["etag"])
        r.post(
            f"{base}{V}:reject", f"{base}/{config_id}/versions/2:reject", APPROVER, {"reason": "not yet"}, v2["etag"]
        )
    retired = client.get(
        f"{MS}/t1_orders_stripe/versions/1", headers={"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x"}
    )
    r.post(
        f"{MS}{V}:retire",
        f"{MS}/t1_orders_stripe/versions/1:retire",
        APPROVER,
        {"effective_to": "2027-01-01"},
        retired.headers["ETag"],
    )
    ds_active = client.get(
        f"{DS}/stripe_balance_transactions/versions/1", headers={"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x"}
    )
    r.post(
        f"{DS}{V}:retire",
        f"{DS}/stripe_balance_transactions/versions/1:retire",
        APPROVER,
        {"effective_to": "2027-01-01"},
        ds_active.headers["ETag"],
    )

    def stage_7() -> None:
        active = _workflow_configs(r)
        _journals(r, engine)
        _posting(r, ctx, fake, lake)
        _close(r, client)  # before _ledger, whose journaling run stays in progress and would hold off the soft close
        _reconciliations(r, client, ctx, fake)  # on _close's soft-closed October, which still takes the close's work
        _ledger(r)
        _retire_workflow(r, active)

    _journaling_flows(r, between=stage_7)
    reader = {"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x"}
    v2 = client.get(f"{DS}/orders/versions/2", headers=reader).json()  # rejected back to draft above
    v2 = r.post(f"{DS}{V}:submit", f"{DS}/orders/versions/2:submit", AUTHOR, None, v2["etag"])
    v2 = r.post(f"{DS}{V}:approve", f"{DS}/orders/versions/2:approve", APPROVER, None, v2["etag"])
    # Activating over the active version 1 retires it: two audit events, the retirement and the activation.
    v2 = r.post(f"{DS}{V}:activate", f"{DS}/orders/versions/2:activate", APPROVER, None, v2["etag"], writes=2)
    assert v2["status"] == "active"
    granted = r.post(
        "/api/v1/role-assignments",
        "/api/v1/role-assignments",
        ADMIN,
        {"user_id": "new", "role": "auditor", "scope": "US01"},
    )
    aid = granted["assignment_id"]
    r.post("/api/v1/role-assignments/{assignment_id}:revoke", f"/api/v1/role-assignments/{aid}:revoke", ADMIN)
    # Stage 13a: the app reads people's groups from here on; a group is granted a role, which the review below keeps.
    ctx.memberships = Memberships(engine, _OwnGroup())
    group_grant = r.post(
        "/api/v1/group-role-assignments",
        "/api/v1/group-role-assignments",
        ADMIN,
        {"group": "Replay Auditors", "role": "auditor", "scope": "US01"},
    )
    # Stage 11a: an access review over US01, every item kept (the admin's own by another controller), then closed.
    review = r.post(
        "/api/v1/access-reviews", "/api/v1/access-reviews", ADMIN, {"scopes": ["US01"], "due_on": "2027-01-31"}
    )
    reviewed = f"/api/v1/access-reviews/{review['review_id']}"
    for item in review["items"]:
        decider = "1004" if item["user_id"] == ADMIN else ADMIN  # nobody decides their own access
        r.post(
            "/api/v1/access-reviews/{review_id}/items/{assignment_id}:decide",
            f"{reviewed}/items/{item['assignment_id']}:decide",
            decider,
            {"decision": "keep"},
        )
    assert [g["group"] for g in review["group_items"]] == ["Replay Auditors"]
    r.post(
        "/api/v1/access-reviews/{review_id}/group-items/{assignment_id}:decide",
        f"{reviewed}/group-items/{group_grant['assignment_id']}:decide",
        ADMIN,
        {"decision": "keep"},
    )
    r.post("/api/v1/access-reviews/{review_id}:close", f"{reviewed}:close", ADMIN)
    r.post(
        "/api/v1/group-role-assignments/{assignment_id}:revoke",
        f"/api/v1/group-role-assignments/{group_grant['assignment_id']}:revoke",
        ADMIN,
    )
    run = r.post("/api/v1/smoke/runs", "/api/v1/smoke/runs", RUNNER, {"rows": 5})
    r.post("/api/v1/smoke/runs/{run_id}:cancel", f"/api/v1/smoke/runs/{run['run_id']}:cancel", RUNNER)
    _erasure(r, engine)
    _bundle_imported_again(r, client)
    assert active["status"] == "active"
    served = {(m, p) for m, p, _ in operations() if m == "POST" and p not in READS_BY_POST}
    assert r.seen == served


def test_concurrent_duplicates_have_one_effect(client: TestClient, engine: Engine, people: None) -> None:
    headers = {"X-Forwarded-User": ADMIN, "X-Forwarded-Email": "a@x", "Idempotency-Key": "concurrent-grant-1"}
    body = {"user_id": "dup", "role": "controller", "scope": "EU01"}
    results: list[Any] = []

    def send() -> None:
        results.append(client.post("/api/v1/role-assignments", json=body, headers=headers))

    threads = [threading.Thread(target=send) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert {r.status_code for r in results} == {201}
    assert len({r.content for r in results}) == 1
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM role_assignments WHERE user_id = 'dup'")).scalar_one() == 1
    assert _events(engine) == 1


def test_a_key_is_bound_to_its_body_and_its_path(client: TestClient, engine: Engine, people: None) -> None:
    headers = {"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x", "Idempotency-Key": "shared-key-1"}
    first = client.post(
        DS, json={"effective_from": "2026-10-01", "spec": SOURCES["orders"].model_dump(mode="json")}, headers=headers
    )
    assert first.status_code == 201
    other_body = {"effective_from": "2026-10-02", "spec": SOURCES["orders"].model_dump(mode="json")}
    assert client.post(DS, json=other_body, headers=headers).status_code == 422
    etag = first.json()["etag"]
    submit = client.post(f"{DS}/orders/versions/1:submit", headers=headers | {"If-Match": etag})
    assert submit.status_code == 200  # the same key on another path is a different request
    assert "Idempotent-Replayed" not in submit.headers


def test_an_edit_writes_one_audit_event(client: TestClient, engine: Engine, people: None) -> None:
    headers = {"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x", "Idempotency-Key": "edit-audit-1"}
    body = {"effective_from": "2026-10-01", "spec": SOURCES["orders"].model_dump(mode="json")}
    created = client.post(DS, json=body, headers=headers).json()
    before = _events(engine)
    edited = client.put(
        f"{DS}/orders/versions/1",
        json=body | {"effective_from": "2026-10-09"},
        headers={"X-Forwarded-User": AUTHOR, "X-Forwarded-Email": "a@x", "If-Match": created["etag"]},
    )
    assert edited.status_code == 200
    assert _events(engine) - before == 1
    with engine.connect() as conn:
        action = conn.execute(text("SELECT action FROM audit_events ORDER BY seq DESC LIMIT 1")).scalar_one()
    assert action == "data_source.edit"
