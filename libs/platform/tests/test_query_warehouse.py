"""The read path on a SQL warehouse (Stage 10c), against a stand-in for the Statement Execution API: what goes to the
warehouse (the rendered SQL with every caller value a typed parameter, a timeout the warehouse enforces) and what
comes back (rows typed by the result's own schema, in chunks). The workspace check holds the real warehouse to the
reference evaluator."""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, cast

import pytest
from databricks.sdk import WorkspaceClient
from databricks.sdk.errors import PermissionDenied, TemporarilyUnavailable
from databricks.sdk.service.sql import (
    ColumnInfo,
    ColumnInfoTypeName,
    Disposition,
    ExecuteStatementRequestOnWaitTimeout,
    Format,
    ResultData,
    ResultManifest,
    ResultSchema,
    ServiceError,
    StatementResponse,
    StatementState,
    StatementStatus,
)
from hypothesis import HealthCheck, given, settings
from querykit import TABLE, grouped_specs, row_specs

from close_contracts.fx import RateKey
from close_contracts.resolver import CatalogTableResolver, ResolverError
from close_contracts.tables import Tables
from close_platform.query.calendars import EntityCalendar
from close_platform.query.engine import (
    QueryBusyError,
    QueryPlan,
    QueryTimeoutError,
    QueryUnavailableError,
    TableMissingError,
)
from close_platform.query.sql import render
from close_platform.query.tables import MAX_COLUMNS, TableColumn
from close_platform.query.vault import MAX_FOUND, Revealed, VaultRequestError
from close_platform.query.warehouse import (
    JOB,
    StatementError,
    Warehouse,
    WarehouseBackend,
    WarehouseCalendars,
    WarehouseHistory,
    WarehouseRates,
    WarehouseTables,
    WarehouseVault,
)
from close_platform.query.writers import Commit

RESOLVER = CatalogTableResolver(catalog="close_dev", evidence_root="/Volumes/close_dev/ops/evidence")
Answer = StatementResponse | Exception | Callable[[], StatementResponse]


def answer(columns: list[tuple[str, ColumnInfoTypeName]], *chunks: Sequence[Sequence[str | None]]) -> StatementResponse:
    """A succeeded statement's response: its schema, its first chunk inline, and the index of the next."""
    schema = ResultSchema(columns=[ColumnInfo(name=n, type_name=t) for n, t in columns])
    first = [list(row) for row in chunks[0]] if chunks else []
    return StatementResponse(
        statement_id="s-1",
        status=StatementStatus(state=StatementState.SUCCEEDED),
        manifest=ResultManifest(schema=schema, total_chunk_count=max(len(chunks), 1)),
        result=ResultData(  # the API sends a null as JSON null, which the SDK's type leaves out
            chunk_index=0, data_array=cast("list[list[str]]", first), next_chunk_index=1 if len(chunks) > 1 else None
        ),
    )


def ended(state: StatementState, message: str = "") -> StatementResponse:
    return StatementResponse(
        statement_id="s-1",
        status=StatementStatus(state=state, error=ServiceError(message=message) if message else None),
    )


class FakeStatements:
    """The part of the Statement Execution API the read path uses."""

    def __init__(self, *answers: Answer, chunks: Sequence[Sequence[Sequence[str | None]]] = ()) -> None:
        self.answers = list(answers)
        self.chunks = [[list(row) for row in chunk] for chunk in chunks]
        self.calls: list[dict[str, Any]] = []

    def execute_statement(self, **call: Any) -> StatementResponse:
        self.calls.append(call)
        found = self.answers.pop(0)
        if isinstance(found, Exception):
            raise found
        return found() if callable(found) else found

    def get_statement_result_chunk_n(self, statement_id: str, chunk_index: int) -> ResultData:
        last = chunk_index == len(self.chunks)
        return ResultData(chunk_index=chunk_index, data_array=cast("list[list[str]]", self.chunks[chunk_index - 1]),
                          next_chunk_index=None if last else chunk_index + 1)  # fmt: skip


class FakeClient:
    def __init__(self, statements: FakeStatements) -> None:
        self.statement_execution = statements


def warehouse(statements: FakeStatements, **kwargs: Any) -> Warehouse:
    return Warehouse(lambda: cast("WorkspaceClient", FakeClient(statements)), "abc123", **kwargs)


