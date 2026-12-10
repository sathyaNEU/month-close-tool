"""The read path on the dev workspace's SQL warehouse, held to the reference evaluator (Stage 10c, ADR-0021).

The gate's workspace step runs it (``CLOSE_WORKSPACE_CHECK=1``, with ``DATABRICKS_HOST`` and the deploying user's
token); everywhere else it is skipped. It:

1. writes the read path's test dataset (``querykit.dataset``) to ``<catalog>.ops.read_path_check``, and pins it;
2. runs 300 generated specs on the warehouse as :class:`WarehouseBackend` runs them (the rendered SQL, every value a
   typed parameter), each compared with the reference evaluator over the same rows, as Gate 1b did on plain Spark;
3. compares the warehouse's rate and calendar lookups with the same lookups evaluated over each table read whole;
4. checks what the app may read: the tables it serves, and nothing it may write;
5. holds the engine's tables to the writer check (Stage 11a): every commit in the history they keep was made by the
   identity the jobs run as (``CLOSE_JOBS_IDENTITY``; on the dev workspace, the deploying user), or changed no data;
6. stops the warehouse again if it was stopped.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

import pytest
from databricks.sdk import WorkspaceClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from querykit import ENTITIES, TABLE, dataset, grouped_specs, row_specs

from close_contracts.fx import RateKey, RateKeyError, latest
from close_contracts.query import QuerySpec, Row, Sort
from close_contracts.query_reference import evaluate, sort_key
from close_contracts.resolver import resolver_for
from close_contracts.tables import Tables
from close_platform.query.calendars import EntityCalendar
from close_platform.query.engine import QueryPlan
from close_platform.query.rates import COLUMNS as RATE_COLUMNS
from close_platform.query.sql import render
from close_platform.query.warehouse import (
    READ_TABLES,
    Warehouse,
    WarehouseCalendars,
    WarehouseHistory,
    WarehouseRates,
    history_version,
)
from close_platform.query.writers import JOBS_WHY, WriterCheck, check

pytestmark = [
    pytest.mark.workspace,
    pytest.mark.skipif(os.environ.get("CLOSE_WORKSPACE_CHECK") != "1", reason="the gate's workspace step runs it"),
]
CATALOG: Final = os.environ.get("CLOSE_CATALOG", "close_dev")
APP: Final = os.environ.get("CLOSE_APP_NAME", "close-dev")
CHECK: Final = f"`{CATALOG}`.`ops`.`read_path_check`"
ROWS: Final = dataset()
SPECS: Final = 300
RESOLVER = resolver_for(f"uc://{CATALOG}")
SAFE: Final = re.compile(r"^[A-Za-z0-9]+$")


def literal(value: object) -> str:
    """One of the test dataset's own values as SQL: an integer, or a string of letters and digits (checked)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(int(value))
    if isinstance(value, str) and SAFE.fullmatch(value):
        return f"'{value}'"
    raise ValueError(f"not a test dataset value: {value!r}")


@pytest.fixture(scope="module")
def client() -> WorkspaceClient:
    return WorkspaceClient()


@pytest.fixture(scope="module")
def warehouse(client: WorkspaceClient) -> Iterator[Warehouse]:
    wanted = os.environ.get("CLOSE_SQL_WAREHOUSE_ID")
    found = [w for w in client.warehouses.list() if (w.id == wanted if wanted else w.enable_serverless_compute)]
    if not found or found[0].id is None:
        pytest.fail("no serverless SQL warehouse to check (set CLOSE_SQL_WAREHOUSE_ID)")
    was_running = found[0].state is not None and found[0].state.value == "RUNNING"
    yield Warehouse(client, found[0].id, concurrency=4, timeout_s=50)
    if not was_running:  # compute stays off: the check leaves the warehouse as it found it
        client.warehouses.stop(found[0].id)


@pytest.fixture(scope="module")
def pinned(warehouse: Warehouse) -> int:
    """The test dataset in the catalog, written once per run, and the version every spec reads."""
    columns = ", ".join(f"`{c.name}` {c.type.upper()}{'' if c.nullable else ' NOT NULL'}" for c in TABLE.columns)
    warehouse.rows(f"CREATE OR REPLACE TABLE {CHECK} ({columns})", {})
    values = ", ".join("(" + ", ".join(literal(r[c.name]) for c in TABLE.columns) + ")" for r in ROWS)
    warehouse.rows(f"INSERT INTO {CHECK} VALUES {values}", {})
    return history_version(warehouse, CHECK)


