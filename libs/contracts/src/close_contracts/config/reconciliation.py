"""Account reconciliations (Stage 8c, ADR-0023): reconciliation profiles as data, and the arithmetic of a period's
reconciliation.

- **Profiles.** :class:`ReconProfiles` lists how each account is reconciled, like BlackLine's account attributes: a
  :class:`ReconProfile` names the account, a risk rating, a frequency, a preparer and a reviewer (and an approver
  for high risk), where the supporting balance comes from, a tolerance for an unexplained difference, and
  optionally an auto-certification rule. One set is active at a time.
- **The unexplained difference** (:func:`unexplained`) is the GL balance, less the supporting balance, less the
  reconciling items. A reconciliation is certified only when it is within the tolerance (:func:`within`).
- **The allowance** (Stage 17a, :func:`allowance`): a tolerance is an amount per currency and a percentage of the GL
  balance (``tolerance_bps``, basis points); the difference allowed is the larger, the percentage rounded down to a
  minor unit.
- **Reconciling items** are BlackLine's three classes: a timing item, a required adjustment and a list component.
  Their age at the period's end (:func:`age_days`, :func:`age_bucket`) runs from the day they arose.
- **Auto-certification** (:func:`auto_certifies`), for low and medium risk only: a zero balance on both sides; no
  activity in the period (no GL lines at all, so offsetting entries count as activity) with the previous period
  certified at the same balance; or a balance within the tolerance of the previous certified one. Stage 17a adds
  ``matched``, for a reconciliation supported by a match set: its latest run settled after the period's end, and no
  item still open from the period's end is older than ``stale_after_days``.
- **Checklists and statements** (Stage 17c-2): a profile asks its preparer up to 20 questions before preparing
  (:func:`checklist_gaps`), and a profile set may name what each sign-off affirms, known by its SHA-256
  (:func:`statement_sha256`).
- **Templates** (Stage 17b): ``standard``, ``bank``, ``prepaid`` or ``accrual``. A prepaid or accrual reconciliation's
  supporting balance is its schedule's (:func:`schedule_balance`): a prepaid line amortizes straight-line
  (:func:`amortized_by`), and an accrual is open until the month it settles (:func:`accrual_open`). A bank
  reconciliation's is the statement's closing balance, entered.
- **Daily reconciliations** (Stage 17d-3): a bank or match-set profile may be ``daily``, due every month with a day for
  each business day. A day's GL balance is the period's closing less what is dated after it
  (:func:`day_end_balances`); a match set's items open at each day's end follow from those open the day before the
  period, those dated in it, and those cleared in it (:func:`open_each_day`).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from typing import Any, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from close_contracts.config.envelope import PRINCIPAL, SLUG
from close_contracts.config.journal_workflow import CURRENCY
from close_contracts.config.journaling import ACCOUNT_CODE, ENTITY, NAME

Risk = Literal["low", "medium", "high"]
Frequency = Literal["monthly", "quarterly", "daily"]  # Stage 17d-3: daily, with a reconciliation day per business day
# Entered by the preparer, or computed by the supporting-balances job (8c-2): the stored-value roll-forward (template
# 8), the open seller payables and the payment providers' balances (template 12); or read from a match set's items
# open at the period's end (Stage 15e-3).
# Stage 17b: or computed from the reconciliation's own schedule, for a prepaid or accrual template.
SupportingSource = Literal["entered", "stored_value", "seller_payables", "psp_balance", "match_set", "schedule"]
Template = Literal["standard", "bank", "prepaid", "accrual"]
ScheduleKind = Literal["prepaid", "accrual"]
SCHEDULED: Final[frozenset[str]] = frozenset({"prepaid", "accrual"})  # the templates whose balance is a schedule
Side = Literal["a", "b", "c"]
AutoRule = Literal["zero_balance", "no_activity", "within_tolerance_of_last", "matched"]
ItemKind = Literal["timing", "adjustment", "list_component"]
AgeBucket = Literal["0-30", "31-60", "61-90", "over-90"]
ITEM_KINDS: Final[tuple[ItemKind, ...]] = ("timing", "adjustment", "list_component")
AGE_BUCKETS: Final[tuple[AgeBucket, ...]] = ("0-30", "31-60", "61-90", "over-90")
MAX_MINOR: Final = 10**18 - 1  # the platform's range (close_contracts.money)
BPS: Final = 10_000  # basis points in a whole
STALE_AFTER_DAYS: Final = 30  # the matched rule's default: an older open item is not in transit
MAX_TERM_MONTHS: Final = 360  # Stage 17b: a prepaid line's term
MAX_SCHEDULE_LINES: Final = 1000  # a reconciliation's live schedule lines
MAX_QUESTIONS: Final = 20  # Stage 17c-2: a profile's checklist
MAX_GROUP: Final = 49  # Stage 17d-1: the accounts a profile reconciles with its own
Answer = Literal["yes", "no", "na"]
SignOff = Literal["prepare", "review", "approve"]
SIGN_OFFS: Final[tuple[SignOff, ...]] = ("prepare", "review", "approve")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MatchingSupport(_Strict):
    """Where a reconciliation supported by a match set reads its supporting balance (Stage 15e-3): the side's items in
    the entity that were open at the period's end, their amounts negated when the account carries the opposite sign
    (a liability supported by the payments it owes, say)."""

    match_set_id: str = Field(pattern=SLUG)
    side: Side
    negate: bool = False


class ChecklistQuestion(_Strict):
    """A question the preparer answers before preparing (Stage 17c-2): yes, no, or not applicable."""

    question_id: str = Field(pattern=NAME)
    text: str = Field(min_length=1, max_length=500)


class Statements(_Strict):
    """What each sign-off affirms (Stage 17c-2), when the profile set names it."""

    prepare: str | None = Field(default=None, min_length=1, max_length=2000)
    review: str | None = Field(default=None, min_length=1, max_length=2000)
    approve: str | None = Field(default=None, min_length=1, max_length=2000)

    def named(self) -> dict[str, str]:
        """The statements given, by sign-off."""
        return {step: text for step in SIGN_OFFS if (text := getattr(self, step)) is not None}


class ReconProfile(_Strict):
    profile_id: str = Field(pattern=NAME)
    name: str = Field(min_length=1, max_length=200)
    account: str = Field(pattern=ACCOUNT_CODE)
    entities: tuple[str, ...] = Field(default=(), max_length=50)  # empty: every entity in the entity set
    risk: Risk = "medium"
    frequency: Frequency = "monthly"  # quarterly: due in each quarter's last month; daily (17d-3): every month
    preparer: str = Field(pattern=PRINCIPAL)
    reviewer: str = Field(pattern=PRINCIPAL)
    approver: str | None = Field(default=None, pattern=PRINCIPAL)  # high risk: approves after the reviewer
    supporting: SupportingSource = "entered"
    matching: MatchingSupport | None = None  # Stage 15e-3: with supporting match_set, and only then
    tolerance_minor: dict[str, int] = Field(default_factory=dict)  # by functional currency; absent means zero
    tolerance_bps: int = Field(default=0, ge=0, le=BPS)  # Stage 17a: of the GL balance; the larger allowance wins
    template: Template = "standard"  # Stage 17b
    auto_certify: AutoRule | None = None
    stale_after_days: int | None = Field(default=None, ge=1, le=3650)  # with matched only; None means 30
    instructions: str = Field(default="", max_length=4000)
    checklist: tuple[ChecklistQuestion, ...] = Field(default=(), max_length=MAX_QUESTIONS)  # Stage 17c-2
    group: tuple[str, ...] = Field(default=(), max_length=MAX_GROUP)  # Stage 17d-1: more accounts reconciled as one

    @model_validator(mode="after")
    def _shape(self) -> Self:
        people = [self.preparer, self.reviewer, *([self.approver] if self.approver else [])]
        if len(set(people)) != len(people):
            raise ValueError("the preparer, the reviewer and the approver must be different people")
        if self.risk == "high" and self.approver is None:
            raise ValueError("a high-risk reconciliation needs an approver")
        if self.risk != "high" and self.approver is not None:
            raise ValueError("only a high-risk reconciliation has an approver")
        if self.risk == "high" and self.auto_certify is not None:
            raise ValueError("a high-risk reconciliation is never certified automatically")
        if (self.supporting == "match_set") != (self.matching is not None):
            raise ValueError("a supporting balance from a match set names it in matching, and only then")
        if (self.template in SCHEDULED) != (self.supporting == "schedule"):
            raise ValueError("a prepaid or accrual template's supporting balance is its schedule, and only theirs")
        if self.template == "bank" and self.supporting != "entered":
            raise ValueError("a bank reconciliation's supporting balance is the statement's, entered")
        if self.frequency == "daily" and self.template != "bank" and self.supporting != "match_set":
            raise ValueError("a daily reconciliation is a bank reconciliation or one a match set supports")
        if self.auto_certify == "matched" and self.supporting != "match_set":
            raise ValueError("only a reconciliation supported by a match set is certified by its matching")
        if self.stale_after_days is not None and self.auto_certify != "matched":
            raise ValueError("stale_after_days is the matched rule's, and only with it")
        if any(not re.fullmatch(ACCOUNT_CODE, a) for a in self.group):
            raise ValueError(f"a group names account codes: {list(self.group)}")
        if len(set(self.group)) != len(self.group) or self.account in self.group:
            raise ValueError("a group's accounts are distinct, and not the profile's own account")
        questions = [q.question_id for q in self.checklist]
        if len(set(questions)) != len(questions):
            raise ValueError("a checklist's question ids must be unique")
        bad = [e for e in self.entities if not re.fullmatch(ENTITY, e)]
        if bad or len(set(self.entities)) != len(self.entities):
            raise ValueError(f"entities must be distinct entity ids: {bad}")
        for currency, amount in self.tolerance_minor.items():
            if not re.fullmatch(CURRENCY, currency) or not 0 <= amount <= MAX_MINOR:
                raise ValueError(f"a tolerance is a currency code and an amount from 0: {currency} {amount}")
        return self

    def accounts(self) -> tuple[str, ...]:
        """Every account the profile reconciles as one: its own, then its group's (Stage 17d-1)."""
        return (self.account, *self.group)

    def applies_to(self, entity_id: str) -> bool:
        return not self.entities or entity_id in self.entities

    def due_in(self, period: str) -> bool:
        """Whether a reconciliation is due in ``period`` (YYYY-MM): every month (a daily one's days with it), or each
        quarter's last month."""
        return self.frequency != "quarterly" or int(period[5:]) % 3 == 0

    def tolerance(self, currency: str) -> int:
        return self.tolerance_minor.get(currency, 0)

    def stale_after(self) -> int | None:
        """How old an item still open may be when the matching certifies (the matched rule only)."""
        return (self.stale_after_days or STALE_AFTER_DAYS) if self.auto_certify == "matched" else None


