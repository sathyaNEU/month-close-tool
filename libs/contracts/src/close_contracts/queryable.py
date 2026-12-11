"""The tables the read path may query, with the columns it may see. A spec naming anything else is
rejected before it reaches Spark, so this registry is the read path's allowlist. Each definition
must match the table the engine writes (a test compares them)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from close_contracts.query import Column, QueryableTable, QueryError
from close_contracts.tables import Tables

SMOKE_RESULTS: Final = QueryableTable(
    table=Tables.OPS_SMOKE_RESULTS,
    columns=(
        Column("run_id", "string"),
        Column("seq", "bigint"),
        Column("row_id", "string"),
        Column("entity_id", "string"),
        Column("currency", "string"),
        Column("amount_minor", "bigint"),
        Column("amount_eur_minor", "bigint"),
    ),
    entity_column="entity_id",
    unique_key=("row_id",),
)

RUN_MANIFESTS: Final = QueryableTable(
    table=Tables.OPS_RUN_MANIFESTS,
    columns=(
        Column("run_id", "string"),
        Column("attempt", "bigint"),
        Column("fencing_token", "bigint"),
        Column("job", "string"),
        Column("entity_id", "string"),
        Column("row_count", "bigint"),
        Column("digest", "string"),
    ),
    entity_column="entity_id",
    # One row per writer and entity. A repeated identical row is tolerated (the table is append-only);
    # two different digests for the same key are an integrity error the reader must surface.
    unique_key=("run_id", "attempt", "fencing_token", "entity_id"),
)

JOURNAL_LINES: Final = QueryableTable(  # Stage 7b: the trial balance and drill-down
    table=Tables.LEDGER_JOURNAL_LINES,
    columns=(
        Column("journal_id", "string"),
        Column("entity_id", "string"),
        Column("number", "bigint"),
        Column("line_no", "bigint"),
        Column("period", "string"),
        Column("account", "string"),
        Column("side", "string"),
        Column("amount_minor", "bigint"),
        Column("currency", "string"),
        Column("debit_minor", "bigint"),
        Column("credit_minor", "bigint"),
        Column("line_description", "string"),
        Column("journal_description", "string"),
        Column("source", "string"),
        Column("run_id", "string"),
        Column("functional_amount_minor", "bigint"),  # Stage 7c: the line in its entity's functional currency
        Column("functional_currency", "string"),
        Column("line_kind", "string", nullable=True),  # entry or fx_rounding; null on lines posted before 7c
        Column("accounting_date", "string", stored="date"),  # Stage 17d-3: a day's GL balance
    ),
    entity_column="entity_id",
    unique_key=("journal_id", "line_no"),  # a journal posts once, so its lines are unique
)

JOURNAL_POSTINGS: Final = QueryableTable(  # Stage 7b: the ERP feed the stub ERP reads
    table=Tables.LEDGER_JOURNAL_POSTINGS,
    columns=(
        Column("journal_id", "string"),
        Column("entity_id", "string"),
        Column("number", "bigint"),
        Column("period", "string"),
        Column("content_hash", "string"),
        Column("payload", "string"),
        Column("run_id", "string"),
    ),
    entity_column="entity_id",
    unique_key=("journal_id",),
)

GL_ROLLUP_LINES: Final = QueryableTable(  # Stage 8a: the engine's journals, summarized, for balances and roll-forward
    table=Tables.LEDGER_GL_ROLLUP_LINES,
    columns=(
        Column("rollup_line_id", "string"),
        Column("entity_id", "string"),
        Column("period", "string"),
        Column("account", "string"),
        Column("dimensions_key", "string"),
        Column("currency", "string"),
        Column("debit_minor", "bigint"),
        Column("credit_minor", "bigint"),
        Column("functional_debit_minor", "bigint", nullable=True),
        Column("functional_credit_minor", "bigint", nullable=True),
        Column("line_count", "bigint"),
        Column("run_id", "string"),
    ),
    entity_column="entity_id",
    unique_key=("rollup_line_id",),
)

SUBLEDGER_LINES: Final = QueryableTable(  # Stage 17d-3: the GL rollups' detail, dated, for a day's GL balance
    table=Tables.LEDGER_SUBLEDGER_LINES,
    # Only what a balance needs: never a line's dimensions, descriptions or event, which can carry personal data's
    # tokens. Each GL rollup line sums its subledger lines, so the period's lines tie to the rollups.
    columns=(
        Column("line_id", "string"),
        Column("entity_id", "string"),
        Column("period", "string"),
        Column("account", "string"),
        Column("accounting_date", "string", stored="date"),
        Column("side", "string"),
        Column("functional_amount_minor", "bigint"),
    ),
    entity_column="entity_id",
    unique_key=("line_id",),
)

# ---------------------------------------------------------------- Stage 15b: matching results
# The current state of a match set's items and groups, a group's members and an item's moves, each scoped to the entity
# whose items they are. Rows written before Stage 15b have no entity until their match set's next run writes it, so the
# read path doesn't see them until then. A row with an entity was written by a run that also wrote an item's currency,
# amount and transaction date (a row without them is rejected when it is read from its source) and a group's size, so
# the read path holds those as not null, and can sort and group by them. Dates read as ISO strings, timestamps as
# microseconds since the epoch.

_ITEM_TEXT: Final = (
    "reference",
    "reference_2",
    "reference_3",
    "description",
    "counterparty",
    *(f"text_{i}" for i in range(1, 7)),
)

MATCH_ITEMS: Final = QueryableTable(
    table=Tables.MATCH_ITEMS,
    columns=(
        Column("match_set_id", "string"),
        Column("item_id", "string"),
        Column("entity_id", "string"),
        Column("data_source_id", "string"),
        Column("role", "string"),
        Column("item_version", "bigint", stored="int"),
        Column("status", "string"),
        Column("group_id", "string", nullable=True),
        Column("suggestion_group_id", "string", nullable=True),
        Column("updated_run_id", "string"),
        Column("updated_at", "bigint", stored="timestamp"),
        Column("currency", "string"),
        Column("amount_minor", "bigint"),
        Column("transaction_date", "string", stored="date"),
        Column("value_date", "string", nullable=True, stored="date"),
        *(Column(name, "string", nullable=True) for name in _ITEM_TEXT),
        *(Column(f"number_{i}", "bigint", nullable=True) for i in range(1, 5)),
        *(Column(f"date_{i}", "string", nullable=True, stored="date") for i in range(1, 3)),
        Column("source_key", "string", nullable=True),
        Column("cleared_on", "string", nullable=True, stored="date"),  # Stage 15e-3
    ),
    entity_column="entity_id",
    unique_key=("match_set_id", "item_id"),
)

MATCH_GROUPS: Final = QueryableTable(
    table=Tables.MATCH_GROUPS,
    columns=(
        Column("match_set_id", "string"),
        Column("group_id", "string"),
        Column("entity_id", "string"),
        Column("rule_id", "string", nullable=True),
        Column("match_type", "string"),
        Column("status", "string"),
        Column("currency", "string"),
        Column("difference_minor", "bigint"),
        Column("reason_code", "string", nullable=True),
        Column("item_count", "bigint", stored="int"),
        Column("created_run_id", "string"),
        Column("created_at", "bigint", stored="timestamp"),
        Column("updated_run_id", "string"),
        Column("updated_at", "bigint", stored="timestamp"),
        Column("command_id", "string", nullable=True),  # Stage 15b-2: the command of a person that made or changed it
    ),
    entity_column="entity_id",
    unique_key=("match_set_id", "group_id"),
)

MATCH_GROUP_ITEMS: Final = QueryableTable(
    table=Tables.MATCH_GROUP_ITEMS,
    columns=(
        Column("match_set_id", "string"),
        Column("group_id", "string"),
        Column("item_id", "string"),
        Column("entity_id", "string"),
        Column("item_version", "bigint", stored="int"),
        Column("role", "string"),
        Column("amount_minor", "bigint"),
    ),
    entity_column="entity_id",
    unique_key=("match_set_id", "group_id", "item_id"),
)

MATCH_ITEM_STATE_LOG: Final = QueryableTable(
    table=Tables.MATCH_ITEM_STATE_LOG,
    columns=(
        Column("match_set_id", "string"),
        Column("item_id", "string"),
        Column("run_id", "string"),
        Column("seq", "bigint", stored="int"),
        Column("entity_id", "string"),
        Column("from_status", "string", nullable=True),
        Column("to_status", "string"),
        Column("group_id", "string", nullable=True),
        Column("reason", "string"),
        Column("at", "bigint", stored="timestamp"),
        Column("command_id", "string", nullable=True),  # Stage 15b-2: the command of a person behind the move
    ),
    entity_column="entity_id",
    unique_key=("match_set_id", "item_id", "run_id", "seq"),
)

QUERYABLE: Final[Mapping[str, QueryableTable]] = {
    t.key: t
    for t in (
        SMOKE_RESULTS,
        RUN_MANIFESTS,
        JOURNAL_LINES,
        JOURNAL_POSTINGS,
        GL_ROLLUP_LINES,
        SUBLEDGER_LINES,
        MATCH_ITEMS,
        MATCH_GROUPS,
        MATCH_GROUP_ITEMS,
        MATCH_ITEM_STATE_LOG,
    )
}


def queryable(key: str) -> QueryableTable:
    try:
        return QUERYABLE[key]
    except KeyError:
        raise QueryError(f"{key!r} is not a queryable table") from None
