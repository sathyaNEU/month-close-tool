"""A person's groups (Stage 13a, ADR-0028): read from Databricks with their own token, cached for every instance.

The Apps proxy forwards who a person is but not their groups. With user authorization, it also forwards their token
(``X-Forwarded-Access-Token``), whose default scopes read the person's own identity. The app reads their groups with
it, from the workspace's identity endpoint for the current user (:class:`DatabricksGroups`), and keeps them in
``group_memberships``:

- **Fresh** for ``ttl_s`` (10 minutes) from when they were read: a request uses them without asking again. Each
  instance keeps them in memory until the same moment, never longer, so a person's requests don't each read the table.
- **Stale but standing** for ``stale_s`` (a day at most): when the endpoint can't be read, the last groups still
  count, and a warning says so. Each read stores when it stops standing (``stands_until``), and ``effective_roles``
  counts it until then, so the database and the app agree.
- **Fail closed:** past that, or without a token (user authorization off), a person holds only their own grants. A
  token whose identity is not the proxy's person gives no groups at all.
- **An outage backs off:** after the endpoint fails, this instance doesn't ask it again for 30 seconds, and standing
  groups are kept in memory for as long, so requests don't each wait for a timeout.
- **Separation of duties needs fresh groups:** granting a role to a group, or deciding a group's review item, is
  refused while a person's groups are only standing (``Read.fresh``), as they may have joined the group since.

The identity endpoint is behind :class:`GroupSource`, so the dev workspace's proof (Stage 13 plan, decision 6) can
swap it for IAM v2's without touching the rest.
"""

from __future__ import annotations

import http.client
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Final, Protocol

from sqlalchemy import Engine, text

log = logging.getLogger(__name__)

TOKEN_HEADER: Final = "X-Forwarded-Access-Token"  # noqa: S105 (a header's name, not a token)
ME_PATH: Final = "/api/2.0/preview/scim/v2/Me"
MAX_GROUPS: Final = 10_000  # as group_memberships holds at most


class GroupsUnavailableError(RuntimeError):
    """The identity endpoint couldn't be read: unreachable, failing, or answering what isn't an identity."""


class GroupsRefusedError(GroupsUnavailableError):
    """The identity endpoint refused this person's token (a 4xx): the endpoint itself is up."""


@dataclass(frozen=True)
class Identity:
    user_name: str  # as the identity endpoint names the person (their email, for a person)
    groups: frozenset[str]


class GroupSource(Protocol):
    def identity(self, token: str) -> Identity:
        """The token's person and their groups; :class:`GroupsUnavailableError` when that can't be had."""
        ...