class ReconProfiles(_Strict):
    profiles_id: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=200)
    profiles: tuple[ReconProfile, ...] = Field(min_length=1, max_length=2000)
    statements: Statements = Field(default_factory=Statements)  # Stage 17c-2: what each sign-off affirms

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = [p.profile_id for p in self.profiles]
        if len(set(ids)) != len(ids):
            raise ValueError("profile ids must be unique")
        by_account: dict[str, list[ReconProfile]] = {}
        for p in self.profiles:
            for account in p.accounts():  # Stage 17d-1: a group's accounts too
                by_account.setdefault(account, []).append(p)
        for account, profiles in by_account.items():
            for i, a in enumerate(profiles):
                for b in profiles[i + 1 :]:
                    if not a.entities or not b.entities or set(a.entities) & set(b.entities):
                        message = f"account {account} is reconciled twice in an entity: {a.profile_id}, {b.profile_id}"
                        raise ValueError(message)
        return self

    def due(self, entity_id: str, period: str) -> list[ReconProfile]:
        """The profiles with a reconciliation due for the entity in the period."""
        return [p for p in self.profiles if p.applies_to(entity_id) and p.due_in(period)]


# ---------------------------------------------------------------------------------------------- the arithmetic


def statement_sha256(text: str) -> str:
    """A statement's SHA-256 over its UTF-8 text (Stage 17c-2): a sign-off affirms the statement it was shown by it."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def checklist_gaps(checklist: Sequence[Mapping[str, Any]], answers: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The questions not answered yet, or answered no without a comment, in the checklist's order (Stage 17c-2)."""
    gaps = []
    for question in checklist:
        found = answers.get(str(question["question_id"]))
        if found is None or (found.get("answer") == "no" and not str(found.get("comment") or "").strip()):
            gaps.append(str(question["question_id"]))
    return gaps


