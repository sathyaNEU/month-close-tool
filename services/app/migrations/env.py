"""Alembic environment: runs as the migrator role, using the PG* environment and a credential provider.

Locally the login role is ``close_migrator`` itself. On Lakebase the login role is a person or a service principal,
so ``CLOSE_MIGRATE_ROLE=close_migrator`` makes the migrations run under that group role, and every object they create
is owned by it rather than by whoever ran them (ADR-0021).
"""

from __future__ import annotations

import os
import re

from alembic import context
from sqlalchemy import text

from close_platform.db.credentials import StaticCredentialProvider
from close_platform.db.engine import SCHEMA, make_engine


def run_migrations_online() -> None:
    role = os.environ.get("CLOSE_MIGRATE_ROLE")
    if role is not None and not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", role):
        raise SystemExit(f"CLOSE_MIGRATE_ROLE is not a role name: {role!r}")
    engine = make_engine(StaticCredentialProvider.from_env(), pool_size=1, max_overflow=0)
    with engine.connect() as connection:
        if role is not None:
            connection.execute(text(f"SET ROLE {role}"))  # a session setting: it outlives this transaction
            connection.commit()
        context.configure(
            connection=connection,
            version_table_schema=SCHEMA,
            transaction_per_migration=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("offline migrations are not supported; run against a database")
run_migrations_online()
