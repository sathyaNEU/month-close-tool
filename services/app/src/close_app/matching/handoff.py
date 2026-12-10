"""Picked items handed on from matching (Stage 15e-3, ADR-0039): to a reconciliation as one reconciling item, or to a
draft journal from a journal template, each linked back to the items and audited.

- **The picks** are up to 100 items of one match set in one entity, each named with the version the person saw. The
  app reads them through the read path (outside any transaction) and refuses one it doesn't find, one whose version
  moved on, a voided one, and picks in more than one currency.
- **Never twice:** an item linked to a reconciling item still listed, or to a journal that isn't cancelled, is refused
  with the links that hold it, so nothing is counted twice; hand-offs of a match set's items in an entity take turns,
  so two at once can't both find an item free. The links are insert-only.
- **To a reconciliation:** one reconciling item (timing or adjustment) of the picks' total on a reconciliation of the
  period in the entity, in its currency, its reference naming the items and the day it arose the earliest of theirs.
  Its preparer adds it, as they add any item (:func:`close_app.close.reconciliations.add_item`). Not to a
  reconciliation whose supporting balance is the same match set's items: it counts them already.
- **To a journal:** a draft from a journal template, through the journal workflow as any draft
  (:func:`close_app.journals.workflow.create`): one line per pick to ``account``, on the side its amount's sign says,
  and one balancing line to ``offset_account``, in the picks' currency. Its source is ``matching``, and without a
  description of its own it names the items' count and match set.
- Each is one audit event naming the items (``matching.to_reconciliation``, ``matching.to_journal``).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Final, Literal

from sqlalchemy import Connection, RowMapping, text

from close_app import audit
from close_app.close import reconciliations
from close_app.context import AppContext
from close_app.errors import Problem
from close_app.identity import Principal
from close_app.journals import workflow
from close_app.matching.results import items_by_id
from close_contracts.journals import JournalDraft, JournalLineIn

MAX_PICKS: Final = 100
_TURN: Final = text(  # hand-offs of a match set's items in an entity take turns: two can't both find an item free
    "SELECT pg_advisory_xact_lock(hashtextextended('matching.handoff:' || :ms || ':' || :e, 0))"
)
_HELD_BY: Final = text(  # the live links of the items: a listed reconciling item, or a journal not cancelled
    "SELECT m.match_item_id, 'reconciliation' AS kind, CAST(m.recon_item_id AS text) AS ref "
    "FROM reconciliation_item_matches m JOIN reconciliation_items r ON r.item_id = m.recon_item_id "
    "WHERE m.match_set_id = :ms AND m.match_item_id = ANY(:ids) AND r.removed_at IS NULL "
    "UNION ALL "
    "SELECT m.match_item_id, 'journal' AS kind, CAST(m.journal_id AS text) AS ref "
    "FROM journal_match_items m JOIN journals j ON j.journal_id = m.journal_id "
    "WHERE m.match_set_id = :ms AND m.match_item_id = ANY(:ids) AND j.status <> 'cancelled' "
    "ORDER BY 1, 2, 3"
)
_LINK_RECON: Final = text(
    "INSERT INTO reconciliation_item_matches (recon_item_id, match_set_id, match_item_id, item_version, entity_id, "
    "currency, amount_minor, created_by) VALUES (:ref, :ms, :item, :v, :e, :cur, :amount, :by)"
)
_LINK_JOURNAL: Final = text(
    "INSERT INTO journal_match_items (journal_id, match_set_id, match_item_id, item_version, entity_id, currency, "
    "amount_minor, created_by) VALUES (:ref, :ms, :item, :v, :e, :cur, :amount, :by)"
)
_LINKS: Final = text(
    "SELECT 'reconciliation' AS kind, r.entity_id, r.period, r.profile_id, CAST(r.item_id AS text) AS ref, r.kind "
    "AS detail, r.removed_at IS NULL AS live, m.created_by, m.created_at FROM reconciliation_item_matches m "
    "JOIN reconciliation_items r ON r.item_id = m.recon_item_id WHERE m.match_set_id = :ms AND m.match_item_id = :item "
    "UNION ALL "
    "SELECT 'journal' AS kind, j.entity_id, NULL, NULL, CAST(j.journal_id AS text), j.status, j.status <> "
    "'cancelled', m.created_by, m.created_at FROM journal_match_items m JOIN journals j ON j.journal_id = m.journal_id "
    "WHERE m.match_set_id = :ms AND m.match_item_id = :item ORDER BY 9, 5 LIMIT 100"
)


@dataclass(frozen=True)
class Pick:
    item_id: str
    item_version: int


@dataclass(frozen=True)
class Picked:
    """The picks as the read path found them: each item's row, in the order picked, and their currency and total."""

    match_set_id: str
    entity_id: str
    rows: tuple[Mapping[str, Any], ...]
    currency: str

    @property
    def total(self) -> int:
        return sum(int(r["amount_minor"]) for r in self.rows)

    @property
    def earliest(self) -> date:
        return min(date.fromisoformat(str(r["transaction_date"])) for r in self.rows)

    def reference(self) -> str:
        """The items by their references (or ids), as a reconciling item names them: 200 characters at most."""
        names = [str(r.get("reference") or r["item_id"]) for r in self.rows]
        shown = ", ".join(names)
        return shown if len(shown) <= 200 else f"{shown[:180]}… ({len(names)} items)"


