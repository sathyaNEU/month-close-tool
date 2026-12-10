"""A definition as its builder writes it, run on the stack (Stage 16e-3, ADR-0044).

1. The sample journaling configuration is active and the generator's ``tiny`` data is in the lake, as ``test_16``
   leaves them.
2. alice drafts an automated journal definition in the JSON the definition builder writes: UK01's captured orders,
   one line's account looked up in a sample mapping by a key expression and the other from the chart. dave takes it
   to active.
3. dave journals UK01. The run is reconciled, and the subledger holds the definition's lines: balanced, on the
   mapping's account and the chart's, and none in suspense.
4. The definition is retired again, so the active configuration is the sample's for every other entity's pin.

No other test journals UK01. The stand-in pins an entity to the configuration it was first journaled with, so on a
stack that journaled UK01 before, the test reads the lines that run wrote and journals nothing.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from stacklib import User, compose, wait_until
from test_13_journals import _post
from test_15_fx_journals import _rates_in_the_lake
from test_16_general_ledger import _journaling_configuration, _settled

pytestmark = pytest.mark.stack
DEFINITION_ID = "e2e_uk01_card_memo"
RESOURCE = "/api/v1/auto-journal-definitions"
DEFINITION: dict[str, Any] = {
    "definition_id": DEFINITION_ID,
    "name": "UK01's card payments, as a memo (stack test)",
    "event_types": ["ORDER_CAPTURED"],
    "condition": {"fn": "eq", "args": [{"col": "entity_id"}, {"lit": "UK01", "type": "string"}]},
    "lines": [
        {
            "line_id": "receivable",
            "condition": None,
            "side": "DR",
            "account": {
                "account": None,
                "mapping": "sample_psp_receivable_account",
                "keys": [{"col": "policy_psp_receivable"}],
            },
            "amount": {"col": "amount_card"},
            "dimensions": {"psp": {"col": "attr_psp"}},
            "description": None,
        },
        {
            "line_id": "deposits",
            "condition": None,
            "side": "CR",
            "account": {"account": "2020", "mapping": None, "keys": []},
            "amount": {"col": "amount_card"},
            "dimensions": {},
            "description": {"lit": "stack test memo", "type": "string"},
        },
    ],
}
LINES = """
import json
from pyspark.sql import SparkSession
s = SparkSession.builder.remote("sc://spark-connect:15002").create()
rows = (
    s.read.format("delta").load("s3a://close-lake/local/ledger/subledger_lines")
    .where("entity_id = 'UK01' AND posting_rule_id = '%s'")
    .select("side", "account", "amount_minor", "is_suspense", "description")
    .collect()
)
print("LINES " + json.dumps([r.asDict() for r in rows]))
"""


def _journaled(dave: User) -> bool:
    runs = dave.http.get("/api/v1/journaling/runs", params={"entity_id": "UK01"}).json()["items"]
    return any(r["status"] == "reconciled" for r in runs)


def _to_active(alice: User, dave: User) -> dict[str, Any]:
    """The definition's next version, or its first, from draft to active."""
    body = {"effective_from": "2026-06-01", "spec": DEFINITION}
    exists = alice.http.get(f"{RESOURCE}/{DEFINITION_ID}/versions").status_code == 200
    r = _post(alice, f"{RESOURCE}/{DEFINITION_ID}/versions" if exists else RESOURCE, body)
    assert r.status_code == 201, r.text
    v: dict[str, Any] = r.json()
    for verb, who in (("submit", alice), ("approve", dave), ("activate", dave)):
        r = _post(who, f"{RESOURCE}/{DEFINITION_ID}/versions/{v['version']}:{verb}", etag=v["etag"])
        assert r.status_code == 200, r.text
        v = r.json()
    return v


def _lines() -> list[dict[str, Any]]:
    out = compose("exec", "-T", "app", "python", "-c", LINES % DEFINITION_ID).stdout
    line = next(ln for ln in out.splitlines() if ln.startswith("LINES "))
    found: list[dict[str, Any]] = json.loads(line.removeprefix("LINES "))
    return found


def test_a_definition_built_on_screen_journals_uk01_on_the_stack() -> None:
    alice, dave = User("alice"), User("dave")
    _journaling_configuration(alice, dave)
    _rates_in_the_lake(alice)  # the generator's tiny data, written once
    if not _journaled(dave):
        active = _to_active(alice, dave)
        try:
            started = _post(dave, "/api/v1/journaling/runs", {"entity_id": "UK01"})
            assert started.status_code == 202, started.text
            run_id = started.json()["run_id"]
            run = wait_until(lambda: _settled(dave, run_id), 600, interval=2, what="UK01's journaling run")
            assert run["status"] == "reconciled", run
        finally:  # every other entity's ledger is pinned to the sample configuration
            retire = f"{RESOURCE}/{DEFINITION_ID}/versions/{active['version']}:retire"
            retired = _post(dave, retire, {"effective_to": "2027-01-01"}, active["etag"])
            assert retired.status_code == 200, retired.text
    lines = _lines()
    assert lines, "the definition wrote no lines for UK01"
    assert not any(line["is_suspense"] for line in lines), lines
    debits = [line for line in lines if line["side"] == "DR"]
    credits = [line for line in lines if line["side"] == "CR"]
    assert {line["account"] for line in debits} <= {"1110", "1120"}  # the mapping's accounts
    assert {line["account"] for line in credits} == {"2020"}
    assert {line["description"] for line in credits} == {"stack test memo"}
    assert sum(line["amount_minor"] for line in debits) == sum(line["amount_minor"] for line in credits) > 0
