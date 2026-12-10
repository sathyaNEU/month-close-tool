"""People's commands on matching results, as the app records them and a run applies them (Stage 15b-2)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from close_contracts.config.match_set import ManualMatch, MatchSet
from close_contracts.matching_commands import ON_A_GROUP, ON_ITEMS, CommandKind, MatchingCommand
from close_contracts.templates import MATCH_SETS


def body(kind: str, **changes: Any) -> dict[str, Any]:
    return {
        "kind": kind,
        "match_set_id": "bank_cash",
        "entity_id": "US01",
        "items": [{"item_id": "a" * 32, "item_version": 1}, {"item_id": "b" * 32, "item_version": 2}],
        **changes,
    }


def test_each_kind_acts_on_a_group_or_on_items() -> None:
    assert set(CommandKind) == ON_A_GROUP | ON_ITEMS
    assert not ON_A_GROUP & ON_ITEMS
    for kind in ON_A_GROUP:
        command = MatchingCommand.model_validate(body(kind.value, group_id="g" * 32))
        assert command.group_id == "g" * 32
    for kind in ON_ITEMS:
        assert MatchingCommand.model_validate(body(kind.value)).group_id is None


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"kind": "confirm"}, "confirm names the group it acts on"),
        ({"kind": "hold", "group_id": "g" * 32}, "hold acts on items, not on a group"),
        ({"kind": "hold", "items": []}, "a command names the items it acts on"),
        ({"kind": "manual_match", "items": [{"item_id": "a" * 32, "item_version": 1}]}, "two items or more"),
        (
            {"kind": "hold", "items": [{"item_id": "a" * 32, "item_version": 1}] * 2},
            "an item is named once",
        ),
        ({"kind": "hold", "items": [{"item_id": "a" * 32, "item_version": 0}]}, "greater than or equal to 1"),
        ({"kind": "hold", "items": [{"item_id": "a b", "item_version": 1}]}, "string_pattern_mismatch"),
        ({"kind": "hold", "entity_id": "us01"}, "string_pattern_mismatch"),
        ({"kind": "hold", "reason_code": "Not A Slug"}, "string_pattern_mismatch"),
        ({"kind": "hold", "comment": "x" * 2001}, "at most 2000 characters"),
        ({"kind": "hold", "by": "someone"}, "extra_forbidden"),
        ({"kind": "merge"}, "enum"),
    ],
)
def test_a_command_of_the_wrong_shape_is_refused(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError) as caught:
        MatchingCommand.model_validate(body(**{"kind": "hold", **changes}))
    assert message in str(caught.value) or message in {e["type"] for e in caught.value.errors()}


def test_a_match_set_matches_by_hand_in_one_currency_without_a_difference_unless_it_says_otherwise() -> None:
    assert ManualMatch() == ManualMatch(max_difference_minor=0, one_currency=True, second_person="with_difference")
    for match_set in MATCH_SETS:
        assert match_set.manual_match == ManualMatch()
    with pytest.raises(ValidationError):
        ManualMatch.model_validate({"second_person": "never"})  # a match by hand that leaves a difference waits
    with pytest.raises(ValidationError):
        ManualMatch.model_validate({"max_difference_minor": -1})
    spec = MATCH_SETS[0].model_dump(mode="json")
    spec["manual_match"] = {"max_difference_minor": 500, "one_currency": False, "second_person": "always"}
    assert MatchSet.model_validate(spec).manual_match.second_person == "always"
