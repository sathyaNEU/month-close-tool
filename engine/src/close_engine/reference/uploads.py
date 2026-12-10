"""Uploaded rows (Stage 15e-1, ADR-0037): an upload source's rows as a matching run reads them.

``landing.matching_uploads`` holds every upload source's rows, each row's values by column name as canonical JSON
text (:data:`close_contracts.table_schemas.UPLOAD_TABLES`). A run reads its source's rows of every entity, keeps
each identity's latest upload (by when it was uploaded, then the upload, then the line), and types each value by the
source's file layout: text as it is, an amount as an exact decimal, a date, a whole number. The entity is the
upload's, and comes first in each row's identity, so two entities' rows never share an item.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from close_contracts.config.data_source import UPLOAD_ENTITY, DataSource, FileColumn


def keyed(source: DataSource) -> DataSource:
    """The source as a run identifies its rows: an upload source's rows by their entity first, then its key."""
    if source.kind != "upload" or source.identity_key[:1] == (UPLOAD_ENTITY,):
        return source
    return source.model_copy(update={"identity_key": (UPLOAD_ENTITY, *source.identity_key)})


def typed(column: FileColumn, text: Any) -> Any:
    """A value as the file layout types it; None for one the row leaves empty."""
    if text is None or text == "":
        return None
    value = str(text)
    if column.type == "amount":
        return Decimal(value)
    if column.type == "date":
        return date.fromisoformat(value)
    if column.type == "integer":
        return int(value)
    return value


def upload_rows(source: DataSource, rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The source's uploaded rows, of every entity, typed by its file layout: each identity's latest upload, in the
    order of their identities."""
    latest: dict[tuple[Any, ...], tuple[tuple[Any, ...], Mapping[str, Any], dict[str, Any]]] = {}
    for row in rows:
        if row["source_id"] != source.source_id:
            continue
        values: dict[str, Any] = json.loads(row["row_values"])
        identity = (row["entity_id"], *(values.get(c) for c in source.identity_key))
        order = (row["uploaded_at"], row["upload_id"], row["row_number"])
        held = latest.get(identity)
        if held is None or order > held[0]:
            latest[identity] = (order, row, values)
    out = [
        {UPLOAD_ENTITY: row["entity_id"], **{c.name: typed(c, values.get(c.name)) for c in source.file_columns}}
        for _, row, values in latest.values()
    ]
    order_by = keyed(source).identity_key
    return sorted(out, key=lambda r: tuple("" if r[k] is None else str(r[k]) for k in order_by))
