"""Supporting balances in pure Python (Gate 8c-2): the subledger side of templates 8 and 12 on hand-made rows.

- **Stored value** rolls forward period by period, each entry converted at its own day's rate, half-even.
- **Seller payables** are open until a payout item completes: a returned one paid nothing.
- **The providers' balances** include their payouts, and each account belongs to the entity its source maps it to.
- **Nothing silent:** a missing rate, an unknown currency, an unknown entry type or a fraction finer than the
  currency is an error.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from close_engine.reference.supporting import (
    Reference,
    SupportingInputError,
    compute,
    minor_from_text,
    psp_balance,
    seller_payables,
    stored_value,
    utc_day,
)

REF = Reference(
    functional={"US01": "USD", "EU01": "EUR"},
    exponents={"USD": 2, "EUR": 2, "JPY": 0},
    rates={
        (date(2026, 9, 15), "EUR", "USD"): Decimal("1.084213"),
        (date(2026, 9, 15), "JPY", "USD"): Decimal("0.0067"),
    },
)
PERIODS = ["2026-08", "2026-09", "2026-10"]


def at(day: str, hour: int = 12) -> datetime:
    return datetime.fromisoformat(day).replace(hour=hour, tzinfo=UTC)


def entry(
    entry_id: str, kind: str, amount: int, day: str, currency: str = "USD", entity: str = "US01"
) -> dict[str, Any]:
    return {"entry_id": entry_id, "entity_id": entity, "type": kind, "amount_minor": amount, "currency": currency,
            "occurred_at": at(day)}  # fmt: skip


def test_stored_value_rolls_forward_each_entry_at_its_own_days_rate() -> None:
    rows = [
        entry("a", "issued", 10_000, "2026-08-03"),
        entry("b", "redeemed", -3_000, "2026-09-02"),
        entry("c", "issued", 2_500, "2026-09-15", currency="EUR"),  # 2,710.5325 cents: 2,711, half-even
        entry("d", "expired", -100, "2026-09-30"),
        entry("e", "breakage", -50, "2026-10-01"),
        entry("x", "issued", 99_999, "2026-09-02", entity="EU01"),  # another entity's
    ]
    out = stored_value(rows, "US01", PERIODS, REF)
    assert [(b.period, b.balance_minor) for b in out] == [
        ("2026-08", -10_000),
        ("2026-09", -9_611),
        ("2026-10", -9_561),
    ]
    september = out[1].components
    assert september == {
        "opening_minor": 10_000,
        "issued_minor": 2_711,
        "redeemed_minor": -3_000,
        "expired_minor": -100,
        "breakage_minor": 0,
        "escheat_minor": 0,
        "closing_minor": 9_611,
    }
    assert {b.currency for b in out} == {"USD"}
    with pytest.raises(SupportingInputError, match="no daily_spot rate for 2026-09-16 EUR->USD"):
        stored_value([entry("f", "issued", 1, "2026-09-16", currency="EUR")], "US01", PERIODS, REF)
    with pytest.raises(SupportingInputError, match="unknown type, gift"):
        stored_value([entry("g", "gift", 1, "2026-09-16")], "US01", PERIODS, REF)


def test_seller_payables_are_open_until_a_payout_item_completes() -> None:
    def payable(pid: str, amount: int, day: str) -> dict[str, Any]:
        return {
            "payable_id": pid,
            "entity_id": "US01",
            "amount_minor": amount,
            "currency": "USD",
            "created_at": at(day),
        }

    def item(group: str, amount: str, status: str, day: str) -> dict[str, Any]:
        return {"client_payment_id": group, "entity_id": "US01", "amount": amount, "currency": "USD", "status": status,
                "updated_at": at(day)}  # fmt: skip

    payables = [payable("p1", 1_000, "2026-09-01"), payable("p2", 500, "2026-09-03"), payable("p3", 300, "2026-10-02")]
    items = [
        item("g1", "10.00", "COMPLETED", "2026-09-20"),
        item("g2", "5.00", "RETURNED", "2026-10-05"),  # paid nothing
        item("g3", "3.00", "COMPLETED", "2026-11-01"),  # after October's end
    ]
    out = seller_payables(payables, items, "US01", ["2026-09", "2026-10", "2026-11"], REF)
    assert [(b.period, b.balance_minor) for b in out] == [("2026-09", -500), ("2026-10", -800), ("2026-11", -500)]
    assert out[1].components == {"recorded_minor": 1_800, "paid_minor": 1_000, "open_minor": 800}


def test_the_providers_balances_include_their_payouts_and_only_the_entitys_accounts() -> None:
    def stripe(txn: str, net: int, day: str, account: str = "acct_1PlatformUS01") -> dict[str, Any]:
        return {"id": txn, "account_id": account, "net": net, "currency": "usd", "created": at(day)}

    def adyen(kind: str, day: str, credit: str | None = None, debit: str | None = None) -> dict[str, Any]:
        return {"merchant_account": "PlatformUS01", "type": kind, "net_currency": "USD", "net_credit": credit,
                "net_debit": debit, "creation_date": at(day)}  # fmt: skip

    charges = [
        stripe("t1", 9_700, "2026-09-10"),
        stripe("t2", -9_700, "2026-09-12"),  # the payout
        stripe("t3", 4_850, "2026-09-29"),
        stripe("t9", 1_000_000, "2026-09-10", account="acct_1PlatformEU01"),
    ]
    settled = [adyen("Settled", "2026-09-30", credit="48.50"), adyen("MerchantPayout", "2026-10-01", debit="48.50")]
    out = psp_balance(charges, settled, "US01", ["2026-09", "2026-10"], REF)
    assert [(b.period, b.balance_minor) for b in out] == [("2026-09", 9_700), ("2026-10", 4_850)]
    assert out[0].components == {"stripe_minor": 4_850, "adyen_minor": 4_850}


def test_compute_covers_every_period_from_the_first_with_data() -> None:
    tables = {
        "ref.entities": [{"entity_id": "US01", "functional_currency": "USD"}],
        "ref.currencies": [{"currency": "USD", "exponent": 2}],
        "ref.fx_rates": [],
        "landing.stored_value_ledger": [entry("a", "issued", 700, "2026-08-31")],
    }
    out = compute(tables, "US01", "2026-10")
    assert sorted({b.period for b in out}) == PERIODS
    assert len(out) == 3 * len(PERIODS)  # each source, each period
    assert {(b.source, b.balance_minor) for b in out if b.period == "2026-10"} == {
        ("stored_value", -700),
        ("seller_payables", 0),
        ("psp_balance", 0),
    }
    with pytest.raises(SupportingInputError, match=r"XX01 is not in ref\.entities"):
        compute(tables, "XX01", "2026-10")


def test_amounts_and_days_are_read_exactly() -> None:
    assert minor_from_text("-0.50", 2) == -50
    assert minor_from_text("1200", 0) == 1_200
    assert minor_from_text(None, 2) == 0
    with pytest.raises(SupportingInputError, match="more decimals"):
        minor_from_text("12.345", 2)
    late = datetime(2026, 9, 30, 23, 30, tzinfo=timezone(timedelta(hours=-5)))
    assert utc_day(late) == date(2026, 10, 1)  # the period is the UTC day's
    naive = datetime(2026, 9, 30, 23, 30)  # noqa: DTZ001 - what the lake can hand back: read as UTC
    assert utc_day(naive) == date(2026, 9, 30)
    with pytest.raises(SupportingInputError, match=r"JPX is not in ref\.currencies"):
        REF.exponent("JPX")
    assert REF.to_functional(1_000, "JPY", "USD", date(2026, 9, 15)) == 670  # 1,000 yen at 0.0067: 6.70
