"""What the journaling builders offer and pick from (Stage 16e, ADR-0044).

- **The catalog** (:func:`catalog`) comes from the contracts, so neither the UI nor an API client hard-codes it. It
  changes only with a release, so it is computed once. It holds:
  - the landing tables an event type may read: every one but matching's uploads. Each comes with its columns' types
    in the rule language, and the identity key a lookup into it names (none: it can't be looked up);
  - an event's standard fields, their types and which every source maps, and the types of its declared amounts
    (whole minor units) and attributes (text);
  - what a definition's expressions read besides an event's fields: its code and the policy switches;
  - the functions, the sides, the limits and the forms of ids, codes, names and accounts;
  - the period statuses that take automated entries, and those that don't.
- **The setup** (:func:`setup`) is what the builders pick from: the latest live version of each event type, account
  mapping and definition, and the chart and the dimension set, as the server's save checks see them
  (``journal_configs.context``). It reads up to :data:`MAX_EACH` of each kind, by id, and says how many there are.
"""

from __future__ import annotations

from functools import cache
from typing import Any, Final, Literal, get_args

from pydantic import BaseModel
from sqlalchemy import Connection, text

from close_app.journal_configs import LIVE
from close_app.journals.store import TAKES_AUTOMATED
from close_app.matching.catalog import functions
from close_contracts.binding import dsl_type
from close_contracts.config.data_source import UPLOADS
from close_contracts.config.envelope import SLUG, ConfigKind
from close_contracts.config.journal_validate import POLICY_FIELDS, STANDARD_TYPES, field_types
from close_contracts.config.journaling import (
    ACCOUNT_CODE,
    EVENT_CODE,
    NAME,
    REQUIRED_FIELDS,
    STANDARD_FIELDS,
    AccountMapping,
    AccountRef,
    AutoJournalDefinition,
    EventSource,
    EventType,
    LineTemplate,
)
from close_contracts.default_sources import IDENTITY_KEYS
from close_contracts.dsl import DslType
from close_contracts.enums import Schema
from close_contracts.table_schemas import REGISTRY

MAX_EACH: Final = 1_000
PERIOD_STATUSES: Final = ("open", "soft_closed", "closed", "locked")  # migration 0008's check
_LATEST: Final = text(
    "SELECT DISTINCT ON (config_id) config_id, version, status, spec FROM config_versions "
    "WHERE kind = :k AND status = ANY (:live) ORDER BY config_id, version DESC LIMIT :n"
)
_COUNT: Final = text("SELECT count(DISTINCT config_id) FROM config_versions WHERE kind = :k AND status = ANY (:live)")


def _bound(model: type[BaseModel], field: str, which: Literal["min_length", "max_length"] = "max_length") -> int:
    """A length bound a contracts model puts on one of its fields."""
    for found in model.model_fields[field].metadata:
        value = getattr(found, which, None)
        if isinstance(value, int):
            return value
    raise LookupError(f"{model.__name__}.{field} has no {which}")


def _field(name: str, kind: DslType) -> dict[str, Any]:
    return {"name": name, "type": str(kind), "required": name in REQUIRED_FIELDS}


