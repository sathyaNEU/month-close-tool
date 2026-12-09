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
from typing import Any, Final

from close_app.errors import Problem

MAX_CURSOR: Final = 512  # characters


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