def params_of(call: dict[str, Any]) -> dict[str, tuple[str, str]]:
    return {p.name: (p.type, p.value) for p in call["parameters"]}


# ---------------------------------------------------------------------------------------------- what goes in


@settings(max_examples=200, deadline=None, derandomize=True, suppress_health_check=[HealthCheck.too_slow])
@given(row_specs() | grouped_specs())
def test_a_plan_goes_to_the_warehouse_as_the_rendered_sql_with_typed_parameters(spec: Any) -> None:
    plan = QueryPlan(spec, TABLE, frozenset({"US01", "EU01"}), None, 7, spec.limit + 1)
    statements = FakeStatements(answer([]))
    assert WarehouseBackend(warehouse(statements), RESOLVER).fetch(plan) == []
    (call,) = statements.calls
    rendered = render(plan, RESOLVER.table(TABLE.table))
    assert call["statement"] == rendered.text
    assert "`close_dev`.`ops`.`smoke_results` VERSION AS OF 7" in call["statement"]
    sent = params_of(call)
    assert set(sent) == set(rendered.params)  # one parameter for every marker, and no other
    for name, value in rendered.params.items():
        if isinstance(value, int):  # LIMIT takes only an INT, and a BIGINT column compares with either
            assert sent[name] == ("INT" if -(2**31) <= value < 2**31 else "BIGINT", str(value))
        else:
            assert sent[name] == ("STRING", value)
    page = re.fullmatch(r".* LIMIT :(p\d+)", call["statement"])
    assert page is not None
    assert sent[page.group(1)] == ("INT", str(plan.fetch))  # the page size
    assert call["warehouse_id"] == "abc123"
    assert call["on_wait_timeout"] == ExecuteStatementRequestOnWaitTimeout.CANCEL  # the warehouse ends a slow one
    assert (call["format"], call["disposition"]) == (Format.JSON_ARRAY, Disposition.INLINE)
    assert call["wait_timeout"] == "30s"


def test_the_wait_stays_within_what_the_api_takes() -> None:
    for timeout, wait in ((1, "5s"), (30, "30s"), (120, "50s")):
        statements = FakeStatements(answer([]))
        warehouse(statements, timeout_s=timeout).rows("SELECT 1", {})
        assert statements.calls[0]["wait_timeout"] == wait


def test_a_warehouse_id_is_letters_and_digits() -> None:
    with pytest.raises(ValueError, match="letters and digits"):
        Warehouse(lambda: cast("WorkspaceClient", None), "abc;drop")


# ---------------------------------------------------------------------------------------------- what comes back


def test_rows_come_back_typed_by_the_results_own_schema_and_in_chunks() -> None:
    columns = [
        ("seq", ColumnInfoTypeName.LONG),
        ("entity_id", ColumnInfoTypeName.STRING),
        ("rate", ColumnInfoTypeName.DECIMAL),
        ("day", ColumnInfoTypeName.DATE),
        ("posted_at", ColumnInfoTypeName.TIMESTAMP),
        ("is_business_day", ColumnInfoTypeName.BOOLEAN),
        ("lines", ColumnInfoTypeName.INT),
    ]
    first = [["9007199254740993", "US01", "1.084213000000", "2026-09-30", "2026-09-30T12:00:00.000Z", "true", "4"]]
    second = [["-5", "EU01", None, "2026-10-01", "2026-10-01T00:00:00Z", "false", None]]
    statements = FakeStatements(answer(columns, first, second), chunks=[second])
    rows = warehouse(statements).rows("SELECT 1", {})
    assert rows == [
        {"seq": 2**53 + 1, "entity_id": "US01", "rate": Decimal("1.084213000000"), "day": date(2026, 9, 30),
         "posted_at": datetime(2026, 9, 30, 12, tzinfo=UTC), "is_business_day": True, "lines": 4},
        {"seq": -5, "entity_id": "EU01", "rate": None, "day": date(2026, 10, 1),
         "posted_at": datetime(2026, 10, 1, tzinfo=UTC), "is_business_day": False, "lines": None},
    ]  # fmt: skip


