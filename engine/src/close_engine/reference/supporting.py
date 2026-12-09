"""Supporting balances (Stage 8c-2, ADR-0023): the subledger side of templates 8 and 12, in pure Python. The
``supporting_ref`` job runs it over the lake's rows, for sample volumes; it is the oracle a Spark job would be held to.

Each source is a balance at a period's end, for one entity, in the entity's functional currency and in the GL's sign
(a debit positive), so a reconciliation compares it with the GL balance as it is:

- ``stored_value`` (template 8): the stored-value ledger rolled forward. An entry counts in the period of the day it
  occurred (UTC), converted to the functional currency at that day's daily spot rate, half-even, as the GL converts a
  journal line. Its components (opening, issued, redeemed, expired, breakage, escheat, closing) are converted the same
  way. The liability is a credit, so the balance is the closing balance negated.
- ``seller_payables`` (template 12): the payables recorded by the period's end, less the payout items completed by
  then: a returned, failed or unclaimed item paid nothing. A credit, so negated.
- ``psp_balance`` (template 12): the payment providers' ending balances: Stripe's balance transactions and Adyen's
  settlement details, net, their payouts included, by the day each was created. Each account maps to its entity as
  its data source maps it. A debit.

A rate or currency the reference data lacks, or an entry it can't read, is an error (:class:`SupportingInputError`),
never a silent zero.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, Inexact, localcontext
from typing import Any, Final

from close_contracts.binding import bind
from close_contracts.default_sources import BY_ID as SOURCES
from close_contracts.dsl import evaluate
from close_contracts.money import round_half_even

Row = Mapping[str, Any]
SOURCES_COMPUTED: Final = ("stored_value", "seller_payables", "psp_balance")
STORED_VALUE_TYPES: Final = ("issued", "redeemed", "expired", "breakage", "escheat")
INPUTS: Final = (
    "landing.stored_value_ledger",
    "landing.seller_payables",
    "landing.payout_items",
    "landing.stripe_balance_transactions",
    "landing.adyen_settlement_details",
    "ref.currencies",
    "ref.entities",
    "ref.fx_rates",
)
_STRIPE_ENTITY: Final = bind(SOURCES["stripe_balance_transactions"]).mapping["entity_id"]
_ADYEN_ENTITY: Final = bind(SOURCES["adyen_settlement_details"]).mapping["entity_id"]


class SupportingInputError(ValueError):
    """Inputs a balance can't be computed from exactly: a rate or currency the reference data lacks, an entry of a
    kind the ledger doesn't define, or an amount finer than its currency."""


@dataclass(frozen=True)
class Reference:
    """What the computations need from ``ref``: each entity's functional currency, each currency's minor unit, and
    the daily spot rates (the latest version of each)."""

    functional: Mapping[str, str]
    exponents: Mapping[str, int]
    rates: Mapping[tuple[date, str, str], Decimal]

    def exponent(self, currency: str) -> int:
        if currency not in self.exponents:
            raise SupportingInputError(f"{currency} is not in ref.currencies")
        return self.exponents[currency]

    def to_functional(self, amount_minor: int, currency: str, functional: str, day: date) -> int:
        """``amount_minor`` in ``functional``, at ``day``'s daily spot rate, half-even (the GL's conversion)."""
        if currency == functional:
            return amount_minor
        rate = self.rates.get((day, currency, functional))
        if rate is None:
            raise SupportingInputError(f"no daily_spot rate for {day} {currency}->{functional}")
        shift = self.exponent(functional) - self.exponent(currency)
        with localcontext() as ctx:  # exact, as the GL's conversion: never Python's default 28 digits
            ctx.prec = 60
            ctx.traps[Inexact] = True
            return round_half_even(Decimal(amount_minor) * rate * Decimal(1).scaleb(shift))


def reference_from(tables: Mapping[str, Sequence[Row]]) -> Reference:
    rates: dict[tuple[date, str, str], tuple[Decimal, int]] = {}
    for r in tables.get("ref.fx_rates", ()):
        if r["rate_type"] != "daily_spot":
            continue
        key = (r["rate_date"], str(r["from_currency"]), str(r["to_currency"]))
        if key not in rates or int(r["version"]) > rates[key][1]:
            rates[key] = (Decimal(str(r["rate"])), int(r["version"]))
    return Reference(
        functional={str(e["entity_id"]): str(e["functional_currency"]) for e in tables.get("ref.entities", ())},
        exponents={str(c["currency"]): int(c["exponent"]) for c in tables.get("ref.currencies", ())},
        rates={k: v[0] for k, v in rates.items()},
    )


@dataclass(frozen=True)
class Balance:
    """One source's balance for an entity at a period's end."""

    period: str
    source: str
    currency: str  # the entity's functional currency
    balance_minor: int  # in the GL's sign: a debit positive
    components: Mapping[str, int] = field(default_factory=dict)  # how it was reached, in the same currency


def utc_day(value: datetime | date) -> date:
    if isinstance(value, datetime):
        return (value if value.tzinfo is not None else value.replace(tzinfo=UTC)).astimezone(UTC).date()
    return value