def test_300_generated_specs_return_what_the_reference_evaluator_returns(warehouse: Warehouse, pinned: int) -> None:
    cases: list[tuple[QueryPlan, list[Row]]] = []

    @settings(max_examples=SPECS, deadline=None, derandomize=True, suppress_health_check=[HealthCheck.too_slow])
    @given(
        row_specs(max_limit=40) | grouped_specs(), st.frozensets(st.sampled_from(ENTITIES[:2]), min_size=1), st.data()
    )
    def collect(spec: QuerySpec, entities: frozenset[str], data: st.DataObject) -> None:
        after = (
            None
            if spec.grouped or not data.draw(st.booleans())
            else sort_key(data.draw(st.sampled_from(ROWS)), spec.sort)
        )
        plan = QueryPlan(spec, TABLE, entities, after, pinned, spec.limit + 1)
        expected = evaluate(spec, TABLE, ROWS, entities=entities, after=after, fetch=plan.fetch)
        cases.append((plan, expected))

    collect()
    assert len(cases) >= SPECS

    def run(plan: QueryPlan) -> list[Row]:
        rendered = render(plan, CHECK)  # what WarehouseBackend.fetch sends, on the check's own table
        return warehouse.rows(rendered.text, rendered.params)

    with ThreadPoolExecutor(max_workers=4) as pool:
        got = list(pool.map(run, [plan for plan, _ in cases]))
    mismatches = [(plan.spec, expected, found) for (plan, expected), found in zip(cases, got, strict=True)
                  if found != expected]  # fmt: skip
    assert not mismatches, f"{len(mismatches)} of {len(cases)} differ; the first: {mismatches[0]}"


def test_no_spec_returns_a_row_outside_the_callers_entities(warehouse: Warehouse, pinned: int) -> None:
    spec = QuerySpec(TABLE.key, ("row_id", "entity_id"), sort=(Sort("row_id"),), limit=1000)
    for entities in (frozenset({"US01"}), frozenset({"EU01"}), frozenset({"US01", "EU01"})):
        rendered = render(QueryPlan(spec, TABLE, entities, None, pinned, 1001), CHECK)
        rows = warehouse.rows(rendered.text, rendered.params)
        assert rows
        assert {r["entity_id"] for r in rows} <= entities  # GB01 is in the table, and granted to nobody


def _whole(warehouse: Warehouse, table: Any, columns: tuple[str, ...]) -> tuple[int, list[dict[str, Any]]]:
    identifier = RESOLVER.table(table)
    version = history_version(warehouse, identifier)
    listed = ", ".join(f"`{c}`" for c in columns)
    return version, warehouse.rows(f"SELECT {listed} FROM {identifier} VERSION AS OF {version}", {})


def test_rates_on_the_warehouse_are_the_latest_of_the_table_read_whole(warehouse: Warehouse) -> None:
    version, rows = _whole(warehouse, Tables.REF_FX_RATES, RATE_COLUMNS)
    assert rows, "datagen wrote no rates"
    keys: set[RateKey] = set()
    for r in sorted(rows, key=lambda r: (r["rate_date"], r["from_currency"], r["to_currency"], r["rate_type"])):
        try:
            keys.add(RateKey(r["from_currency"], r["to_currency"], r["rate_date"], r["rate_type"]))
        except RateKeyError:
            continue
        if len(keys) >= 400:
            break
    first = min(r["rate_date"] for r in rows)
    keys |= {RateKey("EUR", "USD", first - timedelta(days=d)) for d in range(1, 51)}  # before the data: no rate
    found = WarehouseRates(warehouse, RESOLVER).rates(keys)
    assert found == latest(rows, keys, version)
    assert len(found) > 0


def test_calendars_on_the_warehouse_are_the_tables_read_whole(warehouse: Warehouse) -> None:
    _, entities = _whole(warehouse, Tables.REF_ENTITIES, ("entity_id", "calendar_code"))
    version, days = _whole(warehouse, Tables.REF_CALENDARS, ("calendar_code", "day", "is_business_day"))
    assert entities, "datagen wrote no entities"
    lookups = WarehouseCalendars(warehouse, RESOLVER)
    checked = 0
    for entity_id in sorted({str(e["entity_id"]) for e in entities}):
        codes = sorted(
            {str(e["calendar_code"]) for e in entities if e["entity_id"] == entity_id and e["calendar_code"]}
        )
        start = min((d["day"] for d in days), default=date(2026, 1, 1))
        end = start + timedelta(days=60)
        expected = None
        if len(codes) == 1:
            expected = EntityCalendar(
                codes[0],
                {d["day"]: bool(d["is_business_day"]) for d in days
                 if d["calendar_code"] == codes[0] and start <= d["day"] <= end},
                version,
            )  # fmt: skip
        assert lookups.calendar(entity_id, start, end) == expected
        checked += 1
    assert checked >= 1