def _conflict(title: str, detail: str) -> Problem:
    return Problem(409, title, detail, kind="conflict")


def read(ctx: AppContext, p: Principal, entity_id: str, match_set_id: str, picks: Sequence[Pick]) -> Picked:
    """The picks' rows as the read path has them now, each at the version the person saw."""
    if not picks or len(picks) > MAX_PICKS:
        raise Problem(422, "Pick 1 to 100 items", f"{len(picks)} were picked", kind="validation-failed")
    ids = [pick.item_id for pick in picks]
    if len(set(ids)) != len(ids):
        raise Problem(422, "An item is picked twice", kind="validation-failed")
    found = items_by_id(ctx, p, entity_id, match_set_id, ids)
    missing = [i for i in ids if i not in found]
    if missing:
        raise Problem(404, "Not found", f"no item {', '.join(missing[:10])} of {match_set_id} in {entity_id}",
                      kind="not-found")  # fmt: skip
    moved = [pick.item_id for pick in picks if int(found[pick.item_id]["item_version"]) != pick.item_version]
    if moved:
        raise _conflict("An item changed since it was picked", f"pick again: {', '.join(moved[:10])}")
    voided = [i for i in ids if found[i]["status"] == "voided"]
    if voided:
        raise _conflict("A voided item can't be handed on", ", ".join(voided[:10]))
    currencies = sorted({str(found[i]["currency"]) for i in ids})
    if len(currencies) != 1:
        raise Problem(422, "The picks are in more than one currency", ", ".join(currencies), kind="validation-failed")
    return Picked(match_set_id, entity_id, tuple(found[i] for i in ids), currencies[0])


def _free(tx: Connection, picked: Picked) -> None:
    """None of the picks is held, under the match set's and entity's turn, which the transaction keeps until it
    commits: a second hand-off of an item waits, then finds it held. Taken first, before the reconciliation's or the
    journal's own locks, and the audit head last."""
    tx.execute(_TURN, {"ms": picked.match_set_id, "e": picked.entity_id})
    ids = [str(r["item_id"]) for r in picked.rows]
    held = list(tx.execute(_HELD_BY, {"ms": picked.match_set_id, "ids": ids}))
    if held:
        why = "; ".join(f"{item} by {kind} {ref}" for item, kind, ref in held[:10])
        raise _conflict("An item is handed on already", why)


def _link(tx: Connection, statement: Any, ref: uuid.UUID, picked: Picked, by: str) -> None:
    for row in picked.rows:
        tx.execute(
            statement,
            {
                "ref": ref,
                "ms": picked.match_set_id,
                "item": str(row["item_id"]),
                "v": int(row["item_version"]),
                "e": picked.entity_id,
                "cur": picked.currency,
                "amount": int(row["amount_minor"]),
                "by": by,
            },
        )


def _audit(tx: Connection, p: Principal, action: str, picked: Picked, request_id: str | None, **payload: Any) -> None:
    event = audit.Event(
        p.user_id,
        action,
        entity_ids=(picked.entity_id,),
        target=f"matching:{picked.match_set_id}:{picked.entity_id}",
        payload=payload
        | {
            "items": [str(r["item_id"]) for r in picked.rows],
            "currency": picked.currency,
            "amount_minor": picked.total,
        },
    )
    audit.append(tx, event, request_id)


