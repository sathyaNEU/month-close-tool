"""Stage 10a's Lakebase setup (ADR-0021), on the test Postgres.

A fresh database gets a stand-in for the app's service principal role, the setup statements and the migrations
under ``SET ROLE close_migrator``. The app's role can then read and write data, but it can't create objects in
``close`` or update or delete the audit log, and the group role owns every table.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator

import pytest
from pgtestkit import ALEMBIC_INI, TEST_PG, read_env
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

from close_app import audit
from close_app.context import SCHEMA_HEAD
from close_app.lakebase_setup import bootstrap, bootstrap_statements, check
from close_platform.db.credentials import StaticCredentialProvider
from close_platform.db.engine import make_engine

APP_ROLE = "6b215d2b-f099-4bdb-900a-60837201ecec"  # the shape of a service principal's application id


def test_the_statements_quote_identities_and_refuse_anything_else() -> None:
    statements = bootstrap_statements("databricks_postgres", APP_ROLE, ["ovi@example.com"])
    assert f'GRANT close_app TO "{APP_ROLE}"' in statements
    assert 'GRANT close_ledger_reader TO "ovi@example.com"' in statements
    with pytest.raises(ValueError, match="identity"):
        bootstrap_statements("databricks_postgres", 'x"; DROP ROLE close_app; --')
    with pytest.raises(ValueError, match="database"):
        bootstrap_statements("db; DROP DATABASE close", APP_ROLE)


def _superuser(dbname: str) -> Engine:
    env = read_env("postgres.env")  # the test Postgres's superuser: on Lakebase, a databricks_superuser member
    return make_engine(
        StaticCredentialProvider(env["POSTGRES_PASSWORD"]),
        overrides={**TEST_PG, "dbname": dbname, "user": env["POSTGRES_USER"]},
        pool_size=1,
        max_overflow=0,
    )


@pytest.fixture
def fresh_database(migrated: None) -> Iterator[tuple[str, str]]:
    """A new database and a login role standing in for the app's service principal, with what attaching the database
    to an app grants it (CONNECT and CREATE)."""
    name, password = f"lb_{uuid.uuid4().hex[:12]}", uuid.uuid4().hex
    admin = _superuser("close")
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
        conn.execute(text(f"CREATE ROLE \"{APP_ROLE}\" LOGIN PASSWORD '{password}'"))
        conn.execute(text(f'GRANT CONNECT, CREATE ON DATABASE {name} TO "{APP_ROLE}"'))
    try:
        yield name, password
    finally:
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
            conn.execute(text(f'DROP ROLE IF EXISTS "{APP_ROLE}"'))
        admin.dispose()


def _migrate(dbname: str) -> None:
    env = read_env("postgres.env")
    environ = {
        **os.environ,
        "PGHOST": TEST_PG["host"],
        "PGPORT": TEST_PG["port"],
        "PGDATABASE": dbname,
        "PGUSER": env["POSTGRES_USER"],
        "PGPASSWORD": env["POSTGRES_PASSWORD"],
        "PGSSLMODE": "disable",
        "CLOSE_MIGRATE_ROLE": "close_migrator",
    }
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_INI), "upgrade", "head"],
        env=environ,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]


@pytest.mark.pg
def test_the_setup_gives_lakebase_the_local_role_design(fresh_database: tuple[str, str]) -> None:
    dbname, password = fresh_database
    owner = _superuser(dbname)  # on Lakebase: the deploying identity, a member of databricks_superuser
    for _ in range(2):  # idempotent: a second run changes nothing and fails on nothing
        with owner.begin() as tx:
            bootstrap(tx, dbname, APP_ROLE)
        _migrate(dbname)
    with owner.connect() as conn:
        results = check(conn, APP_ROLE, SCHEMA_HEAD)
    owner.dispose()
    assert results == dict.fromkeys(results, True)

    app = make_engine(
        StaticCredentialProvider(password), overrides={**TEST_PG, "dbname": dbname, "user": APP_ROLE}, pool_size=1
    )
    try:
        with app.begin() as tx:  # the app's real write path works through the group role
            audit.append(tx, audit.Event("u1", "test.lakebase", entity_ids=("US01",), target="t1"))
        for forbidden in ("CREATE TABLE close.sneaky (a int)", "UPDATE audit_events SET actor = 'someone else'"):
            with pytest.raises(ProgrammingError, match="permission denied"), app.begin() as tx:
                tx.execute(text(forbidden))
        with app.connect() as conn:
            assert audit.verify(conn).ok
    finally:
        app.dispose()