def test_the_app_reads_the_tables_it_serves_and_may_write_none(client: WorkspaceClient) -> None:
    principal = client.apps.get(APP).service_principal_client_id
    assert principal, f"{APP} has no service principal"
    for table in READ_TABLES:
        name = f"{CATALOG}.{table.key}"
        found = client.grants.get_effective("table", name, principal=principal)
        privileges = {
            p.privilege.value for a in found.privilege_assignments or [] for p in a.privileges or [] if p.privilege
        }
        assert "SELECT" in privileges, name
        assert not privileges & {"MODIFY", "ALL_PRIVILEGES", "MANAGE"}, (name, privileges)
    claims = client.grants.get_effective("table", f"{CATALOG}.ops.writer_claims", principal=principal)
    assert not [p for a in claims.privilege_assignments or [] for p in a.privileges or []]  # one it doesn't serve


def counted(found: WriterCheck) -> dict[str, Any]:
    """The check without anyone's identity, for the gate's log: counts, and each exception by table and version."""
    return {
        "passed": found.passed,
        "tables": len(found.tables),
        "commits": sum(len(t.verdicts) for t in found.tables),
        "maintenance": found.summary()["maintenance"],
        "exceptions": [(v.commit.table, v.commit.version, v.commit.operation, v.why) for v in found.exceptions],
        "incomplete": [(t.table, t.reason) for t in found.incomplete],
        "operations": sorted({v.commit.operation for t in found.tables for v in t.verdicts}),
    }


def test_only_the_jobs_identity_wrote_the_engines_tables(client: WorkspaceClient, warehouse: Warehouse) -> None:
    """Stage 11a: the writer check on the warehouse over all the history the engine's tables keep, against the identity
    the jobs run as: the install's service principal, or on the dev workspace the deploying user."""
    identity = os.environ.get("CLOSE_JOBS_IDENTITY") or client.current_user.me().user_name
    assert identity, "no identity to check the engine's commits against"
    now = datetime.now(UTC)
    found = check(WarehouseHistory(warehouse, RESOLVER), since=now - timedelta(days=400), until=now, identity=identity)
    print("CLOSE_WRITER_CHECK " + json.dumps(counted(found), sort_keys=True), flush=True)
    assert found.passed, counted(found)
    assert len(found.tables) == 14
    assert all(t.verdicts for t in found.tables)  # every table was made by the jobs, inside the window
    assert {v.commit.user_name for t in found.tables for v in t.verdicts if v.why == JOBS_WHY} == {identity}


def test_the_vault_reveals_a_landed_token_through_the_warehouse(warehouse: Warehouse) -> None:
    """Stage 11d: a seller's id is a token in the landing data, and the vault, read through the warehouse at its current
    version, turns it back into a value in the row's entity; a search by part of that value finds the token again. The
    log gets counts, never a value."""
    from close_contracts.enums import Schema
    from close_contracts.personal import is_token
    from close_contracts.tables import LogicalTable
    from close_platform.query.warehouse import WarehouseVault

    if os.environ.get("CLOSE_PERSONAL_DATA_CHECK", "1") == "0":
        pytest.skip(
            "an install's checking user reads no personal data (ADR-0027) unless verify is asked to check it "
            "(--check-personal-data, on an install with sample data)"
        )
    orders = RESOLVER.table(LogicalTable(Schema.LANDING, "orders"))
    (row,) = warehouse.rows(f"SELECT `seller_id`, `entity_id` FROM {orders} LIMIT 1", {})  # nosec B608
    seller, entity = str(row["seller_id"]), str(row["entity_id"])
    assert is_token(seller), "the landing data holds a clear seller id"
    vault = WarehouseVault(warehouse, RESOLVER)
    (found,) = vault.reveal(entity, [seller])
    assert found.value
    assert not is_token(found.value)
    assert seller in {r.token for r in vault.search(entity, found.value)}
    assert vault.reveal("GLOBAL", [seller]) == []  # a seller belongs to an entity
    print("CLOSE_VAULT_CHECK " + json.dumps({"revealed": 1, "found_again": True, "column": found.source_column}))


def test_a_registered_tables_columns_come_from_the_information_schema(warehouse: Warehouse, pinned: int) -> None:
    """Stage 15e-2: the column lookup's two statements on the workspace's own information schema. The check's table is
    read as another install would register it (an install's own catalog is never a data source's input), and comes
    back with its columns in order; a table that isn't there has none."""
    from close_contracts.resolver import ResolverError
    from close_platform.query.warehouse import WarehouseTables

    elsewhere = WarehouseTables(warehouse, resolver_for("uc://close_check_elsewhere"))
    found = elsewhere.columns(f"{CATALOG}.ops.read_path_check")
    assert found is not None, "the check's table, a Delta table, has no columns in the information schema"
    assert [(c.name, c.type) for c in found] == [(c.name, c.type.lower()) for c in TABLE.columns]
    assert [c.nullable for c in found] == [c.nullable for c in TABLE.columns]
    assert elsewhere.columns(f"{CATALOG}.ops.no_such_table_here") is None
    with pytest.raises(ResolverError, match="own catalog"):
        WarehouseTables(warehouse, RESOLVER).columns(f"{CATALOG}.ops.read_path_check")
