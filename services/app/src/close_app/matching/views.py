"""Saved views of the matching workspace (Stage 15d, ADR-0036).

A view is one person's, in a match set and an entity: a name, and for each side its filters, sort and columns. Its
owner may share it with everyone who reads the match set's results in the entity; sharing needs ``matching.command``
or ``matching.approve`` there, and only the owner changes or removes a view. A person keeps at most 50 views of a
match set in an entity. A list gives the caller's own and the shared ones, by name. Saving, changing and removing a
view are audit events.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Final
from uuid import UUID

from sqlalchemy import Connection, RowMapping, text

from close_app import audit
from close_app.api_models import ViewSpec
from close_app.errors import Problem
from close_app.guard import not_found
from close_app.identity import Principal

PER_PERSON: Final = 50  # one person's views of a match set in an entity
LISTED: Final = 250  # a list: one's own and the shared ones, the first by name

_LIST: Final = text(
    "SELECT * FROM matching_views WHERE match_set_id = :ms AND entity_id = :e AND (owner = :me OR shared) "
    "ORDER BY lower(name), name, view_id LIMIT :n"
)
_MINE: Final = text("SELECT count(*) FROM matching_views WHERE match_set_id = :ms AND entity_id = :e AND owner = :me")
_NAMED: Final = text(
    "SELECT view_id FROM matching_views WHERE match_set_id = :ms AND entity_id = :e AND owner = :me AND name = :name"
)
_LOCK: Final = text("SELECT pg_advisory_xact_lock(hashtextextended('matching_views:' || :key, 0))")
_INSERT: Final = text(
    "INSERT INTO matching_views (view_id, match_set_id, entity_id, owner, name, shared, spec) "
    "VALUES (:id, :ms, :e, :me, :name, :shared, CAST(:spec AS jsonb)) RETURNING *"
)
_ONE: Final = text("SELECT * FROM matching_views WHERE view_id = :id")
_ONE_LOCKED: Final = text("SELECT * FROM matching_views WHERE view_id = :id FOR UPDATE")
_UPDATE: Final = text(
    "UPDATE matching_views SET name = :name, shared = :shared, spec = CAST(:spec AS jsonb), "
    "updated_at = clock_timestamp(), row_version = row_version + 1 WHERE view_id = :id RETURNING *"
)
_DELETE: Final = text("DELETE FROM matching_views WHERE view_id = :id")


def target(view_id: UUID | str) -> str:
    return f"matching_view:{view_id}"


def etag(row: RowMapping) -> str:
    return f'"{row["row_version"]}"'


def plain(row: RowMapping) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, UUID):
            out[k] = str(v)
        else:
            out[k] = v
    out["etag"] = etag(row)
    return out


def listed(conn: Connection, match_set_id: str, entity_id: str, p: Principal) -> list[RowMapping]:
    bound = {"ms": match_set_id, "e": entity_id, "me": p.user_id, "n": LISTED}
    return list(conn.execute(_LIST, bound).mappings())


def one(conn: Connection, view_id: UUID, p: Principal, *, lock: bool = False) -> RowMapping:
    """The view, if the caller may see it: their own, or a shared one in an entity they read (a 404 otherwise)."""
    row = conn.execute(_ONE_LOCKED if lock else _ONE, {"id": view_id}).mappings().first()
    if row is None or (row["owner"] != p.user_id and not row["shared"]) or row["entity_id"] not in p.entities:
        raise not_found(target(view_id))
    return row


def owned(row: RowMapping, p: Principal) -> None:
    """Only a view's owner changes or removes it (a 403 for anyone else who sees it)."""
    if row["owner"] != p.user_id:
        raise Problem(403, "Only its owner changes a view", f"the view is {row['owner']}'s", kind="forbidden")


def _named(tx: Connection, row_or_key: dict[str, Any], name: str, *, but: UUID | None = None) -> None:
    found = tx.execute(_NAMED, {**row_or_key, "name": name}).scalar()
    if found is not None and found != but:
        raise Problem(409, "A view of yours has that name", f"{name!r}: choose another name", kind="conflict")


def save(
    tx: Connection,
    *,
    p: Principal,
    match_set_id: str,
    entity_id: str,
    name: str,
    shared: bool,
    spec: ViewSpec,
    request_id: str | None,
) -> RowMapping:
    """Save a new view of the caller's: refused (409) when one of theirs has the name, or when they keep 50."""
    key = {"ms": match_set_id, "e": entity_id, "me": p.user_id}
    tx.execute(_LOCK, {"key": f"{match_set_id}.{entity_id}.{p.user_id}"})  # one save of a person's at a time
    if int(tx.execute(_MINE, key).scalar_one()) >= PER_PERSON:
        raise Problem(
            409,
            "Too many views",
            f"you keep {PER_PERSON} views of {match_set_id} in {entity_id}: remove one first",
            kind="conflict",
        )
    _named(tx, key, name)
    row = (
        tx.execute(
            _INSERT,
            {**key, "id": uuid.uuid4(), "name": name, "shared": shared, "spec": spec.model_dump_json()},
        )
        .mappings()
        .one()
    )
    _audit(tx, p, row, "matching.view.save", request_id)
    return row


def change(
    tx: Connection,
    row: RowMapping,
    *,
    p: Principal,
    name: str,
    shared: bool,
    spec: ViewSpec,
    request_id: str | None,
) -> RowMapping:
    owned(row, p)
    key = {"ms": row["match_set_id"], "e": row["entity_id"], "me": p.user_id}
    tx.execute(_LOCK, {"key": f"{row['match_set_id']}.{row['entity_id']}.{p.user_id}"})
    _named(tx, key, name, but=row["view_id"])
    bound = {"id": row["view_id"], "name": name, "shared": shared, "spec": spec.model_dump_json()}
    new = tx.execute(_UPDATE, bound).mappings().one()
    _audit(tx, p, new, "matching.view.change", request_id)
    return new


def remove(tx: Connection, row: RowMapping, *, p: Principal, request_id: str | None) -> dict[str, Any]:
    owned(row, p)
    tx.execute(_DELETE, {"id": row["view_id"]})
    _audit(tx, p, row, "matching.view.remove", request_id)
    return {"view_id": str(row["view_id"]), "removed": True}


def _audit(tx: Connection, p: Principal, row: RowMapping, action: str, request_id: str | None) -> None:
    audit.append(
        tx,
        audit.Event(
            p.user_id,
            action,
            entity_ids=(str(row["entity_id"]),),
            target=target(row["view_id"]),
            payload={"match_set_id": row["match_set_id"], "name": row["name"], "shared": row["shared"]},
        ),
        request_id,
    )
