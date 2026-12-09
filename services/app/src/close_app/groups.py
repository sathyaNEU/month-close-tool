"""A person's groups (Stage 13a, ADR-0028): read from Databricks with their own token, cached for every instance.

The Apps proxy forwards who a person is but not their groups. With user authorization, it also forwards their token
(``X-Forwarded-Access-Token``), whose default scopes read the person's own identity. The app reads their groups with
it, from the workspace's identity endpoint for the current user (:class:`DatabricksGroups`), and keeps them in
``group_memberships``:

- **Fresh** for ``ttl_s`` (10 minutes): a request uses them without asking again. Each instance also keeps them in
  memory for as long, so a person's requests don't each read the table.
- **Stale but standing** for ``stale_s`` (a day): when the endpoint can't be read, the last groups still count, and a
  warning says so.
- **Fail closed:** past that, or without a token (user authorization off), a person holds only their own grants. A
  token whose identity is not the proxy's person gives no groups at all.

The identity endpoint is behind :class:`GroupSource`, so the dev workspace's proof (Stage 13 plan, decision 6) can
swap it for IAM v2's without touching the rest.
"""

from __future__ import annotations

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
    """The identity endpoint couldn't be read: unreachable, refused, or answering what isn't an identity."""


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
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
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


_READ: Final = text(
    "SELECT groups, read_at > clock_timestamp() - make_interval(secs => :ttl) AS fresh, "
    "read_at > clock_timestamp() - make_interval(secs => :stale) AS standing FROM group_memberships WHERE user_id = :u"
)
_STORE: Final = text(
    "INSERT INTO group_memberships (user_id, groups, read_at) VALUES (:u, :g, clock_timestamp()) "
    "ON CONFLICT (user_id) DO UPDATE SET groups = EXCLUDED.groups, read_at = EXCLUDED.read_at"
)


class Memberships:
    """Each person's groups for their requests: see the module notes for when they count."""

    def __init__(
        self, engine: Engine, source: GroupSource | None, *, ttl_s: float = 600.0, stale_s: float = 86_400.0
    ) -> None:
        self._engine, self._source = engine, source
        self._ttl_s, self._stale_s = ttl_s, stale_s
        self._known: dict[str, tuple[float, frozenset[str]]] = {}  # person -> (fresh until, groups), this instance
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self._source is not None

    def of(self, user_id: str, email: str, token: str | None) -> frozenset[str] | None:
        """The groups a request's person holds roles through; None when they aren't known (no token, no source, a
        failed read with nothing standing, or a token that names someone else), which gives no group's roles."""
        if token is None or self._source is None:
            return None
        now = time.monotonic()
        with self._lock:
            known = self._known.get(user_id)
        if known is not None and known[0] > now:
            return known[1]
        with self._engine.connect() as conn:
            cached = conn.execute(_READ, {"u": user_id, "ttl": self._ttl_s, "stale": self._stale_s}).first()
        if cached is not None and cached.fresh:
            return self._remember(user_id, frozenset(cached.groups), now)
        try:
            found = self._source.identity(token)
        except GroupsUnavailableError as exc:
            standing = cached is not None and cached.standing
            log.warning(
                "groups of %s unavailable (%s); %s", user_id, exc, "the last read stands" if standing else "none"
            )
            return frozenset(cached.groups) if cached is not None and standing else None
        if found.user_name.casefold() != email.casefold():
            log.warning("the token forwarded for %s names someone else: no groups", user_id)
            return None
        with self._engine.begin() as tx:
            tx.execute(_STORE, {"u": user_id, "g": sorted(found.groups)})
        return self._remember(user_id, found.groups, now)

    def _remember(self, user_id: str, groups: frozenset[str], now: float) -> frozenset[str]:
        with self._lock:
            self._known[user_id] = (now + self._ttl_s, groups)
        return groups

    def forget(self) -> None:
        """Drop what this instance keeps in memory (tests; a group grant takes effect without it)."""
        with self._lock:
            self._known.clear()