def period_of(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def periods_between(first: str, last: str) -> list[str]:
    out, year, month = [], int(first[:4]), int(first[5:])
    while f"{year:04d}-{month:02d}" <= last:
        out.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def minor_from_text(text: str | None, exponent: int) -> int:
    """Decimal text in major units (the providers' reports) as exact minor units; a fraction finer than the currency
    has is an error."""
    if text is None or text == "":
        return 0
    with localcontext() as ctx:
        ctx.prec = 60
        ctx.traps[Inexact] = True
        value = Decimal(text).scaleb(exponent)
    if value != value.to_integral_value():
        raise SupportingInputError(f"{text} has more decimals than the currency's {exponent}")
    return int(value)


# ---------------------------------------------------------------------------------------------- the sources


def stored_value(rows: Iterable[Row], entity_id: str, periods: Sequence[str], ref: Reference) -> list[Balance]:
    """Template 8: the stored-value ledger rolled forward, period by period."""
    functional = ref.functional[entity_id]
    moved: dict[str, dict[str, int]] = {}
    before = 0  # everything before the first period
    first = periods[0] if periods else ""
    for r in rows:
        if str(r["entity_id"]) != entity_id:
            continue
        day = utc_day(r["occurred_at"])
        amount = ref.to_functional(int(r["amount_minor"]), str(r["currency"]).upper(), functional, day)
        period = period_of(day)
        if period < first:
            before += amount
        else:
            kind = str(r["type"])
            if kind not in STORED_VALUE_TYPES:
                raise SupportingInputError(f"stored-value entry {r['entry_id']} is of an unknown type, {kind}")
            moved.setdefault(period, dict.fromkeys(STORED_VALUE_TYPES, 0))[kind] += amount
    out = []
    opening = before
    for period in periods:
        by = moved.get(period, dict.fromkeys(STORED_VALUE_TYPES, 0))
        closing = opening + sum(by.values())
        components = {"opening_minor": opening, **{f"{k}_minor": v for k, v in by.items()}, "closing_minor": closing}
        out.append(Balance(period, "stored_value", functional, -closing, components))
        opening = closing
    return out


def seller_payables(
    payables: Iterable[Row], items: Iterable[Row], entity_id: str, periods: Sequence[str], ref: Reference
) -> list[Balance]:
    """Template 12: the payables recorded by each period's end, less the payout items completed by then."""
    functional = ref.functional[entity_id]
    recorded: dict[str, int] = {}
    paid: dict[str, int] = {}
    for r in payables:
        if str(r["entity_id"]) == entity_id:
            day = utc_day(r["created_at"])
            amount = ref.to_functional(int(r["amount_minor"]), str(r["currency"]).upper(), functional, day)
            recorded[period_of(day)] = recorded.get(period_of(day), 0) + amount
    for r in items:
        if str(r["entity_id"]) == entity_id and str(r["status"]).upper() == "COMPLETED":
            day = utc_day(r["updated_at"])
            currency = str(r["currency"]).upper()
            amount = ref.to_functional(minor_from_text(r["amount"], ref.exponent(currency)), currency, functional, day)
            paid[period_of(day)] = paid.get(period_of(day), 0) + amount
    out = []
    for period in periods:
        owed = sum(v for p, v in recorded.items() if p <= period)
        settled = sum(v for p, v in paid.items() if p <= period)
        components = {"recorded_minor": owed, "paid_minor": settled, "open_minor": owed - settled}
        out.append(Balance(period, "seller_payables", functional, -(owed - settled), components))
    return out


def psp_balance(
    stripe: Iterable[Row], adyen: Iterable[Row], entity_id: str, periods: Sequence[str], ref: Reference
) -> list[Balance]:
    """Template 12: the providers' ending balances, payouts included."""
    functional = ref.functional[entity_id]
    moved: dict[tuple[str, str], int] = {}  # (provider, period) -> net
    for r in stripe:
        if evaluate(_STRIPE_ENTITY, r) != entity_id:
            continue
        day = utc_day(r["created"])
        amount = ref.to_functional(int(r["net"]), str(r["currency"]).upper(), functional, day)
        moved[("stripe", period_of(day))] = moved.get(("stripe", period_of(day)), 0) + amount
    for r in adyen:
        if evaluate(_ADYEN_ENTITY, r) != entity_id:
            continue
        day = utc_day(r["creation_date"])
        currency = str(r["net_currency"]).upper()
        exponent = ref.exponent(currency)
        net = minor_from_text(r["net_credit"], exponent) - minor_from_text(r["net_debit"], exponent)
        amount = ref.to_functional(net, currency, functional, day)
        moved[("adyen", period_of(day))] = moved.get(("adyen", period_of(day)), 0) + amount
    out = []
    for period in periods:
        by = {
            f"{provider}_minor": sum(v for (prov, p), v in moved.items() if prov == provider and p <= period)
            for provider in ("stripe", "adyen")
        }
        out.append(Balance(period, "psp_balance", functional, sum(by.values()), by))
    return out


def compute(tables: Mapping[str, Sequence[Row]], entity_id: str, through: str) -> list[Balance]:
    """Every source's balance for the entity at the end of each period from the first with data to ``through``."""
    ref = reference_from(tables)
    if entity_id not in ref.functional:
        raise SupportingInputError(f"{entity_id} is not in ref.entities")
    days = [
        utc_day(r[column])
        for key, column in (
            ("landing.stored_value_ledger", "occurred_at"),
            ("landing.seller_payables", "created_at"),
            ("landing.stripe_balance_transactions", "created"),
            ("landing.adyen_settlement_details", "creation_date"),
        )
        for r in tables.get(key, ())
    ]
    first = min((period_of(d) for d in days), default=through)
    periods = periods_between(min(first, through), through)
    return [
        *stored_value(tables.get("landing.stored_value_ledger", ()), entity_id, periods, ref),
        *seller_payables(
            tables.get("landing.seller_payables", ()), tables.get("landing.payout_items", ()), entity_id, periods, ref
        ),
        *psp_balance(
            tables.get("landing.stripe_balance_transactions", ()),
            tables.get("landing.adyen_settlement_details", ()),
            entity_id,
            periods,
            ref,
        ),
    ]
