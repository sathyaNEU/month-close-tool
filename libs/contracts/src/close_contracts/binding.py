"""Binding a data source: typecheck its filter and mapping against the landing and canonical schemas.

A data source is only usable once every mapped expression types against the landing table's columns (an upload
source's: its file layout, Stage 15e-1) and produces the canonical field's type, the required fields are all mapped,
and the identity key names real columns. Binding returns the IR the normalizer runs (Stage 3), or raises with every
problem at once.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final

from close_contracts.config.data_source import UPLOAD_ENTITY, DataSource, is_registered
from close_contracts.dsl.ast import DslType
from close_contracts.dsl.ir import Ir
from close_contracts.dsl.typecheck import DslTypeError, Issue, typecheck
from close_contracts.table_schemas import MATCH_TABLES, REGISTRY, TableSchema

_DSL_TYPES: Final = {
    "string": DslType.STRING,
    "bigint": DslType.BIGINT,
    "int": DslType.BIGINT,
    "boolean": DslType.BOOLEAN,
    "date": DslType.DATE,
    "timestamp": DslType.TIMESTAMP,
}
REQUIRED_FIELDS: Final = ("entity_id", "currency", "amount_minor", "transaction_date")


def dsl_type(spark_type: str) -> DslType | None:
    """The DSL type of a stored column type (None for types the DSL cannot read, such as maps)."""
    if spark_type.startswith("decimal("):
        return DslType.DECIMAL
    return _DSL_TYPES.get(spark_type)


def dsl_schema(schema: TableSchema) -> dict[str, DslType]:
    out = {}
    for column in schema.columns:
        type_ = dsl_type(column.type)
        if type_ is not None:
            out[column.name] = type_
    return out


def _item_field_types() -> dict[str, DslType]:
    versions = next(t for t in MATCH_TABLES if t.table.name == "item_versions")
    from close_contracts.table_schemas import ITEM_FIELD_NAMES

    types = dsl_schema(versions)
    return {name: types[name] for name in ITEM_FIELD_NAMES}


ITEM_FIELD_TYPES: Final = _item_field_types()


@dataclass(frozen=True)
class BoundSource:
    source: DataSource
    mapping: dict[str, Ir]
    filter: Ir | None


UPLOAD_TYPES: Final = {
    "text": DslType.STRING,
    "amount": DslType.DECIMAL,
    "date": DslType.DATE,
    "integer": DslType.BIGINT,
}


_REGISTERED_TYPES: Final = {
    **_DSL_TYPES,
    "tinyint": DslType.BIGINT,
    "smallint": DslType.BIGINT,
    "integer": DslType.BIGINT,
    "long": DslType.BIGINT,
    "timestamp_ntz": DslType.TIMESTAMP,
}


def registered_type(column_type: str) -> DslType | None:
    """The DSL type of a registered table's column, as the workspace names its type (Stage 15e-2): None for one the
    DSL can't read, floating point included, which never carries money."""
    found = column_type.strip().lower()
    if found.startswith("decimal(") or found == "decimal":
        return DslType.DECIMAL
    return _REGISTERED_TYPES.get(found)


def registered_columns(columns: Iterable[Mapping[str, Any]]) -> dict[str, DslType]:
    """A registered table's columns (each a name and a type) as the DSL reads them, those it can't read left out."""
    out: dict[str, DslType] = {}
    for column in columns:
        type_ = registered_type(str(column["type"]))
        if type_ is not None:
            out[str(column["name"])] = type_
    return out


def source_columns(source: DataSource, registered: Mapping[str, DslType] | None = None) -> dict[str, DslType] | None:
    """The columns a data source's expressions read: its landing table's; an upload source's file layout and the
    entity of the upload (Stage 15e-1); or a registered table's, as ``registered`` gives them (Stage 15e-2). None
    when the table is neither a landing table nor given."""
    if source.kind == "upload":
        return {UPLOAD_ENTITY: DslType.STRING, **{c.name: UPLOAD_TYPES[c.type] for c in source.file_columns}}
    if is_registered(source.landing_table):
        return None if registered is None else dict(registered)
    table = next((t for t in REGISTRY if t.key == source.landing_table), None)
    return None if table is None else dsl_schema(REGISTRY[table])


def bind(source: DataSource, registered: Mapping[str, DslType] | None = None) -> BoundSource:
    """Typecheck the source; ``registered`` gives a registered table's columns (Stage 15e-2)."""
    columns = source_columns(source, registered)
    if columns is None:
        raise DslTypeError([Issue("unknown_table", "/landing_table", f"{source.landing_table} is not registered")])
    issues: list[Issue] = []
    missing_key = [c for c in source.identity_key if c not in columns]
    if missing_key:
        issues.append(Issue("unknown_column", "/identity_key", f"identity key columns not in the table: {missing_key}"))
    missing = [f for f in REQUIRED_FIELDS if f not in source.mapping]
    if missing:
        issues.append(Issue("missing_field", "/mapping", f"required fields are not mapped: {missing}"))
    mapping: dict[str, Ir] = {}
    for field, expr in source.mapping.items():
        expected = ITEM_FIELD_TYPES.get(field)
        if expected is None:
            issues.append(Issue("unknown_field", f"/mapping/{field}", f"{field} is not a canonical item field"))
            continue
        try:
            mapping[field] = typecheck(expr, columns, expect=expected)
        except DslTypeError as exc:
            issues.extend(Issue(i.code, f"/mapping/{field}{i.path}", i.message) for i in exc.issues)
    filter_ir = None
    if source.filter is not None:
        try:
            filter_ir = typecheck(source.filter, columns, expect=DslType.BOOLEAN)
        except DslTypeError as exc:
            issues.extend(Issue(i.code, f"/filter{i.path}", i.message) for i in exc.issues)
    if issues:
        raise DslTypeError(issues)
    return BoundSource(source, mapping, filter_ir)
