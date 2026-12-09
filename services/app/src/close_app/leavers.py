"""Leavers (Stage 13c, ADR-0029): people who no longer sign in, or whom the workspace no longer lists.

Databricks deactivates or removes a person when the identity provider says so, but that doesn't end what the app
granted them. Roles held through groups end on their own: a person's groups stand a day at most after their last read
(ADR-0028). Grants of the person's own are the app's to end, by a reviewer, so this module only finds and marks:

- **dormant:** no request for ``dormant_days`` (45 by default), from the people directory's last sign-in day;
- **gone:** the workspace's users, read once a day with the app's own identity (SCIM ``Users``: its service principal
  on Databricks, the jobs client locally), list the person as inactive, or not at all. Without the permission to read
  users, only dormant people are found, and ``workspace_directory`` says so.

A scan marks nobody when the list is empty, or when it would mark more than a fifth of the people with grants gone at
once (at least one may always be marked; never all of two or more): a directory that seems to have lost that many
people is more likely misread than emptied, and reminders and recurring journals skip gone people. A person the list
leaves out is looked up on their own before being marked (a list read a page at a time can skip someone when another
user leaves meanwhile), and is never marked on a day they were seen: the proxy let them in. A person the workspace
lists as inactive is marked whenever it says so: deactivating someone is an administrator's act, and ends their
sign-ins.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, Final, Protocol

from sqlalchemy import Connection, Engine, text

from close_app import audit

log = logging.getLogger(__name__)

MAX_NEW_GONE_FRACTION: Final = 0.2  # of the people with grants of their own, in one scan
USERS_PAGE: Final = 1000  # users per page of the workspace's list
_SCIM_NAME: Final = re.compile(r"^[^\s\"\\]{1,255}$")  # a user name a SCIM filter can quote as it is


class DirectoryUnavailableError(RuntimeError):
    """The workspace's users couldn't be read: not permitted, unreachable, or not a list of users."""


class Directory(Protocol):
    def users(self) -> dict[str, bool]:
        """Every user the workspace lists, by user name (case folded), and whether each is active."""
        ...

    def user(self, name: str) -> bool | None:
        """Whether the workspace has the user and they are active; None when it doesn't list them."""
        ...


class DatabricksDirectory:
    """The workspace's users, read with the app's own identity through the Databricks SDK."""

    def __init__(self, client: Callable[[], Any]) -> None:
        self._client = client  # makes a WorkspaceClient with the app's own credentials

    def users(self) -> dict[str, bool]:
        return self._listed(None)

    def user(self, name: str) -> bool | None:
        if not _SCIM_NAME.fullmatch(name):
            raise DirectoryUnavailableError("a user name a filter can't quote")
        return self._listed(f'userName eq "{name}"').get(name.casefold())

    def _listed(self, query: str | None) -> dict[str, bool]:
        try:  # the SDK's errors are OSErrors, as are the network's
            listed = self._client().users.list(attributes="userName,active", count=USERS_PAGE, filter=query)
            return {u.user_name.casefold(): u.active is not False for u in listed if u.user_name}
        except (OSError, ValueError) as exc:
            raise DirectoryUnavailableError(f"{type(exc).__name__}: {str(exc)[:200]}") from None


_GRANTEES: Final = text(
    "SELECT p.user_id, p.email, p.gone_reason, "
    "p.last_seen_on >= CAST(clock_timestamp() AS date) AS seen_today FROM people p WHERE EXISTS "
    "(SELECT 1 FROM role_assignments r WHERE r.user_id = p.user_id AND r.revoked_at IS NULL) ORDER BY p.user_id"
)
_MARK: Final = text(  # never someone unlisted who was seen today, whatever happened since the grantees were read
    "UPDATE people SET gone_since = clock_timestamp(), gone_reason = :why WHERE user_id = :u "
    "AND gone_reason IS DISTINCT FROM :why "
    "AND (:why = 'inactive' OR last_seen_on IS NULL OR last_seen_on < CAST(clock_timestamp() AS date))"
)
_CLEAR: Final = text(
    "UPDATE people SET gone_since = NULL, gone_reason = NULL WHERE user_id = :u AND gone_since IS NOT NULL"
)
_RECORD: Final = text(
    "INSERT INTO workspace_directory (id, readable, users, refused, detail, checked_at) "
    "VALUES (1, :ok, :n, :refused, :detail, clock_timestamp()) ON CONFLICT (id) DO UPDATE SET "
    "readable = EXCLUDED.readable, users = EXCLUDED.users, refused = EXCLUDED.refused, detail = EXCLUDED.detail, "
    "checked_at = EXCLUDED.checked_at"
)