class DatabricksGroups:
    """The workspace's identity endpoint for the current user (SCIM ``/Me``), read with the person's own token."""

    def __init__(self, host: str, timeout_s: float = 2.0) -> None:
        self._url = host.rstrip("/") + ME_PATH
        self._timeout_s = timeout_s

    def identity(self, token: str) -> Identity:
        request = urllib.request.Request(  # noqa: S310 (the workspace's own https host, from the app's environment)
            self._url, headers={"Authorization": f"Bearer {token}", "Accept": "application/scim+json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as answer:  # noqa: S310  # nosec B310
                body = json.loads(answer.read(4_000_000))
        except urllib.error.HTTPError as exc:
            kind = GroupsRefusedError if 400 <= exc.code < 500 else GroupsUnavailableError
            raise kind(f"{self._url}: HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.HTTPException) as exc:
            raise GroupsUnavailableError(f"{self._url}: {type(exc).__name__}") from None
        return identity_from(body, self._url)


def identity_from(body: object, where: str) -> Identity:
    """The identity endpoint's answer as the app reads it: the person's user name and their groups' display names
    (the names grants use). The installer's ``verify`` reads the workspace's answer with this too."""
    if not isinstance(body, dict) or not isinstance(body.get("userName"), str):
        raise GroupsUnavailableError(f"{where}: not an identity")
    listed = body.get("groups") or []
    if not isinstance(listed, list):
        raise GroupsUnavailableError(f"{where}: groups that aren't a list")
    names = {str(g["display"]) for g in listed if isinstance(g, dict) and g.get("display")}
    if len(names) > MAX_GROUPS:
        raise GroupsUnavailableError(f"{where}: more than {MAX_GROUPS} groups")
    return Identity(str(body["userName"]), frozenset(names))


# The person's last read, as the database's clock sees it: how many seconds it stays fresh and stands (negative when
# past), and the moment of asking, which a new read is stored under so that a slower read never overwrites a newer.
_READ: Final = text(
    "SELECT clock_timestamp() AS asked_at, m.groups, "
    "EXTRACT(EPOCH FROM m.read_at + make_interval(secs => :ttl) - clock_timestamp()) AS fresh_for, "
    "EXTRACT(EPOCH FROM m.stands_until - clock_timestamp()) AS stands_for "
    "FROM (SELECT 1) AS one LEFT JOIN group_memberships m ON m.user_id = :u"
)
_STORE: Final = text(
    "INSERT INTO group_memberships (user_id, groups, read_at, stands_until) "
    "VALUES (:u, :g, :at, :at + make_interval(secs => :stale)) ON CONFLICT (user_id) DO UPDATE "
    "SET groups = EXCLUDED.groups, read_at = EXCLUDED.read_at, stands_until = EXCLUDED.stands_until "
    "WHERE group_memberships.read_at < EXCLUDED.read_at"
)
DOWN_BACKOFF_S: Final = 30.0  # after the endpoint fails, how long this instance doesn't ask it again


@dataclass(frozen=True)
class Read:
    """A person's groups as a request may use them: ``fresh`` when read within the fresh window, else standing."""

    groups: frozenset[str]
    fresh: bool


class Memberships:
    """Each person's groups for their requests: see the module notes for when they count."""

    def __init__(
        self, engine: Engine, source: GroupSource | None, *, ttl_s: float = 600.0, stale_s: float = 86_400.0
    ) -> None:
        self._engine, self._source = engine, source
        self._ttl_s, self._stale_s = ttl_s, stale_s
        self._known: dict[str, tuple[float, Read]] = {}  # person -> (kept until, monotonic; the read), this instance
        self._down_until = 0.0  # monotonic: the endpoint failed, so it isn't asked again before then
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self._source is not None

    def of(self, user_id: str, email: str, token: str | None) -> Read | None:
        """The groups a request's person holds roles through; None when they aren't known (no token, no source, a
        failed read with nothing standing, or a token that names someone else), which gives no group's roles."""
        if token is None or self._source is None:
            return None
        now = time.monotonic()
        with self._lock:
            known = self._known.get(user_id)
            down = self._down_until > now
        if known is not None and known[0] > now:
            return known[1]
        with self._engine.connect() as conn:
            last = conn.execute(_READ, {"u": user_id, "ttl": self._ttl_s}).one()
        if last.groups is not None and last.fresh_for > 0:  # another instance read them: fresh until their time
            return self._remember(user_id, Read(frozenset(last.groups), fresh=True), now + float(last.fresh_for))
        if not down:
            try:
                found = self._source.identity(token)
            except GroupsRefusedError as exc:
                log.warning("the identity endpoint refused the token of %s (%s)", user_id, exc)
            except GroupsUnavailableError as exc:
                with self._lock:
                    self._down_until = now + DOWN_BACKOFF_S
                log.warning("the identity endpoint is unavailable (%s): not asked again for %ss", exc, DOWN_BACKOFF_S)
            else:
                if found.user_name.casefold() != email.casefold():
                    log.warning("the token forwarded for %s names someone else: no groups", user_id)
                    return None
                with self._engine.begin() as tx:
                    tx.execute(_STORE, {"u": user_id, "g": sorted(found.groups), "at": last.asked_at,
                                        "stale": self._stale_s})  # fmt: skip
                return self._remember(user_id, Read(found.groups, fresh=True), now + self._ttl_s)
        if last.groups is not None and last.stands_for > 0:  # the last read stands, for a while, as it may
            log.warning("groups of %s couldn't be read again: the last read stands", user_id)
            standing = Read(frozenset(last.groups), fresh=False)
            return self._remember(user_id, standing, now + min(DOWN_BACKOFF_S, float(last.stands_for)))
        return None

    def _remember(self, user_id: str, read: Read, until: float) -> Read:
        with self._lock:
            self._known[user_id] = (until, read)
        return read

    def forget(self) -> None:
        """Drop what this instance keeps in memory, and its back-off (tests; a group grant takes effect without it)."""
        with self._lock:
            self._known.clear()
            self._down_until = 0.0