def months_from(start: str, period: str) -> int:
    """How many months ``period`` (YYYY-MM) is after ``start``: 0 for the same month, negative before it."""
    return (int(period[:4]) - int(start[:4])) * 12 + int(period[5:]) - int(start[5:])


def month_after(period: str, months: int) -> str:
    """The month ``months`` after ``period`` (YYYY-MM); before it when negative."""
    index = int(period[:4]) * 12 + int(period[5:]) - 1 + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def previous_period(period: str) -> str:
    """The month before ``period`` (YYYY-MM)."""
    return month_after(period, -1)


def last_month(starts: str, months: int) -> str:
    """The last month a prepaid line of ``months`` from ``starts`` amortizes."""
    return month_after(starts, months - 1)


def amortized_by(amount_minor: int, starts: str, months: int, period: str) -> int:
    """How much of a prepaid amount is amortized by the end of ``period`` (Stage 17b): straight-line from ``starts``,
    each month the amount divided by the term rounded down, and the last month what is left, so the total is exact."""
    elapsed = min(max(months_from(starts, period) + 1, 0), months)
    return amount_minor if elapsed == months else amount_minor // months * elapsed


def unamortized(amount_minor: int, starts: str, months: int, period: str) -> int:
    """What is still prepaid at the end of ``period``."""
    return amount_minor - amortized_by(amount_minor, starts, months, period)


