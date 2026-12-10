"""People's commands on a match set's results (Stage 15b-2): what a person asks, as the app records it and the matching
run applies it.

A command names what the person saw: a group by its id, and items by their id and the version they read. The run that
applies it checks each item's state and version again first; anything that changed since refuses the whole command,
and nothing of it is applied.

- ``confirm`` a suggestion: its group is confirmed, and its items are matched for good.
- ``reject`` a suggestion: its group is rejected, and its items are held for a person.
- ``manual_match``: open or held items, two or more, become one group matched by hand.
- ``unmatch`` a live group: it ends, and its items are held for a person, so the next run doesn't make it again.
- ``hold`` open items: they are set aside from automatic matching.
- ``release`` held items: they go back to the pool, and the run that releases them may match them.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import Final, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from close_contracts.config.envelope import SLUG
from close_contracts.config.match_set import ENTITY

RESULT_ID: Final = r"^[A-Za-z0-9_.:-]{1,128}$"  # an item's or a group's id, as a run wrote it


class CommandKind(StrEnum):
    CONFIRM = "confirm"
    REJECT = "reject"
    MANUAL_MATCH = "manual_match"
    UNMATCH = "unmatch"
    HOLD = "hold"
    RELEASE = "release"


ON_A_GROUP: Final = frozenset({CommandKind.CONFIRM, CommandKind.REJECT, CommandKind.UNMATCH})
ON_ITEMS: Final = frozenset({CommandKind.MANUAL_MATCH, CommandKind.HOLD, CommandKind.RELEASE})
GROUP_TAKES: Final = {  # the statuses of the group a command on a group takes
    CommandKind.CONFIRM: frozenset({"pending"}),
    CommandKind.REJECT: frozenset({"pending"}),
    CommandKind.UNMATCH: frozenset({"active", "confirmed"}),
}
ITEM_TAKES: Final = {  # the statuses of the items a command on items takes
    CommandKind.MANUAL_MATCH: frozenset({"open", "held", "in_transit"}),
    CommandKind.HOLD: frozenset({"open", "in_transit"}),
    CommandKind.RELEASE: frozenset({"held"}),
}
NO_CURRENCY: Final = "XXX"  # ISO 4217's code for no currency: a group across currencies


class ItemRef(BaseModel):
    """An item as the person saw it: its id and the version they read."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    item_id: str = Field(pattern=RESULT_ID)
    item_version: int = Field(ge=1)


class MatchingCommand(BaseModel):
    """What a person asks of a match set's results in one entity."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: CommandKind
    match_set_id: str = Field(pattern=SLUG)
    entity_id: str = Field(pattern=ENTITY)
    group_id: str | None = Field(default=None, pattern=RESULT_ID)  # confirm, reject, unmatch
    items: tuple[ItemRef, ...] = Field(default=(), max_length=200)  # every item of the group, or the items to act on
    reason_code: str | None = Field(default=None, pattern=SLUG)
    comment: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.kind in ON_A_GROUP and self.group_id is None:
            raise ValueError(f"{self.kind.value} names the group it acts on")
        if self.kind in ON_ITEMS and self.group_id is not None:
            raise ValueError(f"{self.kind.value} acts on items, not on a group")
        if not self.items:
            raise ValueError("a command names the items it acts on, as the person saw them")
        if self.kind == CommandKind.MANUAL_MATCH and len(self.items) < 2:
            raise ValueError("a match by hand takes two items or more")
        ids = [i.item_id for i in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("an item is named once")
        return self


def manual_difference(amounts: Sequence[tuple[str, int]]) -> int:
    """A group matched by hand: its difference from its members' roles and amounts, figured as an automatic group's.
    The first role's total less the others', each as an absolute amount; within one role, what its amounts net to."""
    roles = sorted({role for role, _ in amounts})
    if len(roles) == 1:
        return sum(amount for _, amount in amounts)
    first = sum(amount for role, amount in amounts if role == roles[0])
    rest = sum(amount for role, amount in amounts if role != roles[0])
    return abs(first) - abs(rest)