@cache
def catalog() -> dict[str, Any]:
    tables = []
    for table, schema in sorted(REGISTRY.items(), key=lambda kv: kv[0].key):
        if table.schema != Schema.LANDING or table.key == UPLOADS:
            continue  # matching's uploads are files people upload for matching, not events
        columns = [
            {"name": c.name, "type": str(dsl_type(c.type)), "nullable": c.nullable}
            for c in schema.columns
            if dsl_type(c.type) is not None
        ]
        tables.append({"table": table.key, "columns": columns, "identity_key": list(IDENTITY_KEYS.get(table.key, ()))})
    return {
        "landing_tables": tables,
        "event_fields": [_field(name, STANDARD_TYPES[name]) for name in STANDARD_FIELDS],
        "amount_type": str(DslType.BIGINT),
        "attribute_type": str(DslType.STRING),
        "rule_fields": [_field(name, DslType.STRING) for name in ("event_type", *POLICY_FIELDS)],
        "functions": functions(),
        "sides": list(get_args(LineTemplate.model_fields["side"].annotation)),
        "limits": {
            "sources": _bound(EventType, "sources"),
            "lookups": _bound(EventSource, "lookups"),
            "amounts": _bound(EventType, "amounts"),
            "attributes": _bound(EventType, "attributes"),
            "identities": _bound(EventType, "identities"),
            "event_types": _bound(AutoJournalDefinition, "event_types"),
            "lines_min": _bound(AutoJournalDefinition, "lines", "min_length"),
            "lines_max": _bound(AutoJournalDefinition, "lines"),
            "keys": min(_bound(AccountMapping, "keys"), _bound(AccountRef, "keys")),
            "rows": _bound(AccountMapping, "rows"),
            "description": _bound(EventType, "description"),
            "name": _bound(AutoJournalDefinition, "name"),
        },
        "patterns": {"config_id": SLUG, "event_code": EVENT_CODE, "name": NAME, "account": ACCOUNT_CODE},
        "automated_statuses": [s for s in PERIOD_STATUSES if s in TAKES_AUTOMATED],
        "stopped_statuses": [s for s in PERIOD_STATUSES if s not in TAKES_AUTOMATED],
    }


def _latest(tx: Connection, kind: ConfigKind) -> tuple[list[Any], int]:
    found = list(tx.execute(_LATEST, {"k": kind.value, "live": list(LIVE), "n": MAX_EACH}).mappings())
    total = int(tx.execute(_COUNT, {"k": kind.value, "live": list(LIVE)}).scalar_one())
    return found, total


def _event_type(row: Any) -> dict[str, Any]:
    model = EventType.model_validate(row["spec"])
    return {
        "type_id": model.type_id,
        "version": row["version"],
        "status": row["status"],
        "event_type": model.event_type,
        "description": model.description,
        "fields": [_field(name, kind) for name, kind in field_types(model).items()],
        "sources": [
            {
                "source_id": source["source_id"],
                "landing_table": source["landing_table"],
                "accounting_date": source["mapping"]["accounting_date"],
            }
            for source in row["spec"]["sources"]
        ],
    }


def _mapping(row: Any) -> dict[str, Any]:
    spec = row["spec"]
    return {
        "mapping_id": spec["mapping_id"],
        "version": row["version"],
        "status": row["status"],
        "description": spec["description"],
        "keys": list(spec["keys"]),
        "rows": len(spec["rows"]),
        "default_account": spec.get("default_account"),
    }


def _definition(row: Any) -> dict[str, Any]:
    spec = row["spec"]
    refs = [line["account"] for line in spec["lines"]]
    return {
        "definition_id": spec["definition_id"],
        "version": row["version"],
        "status": row["status"],
        "name": spec["name"],
        "event_types": list(spec["event_types"]),
        "lines": len(spec["lines"]),
        "mappings": sorted({r["mapping"] for r in refs if r.get("mapping") is not None}),
        "accounts": sorted({r["account"] for r in refs if r.get("account") is not None}),
    }


def _first(tx: Connection, kind: ConfigKind) -> Any:
    """The first by id of the latest live versions, as the save checks take it (one is active at a time)."""
    found = tx.execute(_LATEST, {"k": kind.value, "live": list(LIVE), "n": 1}).mappings().first()
    return None if found is None else found["spec"]


def setup(tx: Connection) -> dict[str, Any]:
    event_types, event_types_total = _latest(tx, ConfigKind.EVENT_TYPE)
    mappings, mappings_total = _latest(tx, ConfigKind.ACCOUNT_MAPPING)
    definitions, definitions_total = _latest(tx, ConfigKind.AUTO_JOURNAL_DEFINITION)
    return {
        "event_types": [_event_type(r) for r in event_types],
        "event_types_total": event_types_total,
        "mappings": [_mapping(r) for r in mappings],
        "mappings_total": mappings_total,
        "definitions": [_definition(r) for r in definitions],
        "definitions_total": definitions_total,
        "chart": _first(tx, ConfigKind.CHART_OF_ACCOUNTS),
        "dimensions": _first(tx, ConfigKind.DIMENSION_SET),
    }