def _record(tx: Connection, *, ok: bool, users: int | None, detail: str, refused: int = 0) -> None:
    tx.execute(_RECORD, {"ok": ok, "n": users, "refused": refused, "detail": detail[:500]})


def too_many(newly: int, grantees: int) -> bool:
    """Whether marking ``newly`` of ``grantees`` gone at once is more likely a misread than people leaving."""
    return newly > max(1.0, MAX_NEW_GONE_FRACTION * grantees) or (grantees > 1 and newly == grantees)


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
    with engine.connect() as conn:
        grantees = conn.execute(_GRANTEES).all()
    marked = {str(r.user_id): r.gone_reason for r in grantees}  # what each is marked now
    found: dict[str, str | None] = {}
    for row in grantees:
        active = users.get(str(row.email).casefold())
        if active is None:  # unlisted: weaker than being deactivated, so not on a day they were seen
            found[str(row.user_id)] = None if row.seen_today else "unknown"
        else:
            found[str(row.user_id)] = None if active else "inactive"
    newly = {u: why for u, why in found.items() if why is not None and why != marked[u]}
    if not users or too_many(len(newly), len(grantees)):
        detail = (
            "refused: the workspace listed no users"
            if not users
            else f"refused to mark {len(newly)} of {len(grantees)} people gone at once: read again next time"
        )
        log.warning("leavers: %s", detail)
        with engine.begin() as tx:
            _record(tx, ok=True, users=len(users), detail=detail, refused=len(newly))
        return 0
    emails = {str(r.user_id): str(r.email) for r in grantees}
    for user_id, reason in list(newly.items()):  # the list may have skipped them: ask about each on its own
        if reason != "unknown":
            continue
        try:
            one = directory.user(emails[user_id])
        except DirectoryUnavailableError:
            one = True  # not confirmed: not marked
        if one is not None:
            found[user_id] = None if one else "inactive"
            del newly[user_id]
            if not one and marked[user_id] != "inactive":
                newly[user_id] = "inactive"
    with engine.begin() as tx:
        for user_id, why in found.items():
            if why is None and marked[user_id] is not None:  # listed again: only the marked need a write
                tx.execute(_CLEAR, {"u": user_id})
            elif user_id in newly and tx.execute(_MARK, {"u": user_id, "why": why}).rowcount:
                event = audit.Event("system", "access.person_gone", target=f"person:{user_id}", payload={"why": why})
                audit.append(tx, event, None)
        _record(tx, ok=True, users=len(users), detail=f"{len(newly)} newly gone")
    return len(newly)


DORMANT_DAYS: Final = 45  # the setting's default (CLOSE_LEAVERS_DORMANT_DAYS)


def marks(row: Any, *, dormant_days: int = DORMANT_DAYS, today: date | None = None) -> dict[str, Any]:
    """A grant's grantee as a leaver: ``gone`` when the workspace lists them as inactive or not at all; ``dormant``
    when their last request (or, never seen, their grant) is more than ``dormant_days`` old; else none. The row has a
    grant's ``granted_at`` and, from the people directory, ``last_seen_on`` and ``gone_reason``."""
    today = today or datetime.now(UTC).date()
    last_seen = row.get("last_seen_on")  # people seen before 13c start from its migration's day
    gone = row.get("gone_reason")
    since = last_seen or (row["granted_at"].date() if row.get("granted_at") else today)
    leaver = "gone" if gone else ("dormant" if (today - since).days > dormant_days else None)
    return {"last_seen_on": last_seen.isoformat() if last_seen else None, "leaver": leaver, "gone_reason": gone}
