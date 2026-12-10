"""Journal rules (Stage 16b, ADR-0041): journals made from what matching and reconciliations find.

A :class:`JournalRule` names:

- **what it reads:** a match set's matched groups with a difference (:class:`MatchDifferences`), a match set's items
  left open some days after their date (:class:`MatchOpenItems`), or a reconciliation profile's adjustment items
  that no journal books (:class:`ReconciliationAdjustments`);
- **the journal it makes of each:** its template, an owner who prepares it, and two lines: the source's amount to
  one account (a debit when the amount is positive) and the balancing line to another;
- **its period:** the source's own date, the reconciliation's period, or the first open period;
- **its posting:** reviewed and routed by the approval matrix, or approved directly where the matrix lets rule
  journals bypass approval and the journal is within its cap.

The app makes one journal per source and rule, links it to what it books, and never makes a second while that
journal isn't cancelled.
"""

from __future__ import annotations

import re
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from close_contracts.config.envelope import SLUG
from close_contracts.config.journaling import ACCOUNT_CODE, ENTITY

CURRENCY: Final = r"[A-Z]{3}"
SourceKind = Literal["match_differences", "match_open_items", "reconciliation_adjustments"]
PeriodChoice = Literal["source_date", "reconciliation_period", "first_open"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MatchDifferences(_Strict):
    """A match set's matched groups (active or confirmed) whose difference isn't zero: each difference booked once,
    dated the day the match cleared."""

    kind: Literal["match_differences"] = "match_differences"
    match_set_id: str = Field(pattern=SLUG)


class MatchOpenItems(_Strict):
    """A match set's items on one side still open more than ``older_than_days`` after their date: each booked once
    (a write-off), up to an amount per currency when one is named; larger items are left open."""

    kind: Literal["match_open_items"] = "match_open_items"
    match_set_id: str = Field(pattern=SLUG)
    side: Literal["a", "b", "c"]
    older_than_days: int = Field(ge=1, le=3650)
    up_to_minor: dict[str, int] = Field(default={}, max_length=40)  # per currency; none named: any amount

    @model_validator(mode="after")
    def _caps(self) -> Self:
        for currency, amount in self.up_to_minor.items():
            if not re.fullmatch(CURRENCY, currency):
                raise ValueError(f"{currency!r} isn't a currency code")
            if amount < 1:
                raise ValueError(f"the cap for {currency} must be at least 1")
        return self


class ReconciliationAdjustments(_Strict):
    """A reconciliation profile's adjustment items still listed that no journal books, or only a cancelled one."""

    kind: Literal["reconciliation_adjustments"] = "reconciliation_adjustments"
    profile_id: str = Field(pattern=SLUG)


RuleSource = Annotated[MatchDifferences | MatchOpenItems | ReconciliationAdjustments, Field(discriminator="kind")]


class RuleLine(_Strict):
    account: str = Field(pattern=ACCOUNT_CODE)
    dimensions: dict[str, str] = Field(default={}, max_length=20)
    values: dict[str, str] = Field(default={}, max_length=50)  # the template's line columns


class JournalRule(_Strict):
    rule_id: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=200)
    entity_id: str = Field(pattern=ENTITY)
    owner: str = Field(min_length=1, max_length=255)  # each journal's preparer: holds journal.prepare in the entity
    template_id: str = Field(pattern=SLUG)
    description: str = Field(min_length=1, max_length=400)  # each journal's description starts with it
    header: dict[str, str] = Field(default={}, max_length=50)  # the template's header columns
    source: RuleSource
    amount_line: RuleLine  # the source's amount: a debit when it is positive, a credit when it is negative
    balancing_line: RuleLine
    period: PeriodChoice = "source_date"
    posting: Literal["review", "direct"] = "review"

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.period == "reconciliation_period" and self.source.kind != "reconciliation_adjustments":
            raise ValueError("only a rule reading reconciliation adjustments books in the reconciliation's period")
        same = (self.amount_line.account, self.amount_line.dimensions) == (
            self.balancing_line.account,
            self.balancing_line.dimensions,
        )
        if same:
            raise ValueError("the balancing line must go to another account, or the same one with other dimensions")
        return self

    @property
    def match_set_id(self) -> str | None:
        """The match set it reads, for the two matching sources."""
        return None if isinstance(self.source, ReconciliationAdjustments) else self.source.match_set_id
