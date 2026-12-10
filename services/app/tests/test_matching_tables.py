"""Tables already in Databricks, registered as data sources' inputs, in the control plane (Gate 15e-2).

- **Registering** reads the table's columns from the workspace first: a table the app can't read is a 404, a name
  that isn't one (or one in the install's own catalog) a 422, as is a table with no column the DSL reads. Only a
  platform administrator registers, refreshes or removes; anyone who reads configuration lists them. Each step is
  audited, and changes need the ETag.
- **A data source naming a registered table** is checked against its registered columns, and one naming a table that
  isn't registered is refused. The list carries each table's column count; one table is read by name with its
  columns, each with the rule language's type where the rules read it. The builders' catalog stays the contracts'.
- **A run's snapshot** carries the registered columns of the tables its data sources read.
- **Removing** is refused while a data source version names the table.
"""

from __future__ import annotations

from typing import Any

import pytest
from apptestkit import assign
from fastapi.testclient import TestClient
from journalkit import activate, h, set_up
from sqlalchemy import Engine, text
from test_matching_review import _events

from close_app.context import AppContext
from close_app.errors import Problem
from close_app.matching import runs, tables
from close_contracts.config.data_source import DataSource
from close_contracts.config.envelope import ConfigKind
from close_contracts.default_sources import BY_ID as SOURCES
from close_contracts.resolver import ResolverError
from close_contracts.templates import BY_ID
from close_platform.query.tables import TableColumn

pytestmark = [pytest.mark.pg]
TABLES = "/api/v1/matching/tables"
ADMIN, AUTHOR, READER = "tables-admin", "tables-author", "tables-reader"
TABLE = "finance.bank.statement_lines"
COLUMNS = [
    TableColumn("entity_code", "string", False),
    TableColumn("line_id", "bigint", False),
    TableColumn("credited_on", "date", False),
    TableColumn("amount", "decimal(18,2)", False),
    TableColumn("currency", "string", False),
    TableColumn("payout", "string", True),
    TableColumn("rate", "double", True),
]
SOURCE: dict[str, Any] = {
    "source_id": "bank_feed",
    "landing_table": TABLE,
    "identity_key": ["line_id"],
    "mapping": {
        "entity_id": {"col": "entity_code"},
        "currency": {"col": "currency"},
        "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
        "transaction_date": {"col": "credited_on"},
        "reference": {"col": "payout"},
    },
    "incremental": {"mode": "column", "column": "credited_on", "lookback_days": 3},
}


class FakeTables:
    """The workspace as the column lookup sees it: the tables it reads, by name."""

    def __init__(self) -> None:
        self.found: dict[str, list[TableColumn]] = {TABLE: list(COLUMNS), "finance.bank.rates": [COLUMNS[-1]]}

    def columns(self, name: str) -> list[TableColumn] | None:
        if name.startswith("close_test."):
            raise ResolverError(f"{name} is in the install's own catalog: the platform's tables are no data source")
        return self.found.get(name)


@pytest.fixture
def workspace(engine: Engine, ctx: AppContext) -> FakeTables:
    set_up(engine)
    assign(engine, ADMIN, "platform_admin", "GLOBAL")
    assign(engine, AUTHOR, "config_author", "GLOBAL")
    assign(engine, READER, "auditor", "US01")
    fake = FakeTables()
    ctx.tables = fake
    return fake


def register(client: TestClient, name: str = TABLE, user: str = ADMIN) -> Any:
    return client.post(TABLES, json={"table_name": name}, headers=h(user))


def test_an_administrator_registers_a_table_the_app_reads_and_only_that(
    client: TestClient, engine: Engine, workspace: FakeTables
) -> None:
    made = register(client)
    assert made.status_code == 201, made.text
    table = made.json()
    assert (table["table_name"], table["registered_by"], table["column_count"]) == (TABLE, ADMIN, len(COLUMNS))
    assert table["etag"].startswith('"1.')
    assert [c["name"] for c in table["columns"]][:2] == ["entity_code", "line_id"]
    assert register(client).status_code == 409  # registered already
    assert register(client, "finance.bank.nothing").status_code == 404  # no table the app reads
    assert register(client, "close_test.match.items").status_code == 422  # the install's own
    assert register(client, "finance.bank.rates").status_code == 422  # no column the DSL reads (a double)
    assert client.post(TABLES, json={"table_name": "finance.bank"}, headers=h(ADMIN)).status_code == 422
    assert register(client, user=AUTHOR).status_code == 403  # a configuration author registers nothing
    [listed] = client.get(TABLES, headers=h(READER)).json()["items"]
    assert (listed["table_name"], listed["column_count"], listed["etag"]) == (TABLE, len(COLUMNS), table["etag"])
    assert "columns" not in listed  # the list carries counts; a table's columns are read by name
    assert _events(engine, tables.target(TABLE)) == [(ADMIN, "matching.table.register")]

    one = client.get(f"{TABLES}/{TABLE}", headers=h(READER))
    assert (one.status_code, one.headers["ETag"]) == (200, table["etag"])
    types = {c["name"]: (c["type"], c["dsl_type"]) for c in one.json()["columns"]}
    assert (types["amount"], types["rate"]) == (("decimal(18,2)", "decimal"), ("double", None))  # floating: unread
    assert client.get(f"{TABLES}/finance.bank.nothing", headers=h(READER)).status_code == 404
    assert client.get(f"{TABLES}/finance.bank", headers=h(READER)).status_code == 422
    catalog = client.get("/api/v1/matching/catalog", headers=h(AUTHOR)).json()
    assert all(t["table"].startswith("landing.") for t in catalog["landing_tables"])  # the contracts' own