def to_reconciliation(
    tx: Connection,
    picked: Picked,
    *,
    period: str,
    profile_id: str,
    kind: Literal["timing", "adjustment"],
    description: str,
    expected_clear_on: date | None,
    p: Principal,
    request_id: str | None,
) -> tuple[RowMapping, uuid.UUID]:
    """One reconciling item of the picks' total on the reconciliation, linked to them."""
    _free(tx, picked)
    row = reconciliations.one(tx, picked.entity_id, period, profile_id)
    support = row["matching_support"]
    if support is not None and support["match_set_id"] == picked.match_set_id:
        raise Problem(422, "The reconciliation counts the match set's items already",
                      f"its supporting balance is {picked.match_set_id}'s items open at the period's end, so a "
                      "reconciling item of them would count them twice", kind="validation-failed")  # fmt: skip
    if row["currency"] != picked.currency:
        raise Problem(422, "The picks aren't in the reconciliation's currency",
                      f"{picked.currency}, not {row['currency']}", kind="validation-failed")  # fmt: skip
    if picked.total == 0:
        raise Problem(422, "The picks add up to nothing", "a reconciling item has an amount", kind="validation-failed")
    item = reconciliations.NewItem(
        kind=kind,
        description=description,
        reference=picked.reference(),
        amount_minor=picked.total,
        arose_on=picked.earliest,
        expected_clear_on=expected_clear_on,
        journal_id=None,
    )
    new, item_id = reconciliations.add_item(tx, picked.entity_id, period, profile_id, item, p=p, request_id=request_id)
    _link(tx, _LINK_RECON, item_id, picked, p.user_id)
    _audit(tx, p, "matching.to_reconciliation", picked, request_id, period=period, profile_id=profile_id,
           recon_item_id=str(item_id))  # fmt: skip
    return new, item_id


def journal_lines(
    picked: Picked,
    account: str,
    offset_account: str,
    dimensions: Mapping[str, str] | None = None,
    offset_dimensions: Mapping[str, str] | None = None,
) -> tuple[JournalLineIn, ...]:
    """One line per pick to ``account``, debited for a positive amount and credited for a negative one, and a line to
    ``offset_account`` that balances them; each account's lines with the dimensions given for it."""
    if account == offset_account:
        raise Problem(422, "The two accounts are the same", account, kind="validation-failed")
    if picked.total == 0:
        raise Problem(422, "The picks add up to nothing", "a journal of them would be empty", kind="validation-failed")
    lines = [
        JournalLineIn(
            account=account,
            side="DR" if int(r["amount_minor"]) > 0 else "CR",
            amount_minor=abs(int(r["amount_minor"])),
            dimensions=dict(dimensions or {}),
            description=str(r.get("reference") or r["item_id"])[:500],
        )
        for r in picked.rows
        if int(r["amount_minor"]) != 0
    ]
    lines.append(
        JournalLineIn(
            account=offset_account,
            side="CR" if picked.total > 0 else "DR",
            amount_minor=abs(picked.total),
            dimensions=dict(offset_dimensions or {}),
            description=f"{len(picked.rows)} items of {picked.match_set_id}"[:500],
        )
    )
    return tuple(lines)


def to_journal(
    tx: Connection,
    setup: Any,
    picked: Picked,
    *,
    template_id: str,
    accounting_date: date,
    description: str,
    account: str,
    offset_account: str,
    dimensions: Mapping[str, str],
    offset_dimensions: Mapping[str, str],
    p: Principal,
    request_id: str | None,
) -> RowMapping:
    """A draft journal of the picks from the template, linked to them."""
    _free(tx, picked)
    draft = JournalDraft(
        entity_id=picked.entity_id,
        template_id=template_id,
        accounting_date=accounting_date,
        description=description.strip() or f"{len(picked.rows)} items of {picked.match_set_id}, from matching",
        lines=journal_lines(picked, account, offset_account, dimensions, offset_dimensions),
        currency=picked.currency,
    )
    row = workflow.create(
        tx, setup, draft, created_by=p.user_id, actor=p.user_id, request_id=request_id, source="matching"
    )
    _link(tx, _LINK_JOURNAL, row["journal_id"], picked, p.user_id)
    _audit(tx, p, "matching.to_journal", picked, request_id, journal_id=str(row["journal_id"]),
           template_id=template_id)  # fmt: skip
    return row


def links(conn: Connection, match_set_id: str, item_id: str) -> list[dict[str, Any]]:
    """What an item was handed on to: reconciling items and journals, each with whether it still holds the item."""
    return [
        {
            "kind": r["kind"],
            "entity_id": r["entity_id"],
            "period": r["period"],
            "profile_id": r["profile_id"],
            "ref": r["ref"],
            "detail": r["detail"],
            "live": bool(r["live"]),
            "created_by": r["created_by"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in conn.execute(_LINKS, {"ms": match_set_id, "item": item_id}).mappings()
    ]


def picks(items: Iterable[Mapping[str, Any]]) -> list[Pick]:
    return [Pick(str(i["item_id"]), int(i["item_version"])) for i in items]
