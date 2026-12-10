"""What the journaling builders offer and pick from (Stage 16e, ADR-0044).

- **The catalog** comes from the contracts: every landing table but matching's uploads, with the identity key a
  lookup names, the event's fields, what a definition reads besides them, the functions, the limits and forms, and the
  period statuses that take automated entries.
- **The setup** is the latest live version of each event type, mapping and definition, and the chart and dimension
  set, up to its bound, with how many there are.
- **Matching's uploads aren't events:** an event type that reads them is refused on save.
- Both need ``config.read`` somewhere.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from apptestkit import assign, described
from fastapi.testclient import TestClient
from journalkit import PREPARER, activate, h, set_up
from sqlalchemy import Engine, text

from close_app import api_models, journaling_catalog
from close_app.matching.catalog import functions
from close_contracts.config.data_source import UPLOADS
from close_contracts.config.envelope import ConfigKind
from close_contracts.config.journal_validate import POLICY_FIELDS
from close_contracts.config.journaling import EventType
from close_contracts.default_sources import IDENTITY_KEYS
from close_contracts.enums import Schema
from close_contracts.samples.journaling import (
    SAMPLE_CHART,
    SAMPLE_DEFINITIONS,
    SAMPLE_DIMENSIONS,
    SAMPLE_EVENT_TYPES,
    SAMPLE_MAPPINGS,
)
from close_contracts.table_schemas import REGISTRY

pytestmark = pytest.mark.pg
CATALOG, SETUP = "/api/v1/journaling/catalog", "/api/v1/journaling/setup"
AUTHOR, NOBODY = "7601", "7699"


@pytest.fixture
def ready(engine: Engine) -> None:
    set_up(engine)  # the chart, the dimensions, and the journal roles (PREPARER prepares in US01)
    for m in SAMPLE_MAPPINGS:
        activate(engine, ConfigKind.ACCOUNT_MAPPING, m.mapping_id, m)
    for e in SAMPLE_EVENT_TYPES:
        activate(engine, ConfigKind.EVENT_TYPE, e.type_id, e)
    for d in SAMPLE_DEFINITIONS:
        activate(engine, ConfigKind.AUTO_JOURNAL_DEFINITION, d.definition_id, d)
    assign(engine, AUTHOR, "config_author", "GLOBAL")


def _version(engine: Engine, kind: ConfigKind, config_id: str, spec: dict[str, Any], version: int, status: str) -> None:
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO config_versions (kind, config_id, version, status, effective_from, spec, content_hash, "
                "entity_ids, authors, created_by) VALUES (:k, :c, :v, :s, '2026-06-01', CAST(:spec AS jsonb), :h, "
                "'{}', '{seed}', 'seed')"
            ),
            {"k": kind.value, "c": config_id, "v": version, "s": status, "spec": json.dumps(spec), "h": "e" * 64},
        )


def test_the_catalog_offers_what_the_contracts_allow(client: TestClient, ready: None) -> None:
    found = client.get(CATALOG, headers=h(PREPARER))
    assert found.status_code == 200, found.text
    catalog = described(api_models.JournalingCatalog, found.json())
    tables = {t["table"]: t for t in catalog["landing_tables"]}
    landing = {t.key for t in REGISTRY if t.schema == Schema.LANDING}
    assert set(tables) == landing - {UPLOADS}  # matching's uploads aren't events
    assert all(t["identity_key"] == list(IDENTITY_KEYS.get(name, ())) for name, t in tables.items())
    assert tables["landing.sellers"]["identity_key"] == ["seller_id"]
    orders = {c["name"]: c["type"] for c in tables["landing.orders"]["columns"]}
    assert (orders["placed_at"], orders["tax_minor"], orders["currency"]) == ("timestamp", "bigint", "string")
    fields = {f["name"]: f for f in catalog["event_fields"]}
    assert {n for n, f in fields.items() if f["required"]} == {"entity_id", "currency", "accounting_date"}
    assert (fields["accounting_date"]["type"], fields["seller_id"]["type"]) == ("date", "string")
    assert (catalog["amount_type"], catalog["attribute_type"]) == ("bigint", "string")
    assert [f["name"] for f in catalog["rule_fields"]] == ["event_type", *POLICY_FIELDS]
    assert catalog["functions"] == functions()  # the same rule language as matching's
    assert catalog["sides"] == ["DR", "CR"]
    limits = catalog["limits"]
    assert (limits["sources"], limits["lookups"], limits["lines_min"], limits["lines_max"]) == (10, 4, 2, 40)
    assert (limits["keys"], limits["rows"], limits["event_types"]) == (6, 5000, 20)
    assert catalog["patterns"]["event_code"] == "^[A-Z][A-Z0-9_]{2,63}$"
    assert catalog["automated_statuses"] == ["open"]
    assert catalog["stopped_statuses"] == ["soft_closed", "closed", "locked"]


def test_the_setup_is_the_latest_live_version_of_each(client: TestClient, ready: None, engine: Engine) -> None:
    fee = next(e for e in SAMPLE_EVENT_TYPES if e.event_type == "PSP_FEE")
    drafted = fee.model_dump(mode="json") | {"description": "Fees, as the next version says"}
    _version(engine, ConfigKind.EVENT_TYPE, fee.type_id, drafted, 2, "draft")
    gone = SAMPLE_MAPPINGS[0].model_dump(mode="json") | {"mapping_id": "zz_retired"}
    _version(engine, ConfigKind.ACCOUNT_MAPPING, "zz_retired", gone, 1, "retired")
    found = client.get(SETUP, headers=h(PREPARER))
    assert found.status_code == 200, found.text
    setup = described(api_models.JournalingSetup, found.json())
    assert setup["event_types_total"] == len(SAMPLE_EVENT_TYPES) == len(setup["event_types"])
    ids = [e["type_id"] for e in setup["event_types"]]
    assert ids == sorted(ids)
    types = {e["event_type"]: e for e in setup["event_types"]}
    assert (types["PSP_FEE"]["version"], types["PSP_FEE"]["status"]) == (2, "draft")
    assert types["PSP_FEE"]["description"] == "Fees, as the next version says"
    assert {f["name"]: f["type"] for f in types["PSP_FEE"]["fields"]} == {
        "entity_id": "string", "currency": "string", "accounting_date": "date", "program": "string",
        "order_id": "string", "seller_id": "string", "amount_fee": "bigint", "attr_psp": "string",
    }  # fmt: skip
    first = fee.sources[0]
    assert types["PSP_FEE"]["sources"][0] == {
        "source_id": first.source_id,
        "landing_table": first.landing_table,
        "accounting_date": fee.model_dump(mode="json")["sources"][0]["mapping"]["accounting_date"],
    }
    mappings = {m["mapping_id"]: m for m in setup["mappings"]}
    assert set(mappings) == {m.mapping_id for m in SAMPLE_MAPPINGS}  # the retired one is gone
    assert setup["mappings_total"] == len(SAMPLE_MAPPINGS)
    sample = SAMPLE_MAPPINGS[0]
    assert mappings[sample.mapping_id] | {"version": 0} == {
        "mapping_id": sample.mapping_id,
        "version": 0,
        "status": "active",
        "description": sample.description,
        "keys": list(sample.keys),
        "rows": len(sample.rows),
        "default_account": sample.default_account,
    }
    definitions = {d["definition_id"]: d for d in setup["definitions"]}
    assert setup["definitions_total"] == len(SAMPLE_DEFINITIONS) == len(definitions)
    for d in SAMPLE_DEFINITIONS:
        shown = definitions[d.definition_id]
        assert (shown["name"], shown["event_types"], shown["lines"]) == (d.name, list(d.event_types), len(d.lines))
        assert shown["mappings"] == sorted({ln.account.mapping for ln in d.lines if ln.account.mapping is not None})
        assert shown["accounts"] == sorted({ln.account.account for ln in d.lines if ln.account.account is not None})
    assert any(d["mappings"] for d in definitions.values())
    assert setup["chart"]["chart_id"] == SAMPLE_CHART.chart_id
    assert setup["dimensions"]["dimension_set_id"] == SAMPLE_DIMENSIONS.dimension_set_id


def test_the_setup_reads_up_to_its_bound(client: TestClient, ready: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(journaling_catalog, "MAX_EACH", 2)
    setup = client.get(SETUP, headers=h(PREPARER)).json()
    assert [e["type_id"] for e in setup["event_types"]] == sorted(e.type_id for e in SAMPLE_EVENT_TYPES)[:2]
    assert setup["event_types_total"] == len(SAMPLE_EVENT_TYPES)
    assert (len(setup["mappings"]), setup["mappings_total"]) == (2, len(SAMPLE_MAPPINGS))
    assert (len(setup["definitions"]), setup["definitions_total"]) == (2, len(SAMPLE_DEFINITIONS))


def test_with_nothing_configured_the_setup_is_empty(client: TestClient, engine: Engine) -> None:
    assign(engine, AUTHOR, "config_author", "GLOBAL")
    setup = described(api_models.JournalingSetup, client.get(SETUP, headers=h(AUTHOR)).json())
    assert setup == {
        "event_types": [], "event_types_total": 0, "mappings": [], "mappings_total": 0, "definitions": [],
        "definitions_total": 0, "chart": None, "dimensions": None,
    }  # fmt: skip


def test_both_need_configuration_read_somewhere(client: TestClient, ready: None) -> None:
    for url in (CATALOG, SETUP):
        assert client.get(url, headers=h(NOBODY)).status_code == 403
        assert client.get(url, headers=h(AUTHOR)).status_code == 200


def test_an_event_type_reading_matching_uploads_is_refused_on_save(client: TestClient, ready: None) -> None:
    spec = SAMPLE_EVENT_TYPES[0].model_dump(mode="json") | {"type_id": "uploaded_rows", "event_type": "UPLOADED"}
    spec["sources"] = [
        {
            "source_id": "uploads",
            "landing_table": UPLOADS,
            "mapping": {
                "entity_id": {"col": "entity_id"},
                "currency": {"lit": "USD", "type": "string"},
                "accounting_date": {"fn": "date_of", "args": [{"col": "uploaded_at"}]},
            },
        }
    ]
    EventType.model_validate(spec)  # the shape is fine: the check is the table's
    refused = client.post("/api/v1/event-types", json={"effective_from": "2026-06-01", "spec": spec}, headers=h(AUTHOR))
    assert refused.status_code == 422, refused.text
    assert [(i["code"], i["path"]) for i in refused.json()["issues"]] == [("not_events", "/sources/0/landing_table")]


def test_a_mapping_naming_an_account_the_chart_lacks_is_refused_on_save(client: TestClient, ready: None) -> None:
    """Stage 16e-2: rows imported into the mapping builder from a file are checked against the chart when saved."""
    spec = SAMPLE_MAPPINGS[0].model_dump(mode="json") | {"mapping_id": "imported_rows"}
    spec["rows"] = [*spec["rows"], {"match": ["x" for _ in spec["keys"]], "account": "6O30"}]  # a letter O
    refused = client.post(
        "/api/v1/account-mappings", json={"effective_from": "2026-06-01", "spec": spec}, headers=h(AUTHOR)
    )
    assert refused.status_code == 422, refused.text
    last = len(spec["rows"]) - 1
    assert [(i["code"], i["path"]) for i in refused.json()["issues"]] == [("unknown_account", f"/rows/{last}/account")]