def test_a_type_the_read_path_doesnt_read_fails_the_query_unless_left_out() -> None:
    columns = [("version", ColumnInfoTypeName.LONG), ("operationMetrics", ColumnInfoTypeName.MAP)]
    data = [["12", '{"numOutputRows": "3"}']]
    with pytest.raises(StatementError, match="MAP"):
        warehouse(FakeStatements(answer(columns, data))).rows("DESCRIBE HISTORY t LIMIT 1", {})
    kept = warehouse(FakeStatements(answer(columns, data))).rows("DESCRIBE HISTORY t LIMIT 1", {}, keep={"version"})
    assert kept == [{"version": 12}]
    for kind in (ColumnInfoTypeName.DOUBLE, ColumnInfoTypeName.FLOAT, ColumnInfoTypeName.BINARY):
        with pytest.raises(StatementError, match=kind.value):
            warehouse(FakeStatements(answer([("x", kind)], [["1"]]))).rows("SELECT x", {})


# ---------------------------------------------------------------------------------------------- what goes wrong


def test_each_failure_is_the_read_paths_own() -> None:
    with pytest.raises(QueryTimeoutError):  # the warehouse cancelled it at the wait
        warehouse(FakeStatements(ended(StatementState.CANCELED))).rows("SELECT 1", {})
    with pytest.raises(QueryUnavailableError):  # starting, throttled or overloaded: a 503 to retry
        warehouse(FakeStatements(TemporarilyUnavailable("starting"))).rows("SELECT 1", {})
    with pytest.raises(QueryUnavailableError):  # the network
        warehouse(FakeStatements(ConnectionError("reset"))).rows("SELECT 1", {})
    with pytest.raises(PermissionDenied):  # a fault to fix, not to retry
        warehouse(FakeStatements(PermissionDenied("no CAN_USE"))).rows("SELECT 1", {})
    missing = ended(StatementState.FAILED, "[TABLE_OR_VIEW_NOT_FOUND] The table `close_dev`.`ops`.`x` cannot be found")
    with pytest.raises(TableMissingError):
        warehouse(FakeStatements(missing)).rows("SELECT 1", {})
    with pytest.raises(StatementError, match="DIVIDE_BY_ZERO"):
        warehouse(FakeStatements(ended(StatementState.FAILED, "[DIVIDE_BY_ZERO]"))).rows("SELECT 1", {})


def test_statements_beyond_the_concurrency_wait_for_a_slot_then_are_busy() -> None:
    entered, release = threading.Event(), threading.Event()

    def slow() -> StatementResponse:
        entered.set()
        release.wait(5)
        return answer([])

    statements = FakeStatements(slow, answer([]))
    shared = warehouse(statements, concurrency=1, timeout_s=0.2)
    first = threading.Thread(target=shared.rows, args=("SELECT 1", {}))
    first.start()
    assert entered.wait(5)
    with pytest.raises(QueryBusyError):
        shared.rows("SELECT 2", {})
    release.set()
    first.join(5)
    assert shared.rows("SELECT 3", {}) == []  # the slot is free again


def test_a_busy_warehouse_answers_after_its_slot_wait_not_the_statements_timeout() -> None:
    """Stage 12a: a statement may run 30 s, but a caller waits only a moment for a slot, then hears it is busy."""
    entered, release = threading.Event(), threading.Event()

    def slow() -> StatementResponse:
        entered.set()
        release.wait(5)
        return answer([])

    shared = warehouse(FakeStatements(slow), concurrency=1, timeout_s=30.0, slot_wait_s=0.1)
    first = threading.Thread(target=shared.rows, args=("SELECT 1", {}))
    first.start()
    assert entered.wait(5)
    started = time.monotonic()
    with pytest.raises(QueryBusyError):
        shared.rows("SELECT 2", {})
    assert time.monotonic() - started < 2
    release.set()
    first.join(5)


# ---------------------------------------------------------------------------------------------- versions and lookups


def test_a_tables_version_comes_from_its_history() -> None:
    history = answer(
        [("version", ColumnInfoTypeName.LONG), ("userMetadata", ColumnInfoTypeName.STRING)], [["41", None]]
    )
    statements = FakeStatements(history, answer([("version", ColumnInfoTypeName.LONG)]))
    backend = WarehouseBackend(warehouse(statements), RESOLVER)
    assert backend.current_version(TABLE) == 41
    assert statements.calls[0]["statement"] == "DESCRIBE HISTORY `close_dev`.`ops`.`smoke_results` LIMIT 1"
    with pytest.raises(TableMissingError):  # no history: nothing to read yet
        backend.current_version(TABLE)


