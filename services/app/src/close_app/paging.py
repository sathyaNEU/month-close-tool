"""Keyset paging for the app's lists (Stage 9a): opaque cursors bound to the caller and the query.

A cursor holds the position of a page's last row and a fingerprint of who asked and what for. Sent back with other
filters, or by someone else, it is refused rather than giving a page of a different list. It grants nothing: every
page is read with the caller's own entity filter, so an edited cursor only moves within what the caller may see.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Final

from sqlalchemy import Connection, RowMapping, text

from close_app.errors import Problem

MAX_CURSOR: Final = 512  # characters
MAX_SEARCH: Final = 100  # characters of a list's search text (Stage 12a)


def fingerprint(user_id: str, query: dict[str, Any]) -> str:
    canonical = json.dumps({"u": user_id, "q": query}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:24]


def encode(position: dict[str, Any], fp: str) -> str:
    raw = json.dumps({"f": fp, "p": position}, sort_keys=True, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode(cursor: str, fp: str) -> dict[str, Any]:
    """The position a cursor holds, or a 422 if it isn't one of this caller's cursors for this query."""
    if len(cursor) > MAX_CURSOR:
        raise invalid("it is too long")
    try:
        body = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise invalid("it can't be read") from None
    if not isinstance(body, dict) or not isinstance(body.get("p"), dict):
        raise invalid("it can't be read")
    if body.get("f") != fp:
        raise invalid("it belongs to another list or another person")
    position: dict[str, Any] = body["p"]
    return position


def invalid(why: str) -> Problem:
    issue = {"code": "invalid_cursor", "path": "/cursor", "message": f"the cursor isn't valid: {why}"}
    return Problem(422, "The cursor isn't valid", "start again from the first page", kind="validation-failed",
                   issues=[issue])  # fmt: skip


def position(cursor: str | None, fp: str, **kinds: type) -> dict[str, Any] | None:
    """Stage 12a: the position a cursor holds, each named field of its kind; None without a cursor."""
    if cursor is None:
        return None
    at = decode(cursor, fp)
    if set(at) != set(kinds) or not all(isinstance(at[k], kind) for k, kind in kinds.items()):
        raise invalid("it can't be read")
    return at


def page[Row](
    rows: Sequence[Row], limit: int, fp: str, key: Callable[[Row], Mapping[str, Any]]
) -> tuple[list[Row], str | None]:
    """A page of at most ``limit`` rows from a query that asked for ``limit + 1``, and the cursor after it when
    more follow."""
    shown = list(rows[:limit])
    return shown, (encode(dict(key(shown[-1])), fp) if len(rows) > limit else None)


def like(text: str) -> str:
    """A search text as an ILIKE pattern that matches it anywhere, its own wildcards taken literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# Stage 12a: the lists of runs, newest first by when they were asked for, then by id.
_RECENT: Final = {
    "posting_runs": "SELECT * FROM posting_runs WHERE entity_id = ANY (:e)",
    "journaling_runs": "SELECT * FROM journaling_runs WHERE entity_id = ANY (:e)",
    "supporting_runs": "SELECT * FROM supporting_runs WHERE entity_id = ANY (:e)",
    "matching_runs": (  # Stage 15a: of one match set, or of every one
        "SELECT * FROM matching_runs WHERE entity_id = ANY (:e) AND (CAST(:ms AS text) IS NULL OR match_set_id = :ms)"
    ),
    "pii_erasures": "SELECT * FROM pii_erasures WHERE true",
    "journal_rule_runs": (  # Stage 16b: a rule's runs
        "SELECT * FROM journal_rule_runs WHERE entity_id = ANY (:e) AND rule_id = :r"
    ),
}
_AFTER_RECENT: Final = (
    " AND (requested_at < CAST(:ct AS timestamptz) "
    "OR (requested_at = CAST(:ct AS timestamptz) AND run_id > CAST(:ci AS uuid)))"
)


def recent(
    conn: Connection, table: str, params: Mapping[str, Any], *, fp: str, limit: int, cursor: str | None
) -> tuple[list[RowMapping], str | None]:
    """A page of a table's runs, newest first, and the cursor after it when more follow."""
    at = position(cursor, fp, t=str, i=str)
    sql, bound = _RECENT[table], {**params, "n": limit + 1}
    if at is not None:
        sql, bound = sql + _AFTER_RECENT, bound | {"ct": at["t"], "ci": at["i"]}
    rows = conn.execute(text(sql + " ORDER BY requested_at DESC, run_id LIMIT :n"), bound).mappings().all()
    return page(rows, limit, fp, lambda r: {"t": r["requested_at"].isoformat(), "i": str(r["run_id"])})
