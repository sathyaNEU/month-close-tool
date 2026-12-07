"""Reference normalization in pure Python: landing rows to canonical items through a bound data source.

It is the oracle for the Spark normalize job. Each row the source's filter keeps is mapped with the DSL
interpreter; a row the mapping cannot evaluate is counted as rejected, never dropped silently. The item id is
a hash of the data source and the row's identity key, so the same source row is always the same item.

The platform deduplicates by source identity, never by content (ADR-0012): a row delivered twice is one row,
and a copy under a new identity is a duplicate to surface. Two different rows under one identity fail the run
(:class:`IdentityConflictError`): nothing says which is right, and taking both would count the row twice.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from close_contracts.binding import BoundSource
from close_contracts.calendar import BusinessCalendar
from close_contracts.default_sources import source_key
from close_contracts.dsl import DslEvalError, evaluate
from close_contracts.ids import hash_id


class IdentityConflictError(ValueError):
    """Two rows share a source identity but differ: nothing says which is right, so the run fails."""


def unique_by_identity(
    rows: Iterable[Mapping[str, Any]], identity_key: Sequence[str], table: str
) -> Iterator[tuple[str, Mapping[str, Any]]]:
    """Each row once, with its source key, in first-seen order: an identical copy collapses into the first."""
    seen: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        key = source_key([row[k] for k in identity_key])
        first = seen.get(key)
        if first is None:
            seen[key] = row
            yield key, row
        elif dict(first) != dict(row):
            raise IdentityConflictError(f"{table} has two different rows with the identity {key}")


@dataclass(frozen=True)
class Item:
    item_id: str
    source_id: str
    source_key: str
    fields: dict[str, Any]


@dataclass
class Normalized:
    items: list[Item] = field(default_factory=list)
    excluded: int = 0
    rejected: list[tuple[str, str]] = field(default_factory=list)  # (source key, reason)


def normalize(
    bound: BoundSource, rows: Iterable[Mapping[str, Any]], calendars: Mapping[str, BusinessCalendar] | None = None
) -> Normalized:
    source = bound.source
    out = Normalized()
    for key, row in unique_by_identity(rows, source.identity_key, source.landing_table):
        if bound.filter is not None and evaluate(bound.filter, row, calendars=calendars) is not True:
            out.excluded += 1
            continue
        try:
            mapped = {name: evaluate(ir, row, calendars=calendars) for name, ir in bound.mapping.items()}
        except DslEvalError as exc:
            out.rejected.append((key, str(exc)))
            continue
        if any(mapped.get(f) is None for f in ("entity_id", "currency", "amount_minor", "transaction_date")):
            out.rejected.append((key, "a required field is null"))
            continue
        out.items.append(Item(hash_id("item", source.source_id, key), source.source_id, key, mapped))
    return out