def test_the_writer_checks_history_is_describe_history_with_the_job_that_committed() -> None:
    columns = [
        ("version", ColumnInfoTypeName.LONG),
        ("timestamp", ColumnInfoTypeName.TIMESTAMP),
        ("userId", ColumnInfoTypeName.STRING),
        ("userName", ColumnInfoTypeName.STRING),
        ("operation", ColumnInfoTypeName.STRING),
        ("operationParameters", ColumnInfoTypeName.MAP),  # left out: the check doesn't read it
        ("job", ColumnInfoTypeName.STRUCT),
        ("userMetadata", ColumnInfoTypeName.STRING),
    ]
    job = '{"jobId":"5","jobName":"close-test-journal-ref","jobRunId":"912","runId":"913","triggerType":"manual"}'
    data = [
        ["3", "2026-11-03T10:00:00.000Z", "77", "jobs-application", "MERGE", '{"predicate":"[]"}', job, None],
        ["2", "2026-11-02T10:00:00Z", "88", "someone@example.com", "WRITE", "{}", None, None],
    ]
    missing = ended(StatementState.FAILED, "[TABLE_OR_VIEW_NOT_FOUND] The table cannot be found")
    statements = FakeStatements(answer(columns, data), missing)
    reader = WarehouseHistory(warehouse(statements), RESOLVER)
    found = reader.newest(Tables.LEDGER_JOURNAL_LINES, 1000)
    lines = "ledger.journal_lines"
    assert found == [
        Commit(lines, 3, datetime(2026, 11, 3, 10, tzinfo=UTC), "MERGE", user_name="jobs-application", job_run="912"),
        Commit(lines, 2, datetime(2026, 11, 2, 10, tzinfo=UTC), "WRITE", user_name="someone@example.com"),
    ]
    (call,) = statements.calls
    assert call["statement"] == "DESCRIBE HISTORY `close_dev`.`ledger`.`journal_lines` LIMIT 1000"
    assert call["parameters"] == []
    assert reader.newest(Tables.LEDGER_JOURNAL_LINES, 1000) is None  # no such table


def test_a_struct_is_read_only_where_a_caller_names_it_and_only_as_a_json_object() -> None:
    columns = [("job", ColumnInfoTypeName.STRUCT)]
    with pytest.raises(StatementError, match="STRUCT"):
        warehouse(FakeStatements(answer(columns, [['{"jobId": "5"}']]))).rows("DESCRIBE HISTORY t", {})
    named = warehouse(FakeStatements(answer(columns, [['{"jobId": "5"}'], [None]])))
    assert named.rows("DESCRIBE HISTORY t", {}, structs=JOB) == [{"job": {"jobId": "5"}}, {"job": None}]
    for bad in ('["5"]', "not json"):
        with pytest.raises(StatementError, match="JSON object"):
            warehouse(FakeStatements(answer(columns, [[bad]]))).rows("DESCRIBE HISTORY t", {}, structs=JOB)


def test_rates_go_in_as_one_parameter_and_the_latest_of_each_comes_back() -> None:
    keys = [RateKey("EUR", "USD", date(2026, 9, 30)), RateKey("GBP", "USD", date(2026, 9, 30), "closing")]
    history = answer([("version", ColumnInfoTypeName.LONG)], [["3"]])
    rate_columns = [
        ("rate_date", ColumnInfoTypeName.DATE),
        ("from_currency", ColumnInfoTypeName.STRING),
        ("to_currency", ColumnInfoTypeName.STRING),
        ("rate_type", ColumnInfoTypeName.STRING),
        ("rate", ColumnInfoTypeName.DECIMAL),
        ("version", ColumnInfoTypeName.INT),
        ("source", ColumnInfoTypeName.STRING),
    ]
    rows = [
        ["2026-09-30", "EUR", "USD", "daily_spot", "1.080000000000", "1", "ecb"],
        ["2026-09-30", "EUR", "USD", "daily_spot", "1.084213000000", "2", "ecb"],
    ]
    statements = FakeStatements(history, answer(rate_columns, rows))
    found = WarehouseRates(warehouse(statements), RESOLVER).rates(keys)
    assert {k: (r.rate, r.version, r.table_version) for k, r in found.items()} == {
        keys[0]: (Decimal("1.084213000000"), 2, 3)
    }  # the latest version of the one key that has a rate
    call = statements.calls[1]
    assert set(params_of(call)) == {"keys"}
    assert params_of(call)["keys"][0] == "STRING"
    assert json.loads(params_of(call)["keys"][1]) == [
        {"from_currency": "EUR", "to_currency": "USD", "rate_date": "2026-09-30", "rate_type": "daily_spot"},
        {"from_currency": "GBP", "to_currency": "USD", "rate_date": "2026-09-30", "rate_type": "closing"},
    ]
    assert "EUR" not in call["statement"]  # no key is ever text
    assert "2026" not in call["statement"]
    assert "`close_dev`.`ref`.`fx_rates` VERSION AS OF 3" in call["statement"]
    assert WarehouseRates(warehouse(FakeStatements()), RESOLVER).rates([]) == {}  # nothing asked, nothing run


