"""Sample journals on the local stack, for developing and demonstrating the UI (Stage 9a).

    uv run python tools/ui_sample_data.py [--base http://127.0.0.1:8088]

Through devproxy, as the dev users: activates the SAMPLE chart, entities, approval matrix, three journal templates,
close checklist and flux rules if they aren't active, the bank template's data sources and match set (Stage 15c), and
a recurring journal from November (Stage 9b); opens
2026-09, 2026-11 and 2026-12 for US01, generates September's close checklist (Stage 9b), and adds journals in every
state the UI shows:
drafts, one sent back with a reason, journals waiting at level 1 (dave's inbox) and level 2 (erin's), approved
ones and a cancelled one. alice prepares, dave approves level 1, erin level 2.

It adds nothing once US01 has a cancelled journal in 2026-12, the last thing it makes. The data is sample data
(CLAUDE.md rule 14), like the rest of the stack's.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "docs" / "samples" / "journaling"
CONFIGS = (  # resource, sample file prefix, config id (None: any active version will do)
    ("accounts", "accounts-sample_chart", None),
    ("entities", "entities-sample_entities", None),
    ("approval-matrices", "approval-matrices-sample_approval_matrix", None),
    ("journal-templates", "journal-templates-sample_standard_journal", "sample_standard_journal"),
    ("journal-templates", "journal-templates-sample_accrual", "sample_accrual"),
    ("journal-templates", "journal-templates-sample_reclass", "sample_reclass"),
    ("close-checklists", "close-checklists-sample_month_end_close", None),  # Stage 9b: the close
    ("flux-rules", "flux-rules-sample_flux_rules", None),
    ("reconciliation-profiles", "reconciliation-profiles-sample_reconciliations", None),  # Stage 8c
)
PERIODS = ("2026-11", "2026-12")
# The stack generator's calendar (its tiny profile) runs to 2026-11-04, so September is the latest period whose close
# checklist (due up to five business days into the next month) it can date.
CHECKLIST_PERIOD = "2026-09"


class User:
    def __init__(self, base: str, name: str) -> None:
        self.name = name
        self.http = httpx.Client(base_url=base, timeout=60)
        self.http.get(f"/__dev/login/{name}").raise_for_status()

    def get(self, url: str) -> Any:
        r = self.http.get(url)
        r.raise_for_status()
        return r.json()

    def post(self, url: str, body: Any = None, etag: str | None = None, *, ok: tuple[int, ...] = (200, 201)) -> Any:
        headers = {"Idempotency-Key": f"ui-sample-{uuid.uuid4()}"} | ({"If-Match": etag} if etag else {})
        r = self.http.post(url, json=body, headers=headers)
        if r.status_code not in ok:
            raise SystemExit(f"{self.name}: POST {url} answered {r.status_code}: {r.text}")
        return r.json()


def _sample(prefix: str) -> dict[str, Any]:
    [path] = SAMPLES.glob(f"*-{prefix}.json")
    body: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))["body"]
    return body


def _configs(author: User, approver: User) -> None:
    for resource, prefix, config_id in CONFIGS:
        items = author.get(f"/api/v1/{resource}")["items"]
        if any(i["status"] == "active" and config_id in (None, i["config_id"]) for i in items):
            continue
        v = author.post(f"/api/v1/{resource}", _sample(prefix))
        for verb, who in (("submit", author), ("approve", approver), ("activate", approver)):
            v = who.post(f"/api/v1/{resource}/{v['config_id']}/versions/{v['version']}:{verb}", etag=v["etag"])
        print(f"activated {resource} {v['config_id']}")


MATCH_SET = "t3_stripe_bank_bai2_us01"  # Stage 15c: US01's Stripe payouts against its BAI2 bank credits


def _matching(author: User, approver: User) -> None:
    """The bank template's data sources and its match set, active, for the Transaction Matching screens: from the
    contracts' templates, as the generator's sample data is matched in the template tests."""
    from close_contracts.default_sources import DEFAULT_SOURCES  # a late import: --help needs none of it
    from close_contracts.templates import BY_ID

    match_set = BY_ID[MATCH_SET]
    sources = {s.source_id: s for s in DEFAULT_SOURCES}
    wanted = [("data-sources", sources[b.source_id].model_dump(mode="json")) for b in match_set.sources]
    wanted.append(("match-sets", match_set.model_dump(mode="json")))
    for resource, spec in wanted:
        config_id = spec.get("source_id") or spec["match_set_id"]
        if any(
            i["status"] == "active" and i["config_id"] == config_id for i in author.get(f"/api/v1/{resource}")["items"]
        ):
            continue
        v = author.post(f"/api/v1/{resource}", {"effective_from": "2026-11-01", "spec": spec})
        for verb, who in (("submit", author), ("approve", approver), ("activate", approver)):
            v = who.post(f"/api/v1/{resource}/{v['config_id']}/versions/{v['version']}:{verb}", etag=v["etag"])
        print(f"activated {resource} {v['config_id']}")


# Stage 15e-2: a table "already in Databricks" that the browser suite registers. On the stack it is a Delta table under
# the lake's external/, written by the jobs container, which holds the writer key; its rows are written once.
REGISTERED_SAMPLE = "sample_ext.bank.statement_lines"
REGISTERED_COLUMNS = (
    "entity_code STRING, line_id BIGINT, credited_on DATE, amount DECIMAL(18,2), currency STRING, payout STRING, "
    "rate DOUBLE"
)
REGISTERED_ROWS = [
    {"entity_code": "US01", "line_id": 1, "credited_on": "2026-11-02", "amount": 1250.0, "currency": "USD",
     "payout": "po_sample_0001", "rate": 1.0},
    {"entity_code": "US01", "line_id": 2, "credited_on": "2026-11-03", "amount": 310.5, "currency": "USD",
     "payout": "po_sample_0002", "rate": 1.0},
]  # fmt: skip


def _registered_sample() -> None:
    location = "/".join(("s3a://close-lake/local", "external", *REGISTERED_SAMPLE.split(".")))
    cmd = ["docker", "compose", "exec", "-T", "jobs", "python", "-", location, REGISTERED_COLUMNS,
           json.dumps(REGISTERED_ROWS), "seed"]  # fmt: skip
    with (REPO / "tools" / "stack_external_table.py").open("rb") as script:
        proc = subprocess.run(cmd, cwd=REPO, stdin=script, capture_output=True, check=False, timeout=600)
    if proc.returncode != 0:
        raise SystemExit(f"the sample table {REGISTERED_SAMPLE} was not written:\n{proc.stderr.decode()[-2000:]}")
    print(f"the sample table {REGISTERED_SAMPLE} is in the lake ({proc.stdout.decode().split()[-1]})")


RECURRING = "sample_reserve_top_up"  # Stage 9b: US01's monthly reserve top-up, from November, not auto-approved


def _recurring(author: User, approver: User) -> None:
    """A recurring journal for the UI to show, from November (the browser tests use no other period's journals
    then), made as a draft for alice to submit, not approved without review."""
    if any(
        i["status"] == "active" and i["config_id"] == RECURRING
        for i in author.get("/api/v1/recurring-journals")["items"]
    ):
        return
    body = _sample(f"recurring-journals-{RECURRING}")
    body["spec"] = body["spec"] | {"first_period": "2026-11", "auto_approve": False}
    v = author.post("/api/v1/recurring-journals", body)
    for verb, who in (("submit", author), ("approve", approver), ("activate", approver)):
        v = who.post(f"/api/v1/recurring-journals/{v['config_id']}/versions/{v['version']}:{verb}", etag=v["etag"])
    print(f"activated recurring-journals {v['config_id']}")


def _periods(controller: User) -> None:
    for period in (CHECKLIST_PERIOD, *PERIODS):
        r = controller.http.get(f"/api/v1/periods/US01/{period}")
        if r.status_code == 404:
            controller.post("/api/v1/periods", {"entity_id": "US01", "period": period})
            print(f"opened US01 {period}")


def _checklist(controller: User) -> None:
    """September's close checklist, if it hasn't been generated."""
    period = CHECKLIST_PERIOD
    if controller.http.get(f"/api/v1/close/checklists?entity_id=US01&period={period}").status_code == 404:
        controller.post("/api/v1/close/checklists", {"entity_id": "US01", "period": period})
        print(f"generated US01 {period}'s close checklist")


def _journal(alice: User, template: str, day: str, text: str, lines: list[tuple[str, str, int]], **extra: Any) -> Any:
    body = {
        "entity_id": "US01",
        "template_id": template,
        "accounting_date": day,
        "description": text,
        "lines": [{"account": a, "side": s, "amount_minor": m} | extra.get("line", {}) for a, s, m in lines],
    } | ({"header": extra["header"]} if "header" in extra else {})
    return alice.post("/api/v1/journals", body)


def _move(user: User, j: dict[str, Any], verb: str, body: dict[str, Any] | None = None) -> Any:
    return user.post(f"/api/v1/journals/{j['journal_id']}:{verb}", body, etag=j["etag"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="http://127.0.0.1:8088", help="devproxy's address")
    args = parser.parse_args()
    alice, dave, erin = (User(args.base, n) for n in ("alice", "dave", "erin"))
    _configs(alice, dave)
    _matching(alice, dave)
    _registered_sample()
    _recurring(alice, dave)
    _periods(dave)
    _checklist(dave)
    latest = alice.get(f"/api/v1/journals?entity_id=US01&period={PERIODS[-1]}")["items"]
    if any(j["status"] == "cancelled" for j in latest):
        print(f"US01's sample journals for {PERIODS[-1]} are already there: nothing added")
        return 0

    std, acc, rec = "sample_standard_journal", "sample_accrual", "sample_reclass"
    drafts = [
        _journal(
            alice,
            std,
            "2026-12-04",
            "Payment provider fees for December, accrued",
            [("6030", "DR", 1_250_000), ("2430", "CR", 1_250_000)],
        ),
        _journal(
            alice,
            acc,
            "2026-12-31",
            "Carrier labels used in December, not yet invoiced",
            [("5020", "DR", 8_430_015), ("2410", "CR", 8_430_015)],
            header={"accrual_type": "carrier"},
        ),
        _journal(
            alice,
            rec,
            "2026-12-10",
            "Marketing incentives booked to processing fees",
            [("6010", "DR", 312_500), ("6030", "CR", 312_500)],
            line={"values": {"reason_code": "misposting"}},
        ),
    ]
    pending = [
        _journal(
            alice,
            std,
            "2026-12-08",
            "Chargeback reserve true-up for open disputes",
            [("6040", "DR", 2_000_000), ("2310", "CR", 2_000_000)],
        ),
        _journal(
            alice,
            std,
            "2026-12-09",
            "Dispute fees billed by the payment provider, week 49",
            [("6050", "DR", 640_000), ("2430", "CR", 640_000)],
        ),
        _journal(
            alice,
            acc,
            "2026-11-30",
            "November marketing agency fees accrued",
            [("6010", "DR", 4_500_000), ("2430", "CR", 4_500_000)],
            header={"accrual_type": "marketing"},
        ),
    ]
    approved = [
        _journal(
            alice,
            std,
            "2026-11-14",
            "Bank fee charged twice in November, corrected",
            [("1010", "DR", 1_500_000), ("6030", "CR", 1_500_000)],
        ),
        _journal(
            alice,
            std,
            "2026-11-21",
            "Chargeback provision for week 47",
            [("6040", "DR", 2_750_000), ("2310", "CR", 2_750_000)],
        ),
    ]
    sent_back = _journal(
        alice,
        std,
        "2026-12-07",
        "Carrier rebate for the fourth quarter, estimated",
        [("2420", "DR", 980_000), ("5020", "CR", 980_000)],
    )
    cancelled = _journal(
        alice,
        std,
        "2026-12-02",
        "Carrier rebate entered twice by mistake",
        [("2420", "DR", 980_000), ("5020", "CR", 980_000)],
    )

    for j in pending + approved + [sent_back]:
        j.update(_move(alice, j, "submit"))
    for j in approved + pending[2:]:  # level 1
        if j["status"] == "pending_approval":
            j.update(_move(dave, j, "approve"))
    for j in approved:  # level 2, where the routing asks for it
        if j["status"] == "pending_approval":
            j.update(_move(erin, j, "approve"))
    _move(dave, sent_back, "reject", {"reason": "Attach the carrier's rebate letter and split it by month."})
    _move(alice, cancelled, "cancel")
    print(f"added {len(drafts) + len(pending) + len(approved) + 2} sample journals to US01")
    return 0


if __name__ == "__main__":
    sys.exit(main())