def amortized_in(amount_minor: int, starts: str, months: int, period: str) -> int:
    """The amortization ``period`` books."""
    return amortized_by(amount_minor, starts, months, period) - amortized_by(
        amount_minor, starts, months, previous_period(period)
    )


def accrual_open(accrued_in: str, settled_in: str | None, period: str) -> bool:
    """Whether an accrual is open at the end of ``period``: accrued by then and not settled by then."""
    return accrued_in <= period and (settled_in is None or settled_in > period)


def accrual_overdue(expected_by: str | None, settled_in: str | None, period: str) -> bool:
    """An accrual still open after the month it was expected to settle."""
    return expected_by is not None and expected_by < period and (settled_in is None or settled_in > period)


def schedule_balance(kind: ScheduleKind, lines: Iterable[Mapping[Any, Any]], period: str) -> int:
    """A schedule's supporting balance at the end of ``period``: the prepaid remainders (a debit balance), or the open
    accruals negated (a credit balance, as the GL shows a liability)."""
    if kind == "prepaid":
        return sum(unamortized(int(x["amount_minor"]), str(x["starts"]), int(x["months"]), period) for x in lines)
    return -sum(int(x["amount_minor"]) for x in lines if accrual_open(str(x["starts"]), x.get("settled_in"), period))


def unexplained(gl_minor: int, supporting_minor: int, items_minor: Iterable[int]) -> int:
    """The difference the reconciling items leave unexplained: the GL balance, less the supporting balance, less the
    items. Exact integers in minor units, so nothing rounds."""
    return gl_minor - supporting_minor - sum(items_minor)


def within(amount_minor: int, tolerance_minor: int) -> bool:
    return abs(amount_minor) <= tolerance_minor


def allowance(
    gl_minor: int | None, tolerance_minor: int, tolerance_bps: int
) -> tuple[int, Literal["amount", "percentage"]]:
    """The difference a reconciliation allows (Stage 17a): the larger of the amount and the percentage of the GL
    balance's absolute value, rounded down to a minor unit; and which of the two it is. Before a GL balance is read,
    the amount."""
    share = 0 if gl_minor is None else abs(gl_minor) * tolerance_bps // BPS
    return (share, "percentage") if share > tolerance_minor else (tolerance_minor, "amount")


def age_days(arose_on: date, period_end: date) -> int:
    """An item's age at the period's end, in days; never below zero (an item can't arise after the period)."""
    return max((period_end - arose_on).days, 0)


def age_bucket(days: int) -> AgeBucket:
    if days <= 30:
        return "0-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "over-90"