def test_a_calendar_is_two_pinned_reads_with_its_dates_as_dates() -> None:
    def version(v: str) -> StatementResponse:
        return answer([("version", ColumnInfoTypeName.LONG)], [[v]])

    codes = answer([("calendar_code", ColumnInfoTypeName.STRING)], [["US"]])
    days = answer(
        [("day", ColumnInfoTypeName.DATE), ("is_business_day", ColumnInfoTypeName.BOOLEAN)],
        [["2026-10-01", "true"], ["2026-10-03", "false"]],
    )
    statements = FakeStatements(version("5"), version("8"), codes, days)
    found = WarehouseCalendars(warehouse(statements), RESOLVER).calendar("US01", date(2026, 10, 1), date(2026, 10, 3))
    assert found == EntityCalendar("US", {date(2026, 10, 1): True, date(2026, 10, 3): False}, 8)
    assert params_of(statements.calls[2]) == {"entity": ("STRING", "US01")}
    assert "`close_dev`.`ref`.`entities` VERSION AS OF 5" in statements.calls[2]["statement"]
    assert params_of(statements.calls[3]) == {
        "code": ("STRING", "US"), "start": ("DATE", "2026-10-01"), "end": ("DATE", "2026-10-03"),
    }  # fmt: skip
    disagree = answer([("calendar_code", ColumnInfoTypeName.STRING)], [["US"], ["GB"]])
    none = WarehouseCalendars(warehouse(FakeStatements(version("5"), version("8"), disagree)), RESOLVER)
    assert none.calendar("US01", date(2026, 10, 1), date(2026, 10, 3)) is None  # rows that disagree: no calendar


# ---------------------------------------------------------------------------------------------- the vault (Stage 11d)

VAULT_COLUMNS = [
    ("token", ColumnInfoTypeName.STRING),
    ("source_column", ColumnInfoTypeName.STRING),
    ("value", ColumnInfoTypeName.STRING),
]
TOKEN_A = "pii_" + "a" * 32
TOKEN_B = "pii_" + "b" * 32


def test_a_reveal_is_one_read_of_the_current_vault_with_tokens_and_scope_as_parameters() -> None:
    statements = FakeStatements(answer(VAULT_COLUMNS, [[TOKEN_A, "landing.orders.buyer_id", "BUS01000001"]]))
    found = WarehouseVault(warehouse(statements), RESOLVER).reveal("US01", [TOKEN_B, TOKEN_A, TOKEN_A])
    assert found == [Revealed(TOKEN_A, "landing.orders.buyer_id", "BUS01000001")]
    (call,) = statements.calls
    assert params_of(call)["scope"] == ("STRING", "US01")
    assert json.loads(params_of(call)["tokens"][1]) == [TOKEN_B, TOKEN_A]  # each once
    assert "pii_" not in call["statement"]
    assert "US01" not in call["statement"]
    assert "VERSION AS OF" not in call["statement"]  # an erased value must be gone from the next read
    assert "`close_dev`.`pii`.`vault`" in call["statement"]
    assert call["statement"].endswith("LIMIT 2")


