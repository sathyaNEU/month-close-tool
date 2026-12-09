"""Who is calling: identity from the Databricks Apps proxy headers, entities from Postgres.

The app is reachable only through the proxy (locally ``devproxy``, in production the Databricks Apps
proxy), which sets these headers after SSO. As defence in depth the app still rejects anything a
well-behaved proxy would never send: missing, empty, duplicated or comma-joined identity values.
The principal is keyed on ``X-Forwarded-User`` (stable id); email and name are for display only.
Access is deny-by-default: a principal holds only the role assignments granted to it (``role_assignments``),
and sees only the entities it holds a role in (``close_app.authz``).
"""

from __future__ import annotations

import re
import uuid
import weakref
from dataclasses import dataclass
from typing import Final

from fastapi import Request
from sqlalchemy import Engine, text

from close_app.authz import GLOBAL, Assignment
from close_app.errors import Problem
from close_app.logs import request_id_var

USER_HEADER: Final = "x-forwarded-user"
EMAIL_HEADER: Final = "x-forwarded-email"
NAME_HEADER: Final = "x-forwarded-preferred-username"
VALUE_RE: Final = re.compile(r"^[^\s,;][^,;]{0,254}$")


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: str
    display_name: str
    entities: frozenset[str]  # the entities whose data the principal may see
    assignments: frozenset[Assignment] = frozenset()  # (role, scope)


def _single(request: Request, name: str, *, required: bool) -> str | None:
    values = request.headers.getlist(name)
    if not values:
        if required:
            raise Problem(401, "Not authenticated", f"missing {name} header")
        return None
    if len(values) != 1 or not VALUE_RE.fullmatch(values[0].strip()):
        raise Problem(401, "Not authenticated", f"malformed {name} header")
    return values[0].strip()


def bootstrap_admin(engine: Engine, user_id: str, email: str, admin_email: str | None, request_id: str | None) -> bool:
    """Make the caller ``platform_admin`` at GLOBAL if the email the proxy sends is the configured bootstrap email and
    no platform admin has ever existed: once in an install's life (ADR-0021; once ever since Stage 11b). The proxy is
    the only way in (ADR-0006), so its email is the IdP's. Later admins are granted through the governance API.
    Returns True if it granted."""
    if not admin_email or email.casefold() != admin_email.strip().casefold():
        return False
    from close_app import audit  # a late import: audit needs the database layer, identity does not

    target = f"access:{user_id}:platform_admin:{GLOBAL}"
    with engine.begin() as tx:
        tx.execute(text("SELECT pg_advisory_xact_lock(hashtext('close.bootstrap_admin'))"))  # one grant, not two
        if tx.execute(_ANY_ADMIN).first() is not None:
            return False
        tx.execute(_GRANT_ADMIN, {"id": uuid.uuid4(), "u": user_id, "s": GLOBAL})
        event = audit.Event(user_id, "access.bootstrap", entity_ids=(), target=target, payload={"email": email})
        audit.append(tx, event, request_id)
    return True


# Any platform admin there has ever been, revoked or not (Stage 11b): the bootstrap grant happens once in an install's
# life, so revoking every admin never hands the role back to whoever holds the bootstrap email.
_ANY_ADMIN: Final = text("SELECT 1 FROM role_assignments WHERE role = 'platform_admin' LIMIT 1")
_GRANT_ADMIN: Final = text(
    "INSERT INTO role_assignments (assignment_id, user_id, role, scope, granted_by) "
    "VALUES (:id, :u, 'platform_admin', :s, 'bootstrap')"
)


def principal_from_request(request: Request, engine: Engine) -> Principal:
    user_id = _single(request, USER_HEADER, required=True)
    email = _single(request, EMAIL_HEADER, required=True)
    name = _single(request, NAME_HEADER, required=False)
    if user_id is None or email is None:  # unreachable: both are required above
        raise Problem(401, "Not authenticated")
    assignments = _assignments(engine, user_id)
    settings = getattr(getattr(request.app.state, "ctx", None), "settings", None)
    admin_email = getattr(settings, "bootstrap_admin_email", None)
    granted = (
        admin_email is not None
        and ("platform_admin", GLOBAL) not in assignments
        and bootstrap_admin(engine, user_id, email, admin_email, request_id_var.get())
    )
    if granted:
        assignments = _assignments(engine, user_id)
    entities = frozenset(scope for _, scope in assignments if scope != GLOBAL)
    remember(engine, user_id, email, name or email)
    return Principal(user_id, email, name or email, entities, assignments)


# The people directory (Stage 9a): the latest email and display name the proxy sent for each user id, so the UI can
# name who prepared or approved something. Each process writes a person only when what it last wrote changes.
_REMEMBER: Final = text(
    "INSERT INTO people (user_id, email, display_name) VALUES (:u, :e, :n) ON CONFLICT (user_id) DO UPDATE "
    "SET email = EXCLUDED.email, display_name = EXCLUDED.display_name, updated_at = clock_timestamp() "
    "WHERE (people.email, people.display_name) IS DISTINCT FROM (EXCLUDED.email, EXCLUDED.display_name)"
)
_written: weakref.WeakKeyDictionary[Engine, dict[str, tuple[str, str]]] = weakref.WeakKeyDictionary()


def remember(engine: Engine, user_id: str, email: str, display_name: str) -> None:
    """Record the caller in the people directory, unless this process already wrote exactly this for them."""
    written = _written.setdefault(engine, {})
    if written.get(user_id) == (email, display_name):
        return
    with engine.begin() as tx:
        tx.execute(_REMEMBER, {"u": user_id, "e": email, "n": display_name})
    written[user_id] = (email, display_name)


def forget_written(engine: Engine) -> None:
    """Drop what this process remembers writing for ``engine`` (tests that empty the database between cases)."""
    _written.pop(engine, None)


def _assignments(engine: Engine, user_id: str) -> frozenset[Assignment]:
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT role, scope FROM role_assignments WHERE user_id = :u AND revoked_at IS NULL"), {"u": user_id}
        ).all()
    return frozenset((str(r.role), str(r.scope)) for r in rows)
