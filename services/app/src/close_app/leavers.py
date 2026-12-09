"""Leavers (Stage 13c, ADR-0029): people who no longer sign in, or whom the workspace no longer lists.

Databricks deactivates or removes a person when the identity provider says so, but that doesn't end what the app
granted them. Roles held through groups end on their own: a person's groups stand a day at most after their last read
(ADR-0028). Grants of the person's own are the app's to end, by a reviewer, so this module only finds and marks:

- **dormant:** no request for ``dormant_days`` (45 by default), from the people directory's last sign-in day;
- **gone:** the workspace's users, read once a day with the app's own identity (SCIM ``Users``: its service principal
  on Databricks, the jobs client locally), list the person as inactive, or not at all. Without the permission to read
  users, only dormant people are found, and ``workspace_directory`` says so.

A scan that would mark more than a fifth of the people with grants gone at once marks nobody: a directory that seems
to have lost that many people is more likely misread than emptied, and reminders skip gone people.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, Final, Protocol

from sqlalchemy import Connection, Engine, text

from close_app import audit

log = logging.getLogger(__name__)

MAX_NEW_GONE_FRACTION: Final = 0.2  # of the people with grants of their own, in one scan
MIN_NEW_GONE_GUARD: Final = 5  # below this many, a scan always marks what it finds
USERS_PAGE: Final = 1000  # users per page of the workspace's list


class DirectoryUnavailableError(RuntimeError):
    """The workspace's users couldn't be read: not permitted, unreachable, or not a list of users."""


class Directory(Protocol):
    def users(self) -> dict[str, bool]:
        """Every user the workspace lists, by user name (case folded), and whether each is active."""
        ...


class DatabricksDirectory:
    """The workspace's users, read with the app's own identity through the Databricks SDK."""

    def __init__(self, client: Callable[[], Any]) -> None:
        self._client = client  # makes a WorkspaceClient with the app's own credentials

    def users(self) -> dict[str, bool]:
        try:  # the SDK's errors are OSErrors, as are the network's
            listed = self._client().users.list(attributes="userName,active", count=USERS_PAGE)
            return {u.user_name.casefold(): u.active is not False for u in listed if u.user_name}
        except (OSError, ValueError) as exc:
            raise DirectoryUnavailableError(f"{type(exc).__name__}: {str(exc)[:200]}") from None


_GRANTEES: Final = text(
    "SELECT p.user_id, p.email, p.gone_reason FROM people p WHERE EXISTS "
    "(SELECT 1 FROM role_assignments r WHERE r.user_id = p.user_id AND r.revoked_at IS NULL) ORDER BY p.user_id"
)
_MARK: Final = text(
    "UPDATE people SET gone_since = clock_timestamp(), gone_reason = :why WHERE user_id = :u "
    "AND gone_reason IS DISTINCT FROM :why"
)
_CLEAR: Final = text(
    "UPDATE people SET gone_since = NULL, gone_reason = NULL WHERE user_id = :u AND gone_since IS NOT NULL"
)
_RECORD: Final = text(
    "INSERT INTO workspace_directory (id, readable, users, detail, checked_at) "
    "VALUES (1, :ok, :n, :detail, clock_timestamp()) ON CONFLICT (id) DO UPDATE SET readable = EXCLUDED.readable, "
    "users = EXCLUDED.users, detail = EXCLUDED.detail, checked_at = EXCLUDED.checked_at"
)


def _record(tx: Connection, *, ok: bool, users: int | None, detail: str) -> None:
    tx.execute(_RECORD, {"ok": ok, "n": users, "detail": detail[:500]})


def scan(engine: Engine, directory: Directory | None) -> int:
    """Mark the people with grants of their own whom the workspace lists as inactive or not at all, and clear those it
    lists as active again. Each newly marked person is an audit event. Returns how many were newly marked."""
    if directory is None:
        with engine.begin() as tx:
            _record(tx, ok=False, users=None, detail="no workspace directory configured")
        return 0
    try:
        users = {name.casefold(): active for name, active in directory.users().items()}  # user names fold case
    except DirectoryUnavailableError as exc:
        log.warning("the workspace's users couldn't be read (%s): only dormant people are found", exc)
        with engine.begin() as tx:
            _record(tx, ok=False, users=None, detail=str(exc))
        return 0
    with engine.begin() as tx:
        grantees = tx.execute(_GRANTEES).all()
        marked = {str(r.user_id): r.gone_reason for r in grantees}  # what each is marked now
        found: dict[str, str | None] = {}
        for row in grantees:
            active = users.get(str(row.email).casefold())
            found[str(row.user_id)] = None if active else ("unknown" if active is None else "inactive")
        newly = {u: why for u, why in found.items() if why is not None and why != marked[u]}
        if len(newly) > max(MIN_NEW_GONE_GUARD, MAX_NEW_GONE_FRACTION * len(grantees)):
            detail = f"refused to mark {len(newly)} of {len(grantees)} people gone at once: read again tomorrow"
            log.warning("leavers: %s", detail)
            _record(tx, ok=True, users=len(users), detail=detail)
            return 0
        for user_id, why in found.items():
            if why is None and marked[user_id] is not None:  # listed again: only the marked need a write
                tx.execute(_CLEAR, {"u": user_id})
            elif user_id in newly:
                tx.execute(_MARK, {"u": user_id, "why": why})
                event = audit.Event("system", "access.person_gone", target=f"person:{user_id}", payload={"why": why})
                audit.append(tx, event, None)
        _record(tx, ok=True, users=len(users), detail=f"{len(newly)} newly gone")
    return len(newly)


DORMANT_DAYS: Final = 45  # the setting's default (CLOSE_LEAVERS_DORMANT_DAYS)


def marks(row: Any, *, dormant_days: int = DORMANT_DAYS, today: date | None = None) -> dict[str, Any]:
    """A grant's grantee as a leaver: ``gone`` when the workspace lists them as inactive or not at all; ``dormant``
    when their last request (or, never seen, their grant) is more than ``dormant_days`` old; else none. The row has a
    grant's ``granted_at`` and, from the people directory, ``last_seen_on``, ``seen_since`` (the day its row last
    changed) and ``gone_reason``."""
    today = today or datetime.now(UTC).date()
    last_seen = row.get("last_seen_on") or row.get("seen_since")  # before 13c, the directory's last change
    gone = row.get("gone_reason")
    since = last_seen or (row["granted_at"].date() if row.get("granted_at") else today)
    leaver = "gone" if gone else ("dormant" if (today - since).days > dormant_days else None)
    return {"last_seen_on": last_seen.isoformat() if last_seen else None, "leaver": leaver, "gone_reason": gone}