def auto_certifies(
    rule: AutoRule | None,
    *,
    gl_minor: int,
    supporting_minor: int,
    unexplained_minor: int,
    tolerance_minor: int,
    activity_minor: int,
    lines: int,
    previous: Mapping[str, Any] | None,
    matching: Mapping[str, Any] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Whether ``rule`` certifies a reconciliation with these balances, and the evidence either way.

    ``tolerance_minor`` is the allowance (:func:`allowance`). ``activity_minor`` is the account's net movement in the
    period and ``lines`` its GL lines there; ``previous`` is the previous certified reconciliation of the same profile
    and entity (``gl_minor``), if there is one. ``matching`` is what the reconciliation's match set read found, for
    ``matched``: its latest run (``run_id``), whether it settled after the period's end (``after_period_end``), the
    age at the period's end of the oldest item still open (``oldest_open_days``, None for none), and
    ``stale_after_days``."""
    evidence: dict[str, Any] = {"rule": rule, "gl_minor": gl_minor, "supporting_minor": supporting_minor}
    if rule is None:
        return False, evidence | {"reason": "the profile has no auto-certification rule"}
    if not within(unexplained_minor, tolerance_minor):
        return False, evidence | {"reason": "the difference isn't explained", "unexplained_minor": unexplained_minor}
    if rule == "zero_balance":
        ok = gl_minor == 0 and supporting_minor == 0
        return ok, evidence | ({} if ok else {"reason": "the balances aren't both zero"})
    if rule == "matched":
        return _matched(evidence, matching)
    if previous is None:
        return False, evidence | {"reason": "the previous period wasn't certified"}
    last = int(previous["gl_minor"])
    evidence |= {"previous_gl_minor": last, "activity_minor": activity_minor, "lines": lines}
    if rule == "no_activity":
        ok = activity_minor == 0 and lines == 0 and gl_minor == last
        return ok, evidence | ({} if ok else {"reason": "the account moved in the period"})
    ok = within(gl_minor - last, tolerance_minor)
    return ok, evidence | ({} if ok else {"reason": "the balance moved by more than the tolerance"})


def _matched(evidence: dict[str, Any], matching: Mapping[str, Any] | None) -> tuple[bool, dict[str, Any]]:
    """The matched rule, once the difference is explained: the match set's latest run read the period's data, and
    every item still open from the period's end is young enough to be in transit. A day's (Stage 17d-3) is the same
    at the day's end: ``matching["ended"]`` names what ended, "the day" (by default "the period")."""
    if matching is None:
        return False, evidence | {"reason": "the match set hasn't been read for this reconciliation"}
    oldest, stale = matching.get("oldest_open_days"), int(matching["stale_after_days"])
    ended = str(matching.get("ended") or "the period")
    evidence |= {"run_id": matching.get("run_id"), "oldest_open_days": oldest, "stale_after_days": stale}
    if not matching.get("after_period_end"):
        return False, evidence | {"reason": f"the match set's latest run settled before {ended} ended"}
    if oldest is not None and int(oldest) > stale:
        return False, evidence | {"reason": f"an item still open was {oldest} days old when {ended} ended"}
    return True, evidence


# ---------------------------------------------------------------------------------------------- days (Stage 17d-3)


def day_end_balances(closing_minor: int, dated_minor: Mapping[date, int], days: Sequence[date]) -> list[int]:
    """Each day's closing balance: the period's closing balance less the net of what is dated after the day.
    ``dated_minor`` is the period's net movement by accounting date (from its first day; what is dated before it counts
    from the first day, so it needn't be given), and ``days`` the days wanted, in any order."""
    return [closing_minor - sum(net for on, net in dated_minor.items() if on > day) for day in days]


def open_each_day(
    opening_minor: int, dated_minor: Mapping[date, int], cleared_minor: Mapping[date, int], days: Sequence[date]
) -> list[int]:
    """What a match set's side holds open at each day's end: what was open the day before the period started, plus
    what is dated in the period by the day, less what cleared in it by the day. Each dated item is open from its
    transaction date to the day its match cleared (never before its own date), so these sums are exact."""
    return [
        opening_minor
        + sum(net for on, net in dated_minor.items() if on <= day)
        - sum(net for on, net in cleared_minor.items() if on <= day)
        for day in days
    ]
