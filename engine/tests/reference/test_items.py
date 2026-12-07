"""Reference normalization: filters exclude, and rows a mapping cannot evaluate are rejected, never dropped."""

from __future__ import annotations

from datetime import date

import pytest

from close_contracts.binding import bind
from close_contracts.config.data_source import DataSource
from close_contracts.default_sources import col, fn, s
from close_engine.reference.items import IdentityConflictError, normalize


def _source() -> DataSource:
    return DataSource.model_validate(
        {
            "source_id": "fees",
            "description": "fees",
            "landing_table": "landing.psp_fee_invoices",
            "identity_key": ["invoice_id"],
            "filter": fn("ne", col("psp"), s("skip")),
            "mapping": {
                "entity_id": fn(
                    "substring", col("account_id"), {"lit": 1, "type": "bigint"}, {"lit": 4, "type": "bigint"}
                ),
                "currency": col("currency"),
                "amount_minor": fn("parse_bigint", col("period")),
                "transaction_date": col("invoice_date"),
            },
        }
    )


def test_normalize_excludes_rejects_and_keeps() -> None:
    base = {"account_id": "US01-x", "currency": "USD", "invoice_date": date(2026, 7, 1), "psp": "stripe"}
    rows = [
        base | {"invoice_id": "i1", "period": "120"},
        base | {"invoice_id": "i2", "period": "12x"},  # the mapping cannot parse it
        base | {"invoice_id": "i3", "period": "5", "currency": None},  # a required field is null
        base | {"invoice_id": "i4", "period": "5", "psp": "skip"},  # the filter excludes it
    ]
    out = normalize(bind(_source()), rows)
    assert [(i.source_key, i.fields["amount_minor"]) for i in out.items] == [('["i1"]', 120)]
    assert out.excluded == 1
    assert [key for key, _ in out.rejected] == ['["i2"]', '["i3"]']


def test_a_row_delivered_twice_is_one_item_and_a_changed_copy_is_refused() -> None:
    base = {"account_id": "US01-x", "currency": "USD", "invoice_date": date(2026, 7, 1), "psp": "stripe"}
    row = base | {"invoice_id": "i1", "period": "120"}
    out = normalize(bind(_source()), [row, dict(row), base | {"invoice_id": "i2", "period": "120"}])
    assert [i.source_key for i in out.items] == ['["i1"]', '["i2"]']  # a copy under a new identity stays visible
    with pytest.raises(IdentityConflictError, match=r'landing\.psp_fee_invoices .*\["i1"\]'):
        normalize(bind(_source()), [row, row | {"period": "121"}])