def test_a_search_keeps_the_searched_value_out_of_the_statement() -> None:
    statements = FakeStatements(answer(VAULT_COLUMNS, []))
    assert WarehouseVault(warehouse(statements), RESOLVER).search("GLOBAL", "SMITH 0012") == []
    (call,) = statements.calls
    assert params_of(call)["needle"] == ("STRING", "SMITH 0012")
    assert "SMITH" not in call["statement"]
    assert call["statement"].endswith(f"LIMIT {MAX_FOUND}")


def test_the_vault_refuses_a_bad_request_before_reading_and_reads_nothing_for_nothing() -> None:
    statements = FakeStatements()
    vault = WarehouseVault(warehouse(statements), RESOLVER)
    for scope, tokens in (
        ("US01", ["pii_short"]),
        ("us01", [TOKEN_A]),
        ("US01", [f"pii_{n:032x}" for n in range(101)]),
    ):
        with pytest.raises(VaultRequestError):
            vault.reveal(scope, tokens)
    with pytest.raises(VaultRequestError):
        vault.search("US01", "abc")
    assert vault.reveal("US01", []) == []
    assert statements.calls == []


def test_a_vault_not_written_yet_reveals_nothing() -> None:
    missing = ended(StatementState.FAILED, "[TABLE_OR_VIEW_NOT_FOUND] The table `pii`.`vault` cannot be found")
    assert WarehouseVault(warehouse(FakeStatements(missing)), RESOLVER).reveal("US01", [TOKEN_A]) == []


# ------------------------------------------------------------------------------------------- registered tables (15e-2)

FORMAT = [("data_source_format", ColumnInfoTypeName.STRING)]
COLUMNS = [
    ("column_name", ColumnInfoTypeName.STRING),
    ("full_data_type", ColumnInfoTypeName.STRING),
    ("is_nullable", ColumnInfoTypeName.STRING),
]


def test_a_registered_tables_columns_come_from_the_information_schema_with_its_name_as_parameters() -> None:
    statements = FakeStatements(
        answer(FORMAT, [["DELTA"]]),
        answer(
            COLUMNS, [["line_id", "STRING", "NO"], ["amount", "DECIMAL(18,2)", "YES"], ["booked_on", "date", "YES"]]
        ),
    )
    found = WarehouseTables(warehouse(statements), RESOLVER).columns("erp_ext.sales.settlement_lines")
    assert found == [
        TableColumn("line_id", "string", False),
        TableColumn("amount", "decimal(18,2)", True),
        TableColumn("booked_on", "date", True),
    ]
    first, second = statements.calls
    for call in (first, second):
        assert params_of(call) == {
            "catalog": ("STRING", "erp_ext"), "schema": ("STRING", "sales"), "table": ("STRING", "settlement_lines"),
        }  # fmt: skip
        assert "erp_ext" not in call["statement"]
        assert "settlement_lines" not in call["statement"]
    assert "system.information_schema.tables" in first["statement"]
    assert "system.information_schema.columns" in second["statement"]
    assert second["statement"].endswith("ORDER BY `ordinal_position`")


def test_a_table_the_app_cant_see_or_that_isnt_delta_has_no_columns() -> None:
    for formats in ([], [["PARQUET"]], [["DELTASHARING"]], [[None]]):
        statements = FakeStatements(answer(FORMAT, formats))
        assert WarehouseTables(warehouse(statements), RESOLVER).columns("erp_ext.sales.lines") is None
        assert len(statements.calls) == 1  # its columns are never read


def test_a_name_in_the_installs_own_catalog_or_not_three_parts_is_refused_before_any_read() -> None:
    statements = FakeStatements()
    tables = WarehouseTables(warehouse(statements), RESOLVER)
    for name in ("close_dev.pii.vault", "close_dev.ledger.journal_lines", "sales.lines", "Erp.sales.lines", "a.b.c.d"):
        with pytest.raises(ResolverError):
            tables.columns(name)
    assert statements.calls == []


def test_a_table_with_more_columns_than_a_registered_table_may_have_is_refused() -> None:
    many = [[f"c{n}", "string", "YES"] for n in range(MAX_COLUMNS + 1)]
    statements = FakeStatements(answer(FORMAT, [["delta"]]), answer(COLUMNS, many))
    with pytest.raises(ValueError, match=f"more than the {MAX_COLUMNS}"):
        WarehouseTables(warehouse(statements), RESOLVER).columns("erp_ext.sales.wide")
