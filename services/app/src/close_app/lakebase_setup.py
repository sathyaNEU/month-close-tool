"""The Stage 10a migration job (ADR-0021): set up Lakebase for the app, migrate it, and check the app's privileges.

It runs inside Databricks as a serverless job task, as the deploying identity, because nothing outside the
workspace reaches Lakebase. In order:

1. It mints a Lakebase token for its own identity and logs in as that identity's Postgres role.
2. It creates the three group roles of the local design (``close_migrator``, ``close_app`` and
   ``close_ledger_reader``, here ``NOLOGIN``) and the ``close`` schema owned by ``close_migrator``, with the same
   default privileges as ``deploy/postgres/initdb``. Every statement is idempotent.
3. It grants ``close_app`` to the app's service principal role, which Databricks created when the database was
   attached to the app. The app can then read and write data, but can't change tables, triggers or grants.
4. It runs ``alembic upgrade head`` under ``SET ROLE close_migrator``, so the group role owns every object.
5. It checks what the app's role can do and that the audit chain verifies, prints the checks as one
   ``CLOSE_SETUP_RESULT`` line, and exits 1 if any failed.

    python -m close_app.lakebase_setup --endpoint projects/<p>/branches/<b>/endpoints/<e> --host <host> \\
        --app-role <the app's service principal client id> --alembic-ini <path to migrations/alembic.ini>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from sqlalchemy import Connection, text

RESULT_PREFIX: Final = "CLOSE_SETUP_RESULT "
MIGRATOR: Final = "close_migrator"
GROUP_ROLES: Final = (MIGRATOR, "close_app", "close_ledger_reader")
# Databricks identities' Postgres roles are a user name (an email) or a service principal's application id.
_IDENTITY: Final = re.compile(r"[A-Za-z0-9._@+-]{1,63}")
_DATABASE: Final = re.compile(r"[a-z_][a-z0-9_]{0,62}")


def quote_identity(name: str) -> str:
    if not _IDENTITY.fullmatch(name):
        raise ValueError(f"not a Databricks identity role name: {name!r}")
    return '"' + name + '"'  # the pattern admits no double quote


def bootstrap_statements(database: str, app_role: str, reader_roles: Sequence[str] = ()) -> list[str]:
    """The idempotent statements that give a Lakebase database the local role design (deploy/postgres/initdb)."""
    if not _DATABASE.fullmatch(database):
        raise ValueError(f"not a database name: {database!r}")
    create_roles = " ".join(
        f"IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') THEN CREATE ROLE {role} NOLOGIN; END IF;"
        for role in GROUP_ROLES
    )
    return [
        f"DO $$ BEGIN {create_roles} END $$",
        f"GRANT {MIGRATOR} TO CURRENT_USER",  # so this login can SET ROLE to it and set its default privileges
        f"GRANT CONNECT, CREATE ON DATABASE {database} TO {MIGRATOR}",
        f"GRANT CONNECT ON DATABASE {database} TO close_app, close_ledger_reader",
        f"CREATE SCHEMA IF NOT EXISTS close AUTHORIZATION {MIGRATOR}",
        "GRANT USAGE ON SCHEMA close TO close_app, close_ledger_reader",
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {MIGRATOR} IN SCHEMA close "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO close_app",
        f"ALTER DEFAULT PRIVILEGES FOR ROLE {MIGRATOR} IN SCHEMA close GRANT USAGE, SELECT ON SEQUENCES TO close_app",
        f"GRANT close_app TO {quote_identity(app_role)}",
        *(f"GRANT close_ledger_reader TO {quote_identity(role)}" for role in reader_roles),
    ]


def bootstrap(conn: Connection, database: str, app_role: str, reader_roles: Sequence[str] = ()) -> None:
    for statement in bootstrap_statements(database, app_role, reader_roles):
        conn.execute(text(statement))


# Each check is a query and the answer it must give. The app's role is the bound parameter :r.
CHECKS: Final[Mapping[str, tuple[str, object]]] = {
    "app role is a member of close_app": ("SELECT pg_has_role(:r, 'close_app', 'MEMBER')", True),
    "app role is not a member of close_migrator": ("SELECT pg_has_role(:r, 'close_migrator', 'MEMBER')", False),
    "app role can't create objects in close": ("SELECT has_schema_privilege(:r, 'close', 'CREATE')", False),
    "app role can append to the audit log": ("SELECT has_table_privilege(:r, 'close.audit_events', 'INSERT')", True),
    "app role can't update or delete audit events": (
        "SELECT has_table_privilege(:r, 'close.audit_events', 'UPDATE') "
        "OR has_table_privilege(:r, 'close.audit_events', 'DELETE')",
        False,
    ),
    "close_migrator owns every table in close": (
        "SELECT count(*) = 0 FROM pg_tables WHERE schemaname = 'close' AND tableowner <> 'close_migrator'",
        True,
    ),
}


def check(conn: Connection, app_role: str, schema_head: str) -> dict[str, bool]:
    from close_app import audit

    results = {name: conn.execute(text(sql), {"r": app_role}).scalar() == want for name, (sql, want) in CHECKS.items()}
    head = conn.execute(text("SELECT version_num FROM close.alembic_version")).scalar()
    results[f"schema at {schema_head}"] = head == schema_head
    results["the audit chain verifies"] = audit.verify(conn).ok
    return results


def migrate(alembic_ini: Path) -> None:
    from alembic import command
    from alembic.config import Config

    os.environ["CLOSE_MIGRATE_ROLE"] = MIGRATOR
    command.upgrade(Config(str(alembic_ini)), "head")


def _parse(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="close_app.lakebase_setup")
    parser.add_argument("--endpoint", required=True, help="projects/<p>/branches/<b>/endpoints/<e>")
    parser.add_argument("--host", required=True, help="the endpoint's read-write host")
    parser.add_argument("--database", default="databricks_postgres")
    parser.add_argument("--app-role", required=True, help="the app's service principal application id")
    parser.add_argument("--reader-role", action="append", default=[], help="a job identity that reads the ledger")
    parser.add_argument("--alembic-ini", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: Sequence[str]) -> int:
    from databricks.sdk import WorkspaceClient

    from close_app.context import SCHEMA_HEAD
    from close_platform.db.credentials import StaticCredentialProvider, lakebase_minter
    from close_platform.db.engine import make_engine

    args = _parse(argv)
    workspace = WorkspaceClient()
    me = workspace.current_user.me()
    login = me.user_name if me.user_name else str(me.id)  # a user's Postgres role is their user name
    token, _ = lakebase_minter(args.endpoint, lambda: workspace)()
    # The migrations read the PG* environment, as the local migrate service does. A job isn't an app, so the static
    # provider accepts the token; it lasts an hour, longer than any migration run.
    os.environ |= {
        "PGHOST": args.host,
        "PGPORT": "5432",
        "PGDATABASE": args.database,
        "PGUSER": login,
        "PGSSLMODE": "require",
        "PGAPPNAME": "close-migrate",
        "PGPASSWORD": token,
    }
    engine = make_engine(StaticCredentialProvider.from_env(), pool_size=1, max_overflow=0)
    with engine.begin() as tx:
        bootstrap(tx, args.database, args.app_role, args.reader_role)
    migrate(args.alembic_ini)
    with engine.connect() as conn:
        results = check(conn, args.app_role, SCHEMA_HEAD)
    sys.stdout.write(
        RESULT_PREFIX + json.dumps({"checks": results, "ok": all(results.values())}, sort_keys=True) + "\n"
    )
    sys.stdout.flush()
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
