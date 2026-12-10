"""What the matching builders offer (Stage 15c): the landing tables a data source can read, the canonical fields it
maps them to, the rule language's functions, and the choices of every part of a match set, all from the contracts, so
neither the UI nor an API client hard-codes them. It changes only with a release, so it is computed once.
"""

from __future__ import annotations

from functools import cache
from typing import Any, Final, get_args

from close_contracts.binding import ITEM_FIELD_TYPES, REQUIRED_FIELDS, dsl_type
from close_contracts.config.data_source import UPLOADS, SignConvention
from close_contracts.config.match_set import (
    CALENDAR,
    STAND_IN_RULE_KINDS,
    Ambiguity,
    AmountTolerance,
    CurrencyRule,
    DateWindow,
    Outcome,
    Role,
    RuleKind,
    Schedule,
    SignRule,
    TextMatch,
)
from close_contracts.default_sources import IDENTITY_KEYS
from close_contracts.dsl.functions import DATE_FORMATS, FUNCTIONS, TIMESTAMP_FORMATS
from close_contracts.enums import Schema
from close_contracts.table_schemas import REGISTRY

CONDITIONS: Final = ("key_equals", "text", "date_window", "amount", "sign", "currency", "expression")


def _choices(model: Any, field: str) -> list[str]:
    """The values a ``Literal`` field of a contracts model takes."""
    annotation = model.model_fields[field].annotation
    found = [a for a in get_args(annotation) if isinstance(a, str)]
    if not found:  # Optional[Literal[...]]
        found = [a for arg in get_args(annotation) for a in get_args(arg) if isinstance(a, str)]
    return found


def functions() -> list[dict[str, Any]]:
    """The rule language's functions and their signatures (journaling's catalog offers the same, Stage 16e)."""
    return [
        {
            "name": name,
            "signatures": [
                {
                    "params": [str(t) for t in s.params],
                    "returns": str(s.returns),
                    "variadic": s.variadic,
                    "literal": sorted(s.literal),
                }
                for s in signatures
            ],
        }
        for name, signatures in sorted(FUNCTIONS.items())
    ]


@cache
def catalog() -> dict[str, Any]:
    tables = []
    for table, schema in sorted(REGISTRY.items(), key=lambda kv: kv[0].key):
        if table.schema != Schema.LANDING or table.key == UPLOADS:
            continue  # an upload source's rows: read through its file layout, never as a table (Stage 15e-1)
        columns = [
            {"name": c.name, "type": str(dsl_type(c.type)), "nullable": c.nullable}
            for c in schema.columns
            if dsl_type(c.type) is not None
        ]
        tables.append({"table": table.key, "columns": columns, "identity_hint": list(IDENTITY_KEYS.get(table.key, ()))})
    return {
        "landing_tables": tables,
        "item_fields": [
            {"name": name, "type": str(kind), "required": name in REQUIRED_FIELDS}
            for name, kind in ITEM_FIELD_TYPES.items()
        ],
        "functions": functions(),
        "roles": [r.value for r in Role],
        "rule_kinds": [{"kind": k.value, "stand_in": k in STAND_IN_RULE_KINDS} for k in RuleKind],
        "outcomes": [o.value for o in Outcome],
        "ambiguity": [a.value for a in Ambiguity],
        "conditions": list(CONDITIONS),
        "text_ops": _choices(TextMatch, "op"),
        "text_algorithms": _choices(TextMatch, "algorithm"),
        "date_units": _choices(DateWindow, "unit"),
        "amount_modes": _choices(AmountTolerance, "mode"),
        "sign_modes": _choices(SignRule, "mode"),
        "currency_modes": _choices(CurrencyRule, "mode"),
        "schedule_modes": _choices(Schedule, "mode"),
        "sign_conventions": [s.value for s in SignConvention],
        "date_formats": sorted(DATE_FORMATS),
        "timestamp_formats": sorted(TIMESTAMP_FORMATS),
        "calendar_pattern": CALENDAR,
    }
