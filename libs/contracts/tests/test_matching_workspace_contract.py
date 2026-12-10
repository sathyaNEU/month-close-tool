"""The matching workspace's columns, as a match set configures them (Stage 15d)."""

from __future__ import annotations

from typing import Any, get_args

import pytest
from pydantic import ValidationError

from close_contracts.config.match_set import MatchSet, WorkspaceField
from close_contracts.table_schemas import ITEM_FIELD_NAMES
from close_contracts.templates import MATCH_SETS


def test_the_workspace_shows_the_fields_the_results_carry() -> None:
    """Every canonical item field but the entity (the workspace's own), and the item's status."""
    assert set(get_args(WorkspaceField)) == {"status", *ITEM_FIELD_NAMES} - {"entity_id"}


def _columns(role: str, *fields: str) -> dict[str, Any]:
    return {"role": role, "fields": list(fields)}


def test_a_match_sets_workspace_columns_name_each_bound_side_once() -> None:
    spec = MATCH_SETS[0].model_dump(mode="json")
    roles = [b["role"] for b in spec["sources"]]
    good = spec | {
        "workspace_columns": [
            _columns(roles[0], "transaction_date", "reference", "amount_minor", "currency"),
            _columns(roles[1], "value_date", "description", "amount_minor"),
        ]
    }
    made = MatchSet.model_validate(good)
    assert [(c.role.value, c.fields[0]) for c in made.workspace_columns] == [
        (roles[0], "transaction_date"),
        (roles[1], "value_date"),
    ]
    assert MATCH_SETS[0].workspace_columns == ()  # the default columns, chosen by the workspace
    unbound = next(r for r in ("a", "b", "c") if r not in roles)
    side = "name each bound side once at most"
    bad = [
        (side, good | {"workspace_columns": [_columns(roles[0], "reference"), _columns(roles[0], "amount_minor")]}),
        (side, good | {"workspace_columns": [_columns(unbound, "reference")]}),
        ("names a column twice", good | {"workspace_columns": [_columns(roles[0], "reference", "reference")]}),
        ("literal_error", good | {"workspace_columns": [_columns(roles[0], "entity_id")]}),
        ("too_short", good | {"workspace_columns": [_columns(roles[0])]}),
    ]
    for message, spec_ in bad:
        with pytest.raises(ValidationError) as caught:
            MatchSet.model_validate(spec_)
        assert message in str(caught.value) or message in {e["type"] for e in caught.value.errors()}, message