def test_a_data_source_reading_a_registered_table_is_checked_against_its_columns(
    client: TestClient, engine: Engine, workspace: FakeTables
) -> None:
    body = {"effective_from": "2026-10-01", "spec": SOURCE}
    unknown = client.post("/api/v1/data-sources", json=body, headers=h(AUTHOR))
    assert unknown.status_code == 422  # not registered yet
    assert "is not registered" in unknown.text
    assert register(client).status_code == 201
    made = client.post("/api/v1/data-sources", json=body, headers=h(AUTHOR))
    assert made.status_code == 201, made.text
    wrong = SOURCE | {"mapping": SOURCE["mapping"] | {"transaction_date": {"col": "amount"}}}
    refused = client.post(
        "/api/v1/data-sources", json={"effective_from": "2026-10-01", "spec": wrong | {"source_id": "bank_two"}},
        headers=h(AUTHOR),
    )  # fmt: skip
    assert refused.status_code == 422  # a date from an amount, as the registered columns type it

    current = client.get(f"{TABLES}", headers=h(ADMIN)).json()["items"][0]
    busy = client.post(f"{TABLES}/{TABLE}:remove", headers=h(ADMIN, current["etag"]))
    assert busy.status_code == 409  # bank_feed's draft names it
    assert "bank_feed v1" in busy.text


def test_refreshing_reads_the_columns_again_and_removing_needs_the_etag(
    client: TestClient, engine: Engine, workspace: FakeTables
) -> None:
    first = register(client).json()
    workspace.found[TABLE] = [*COLUMNS[:5], TableColumn("memo", "string", True)]  # payout and rate gone, memo new
    assert client.post(f"{TABLES}/{TABLE}:refresh", headers=h(ADMIN)).status_code == 428  # no ETag
    refreshed = client.post(f"{TABLES}/{TABLE}:refresh", headers=h(ADMIN, first["etag"]))
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["refreshed_by"] == ADMIN
    assert refreshed.json()["etag"].startswith('"2.')
    assert "memo" in {c["name"] for c in refreshed.json()["columns"]}
    assert client.post(f"{TABLES}/{TABLE}:remove", headers=h(ADMIN, first["etag"])).status_code == 412  # stale
    removed = client.post(f"{TABLES}/{TABLE}:remove", headers=h(ADMIN, refreshed.json()["etag"]))
    assert removed.json() == {"table_name": TABLE, "removed": True}
    assert client.get(TABLES, headers=h(ADMIN)).json()["items"] == []
    again = register(client).json()  # registered anew: its first version, under a new ETag
    assert again["etag"].startswith('"1.')
    assert again["etag"] != first["etag"]
    assert client.post(f"{TABLES}/{TABLE}:remove", headers=h(ADMIN, first["etag"])).status_code == 412
    with engine.connect() as conn:
        payload = conn.execute(
            text("SELECT payload FROM audit_events WHERE action = 'matching.table.refresh'")
        ).scalar_one()
    assert (payload["added"], payload["removed"]) == (["memo"], ["payout", "rate"])
    assert [a for _, a in _events(engine, tables.target(TABLE))] == [
        "matching.table.register", "matching.table.refresh", "matching.table.remove", "matching.table.register",
    ]  # fmt: skip


def test_a_runs_snapshot_carries_the_registered_columns_of_the_tables_it_reads(
    client: TestClient, engine: Engine, workspace: FakeTables
) -> None:
    assert register(client).status_code == 201
    activate(engine, ConfigKind.DATA_SOURCE, "bank_feed", DataSource.model_validate(SOURCE))
    template = BY_ID["t3_stripe_bank_bai2_us01"]
    sources = tuple(b.model_copy(update={"source_id": "bank_feed", "scope": None}) if b.role.value == "b" else b
                    for b in template.sources)  # fmt: skip
    activate(engine, ConfigKind.MATCH_SET, "t3_bank_feed",
             template.model_copy(update={"match_set_id": "t3_bank_feed", "sources": sources}))  # fmt: skip
    activate(engine, ConfigKind.DATA_SOURCE, "stripe_payouts", SOURCES["stripe_payouts"])
    with engine.begin() as tx:
        snapshot = runs.snapshot_for(tx, "t3_bank_feed", "US01")
        assert [c["name"] for c in snapshot["tables"][TABLE]][:2] == ["entity_code", "line_id"]
        with pytest.raises(Problem) as missing:
            tables.snapshot_columns(tx, [{"landing_table": "finance.bank.unregistered"}])
        assert missing.value.status == 409
