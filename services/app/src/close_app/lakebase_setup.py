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
6. On the dev workspace only (Stage 10b), the deploy check also has it open a journaling run on the sample snapshot
   before the check runs the journaling job, and settle that run from the job's run afterwards, with the app's own
   code (:func:`close_app.ledger.journaling.open_check` and ``settle_check``).

    python -m close_app.lakebase_setup --endpoint projects/<p>/branches/<b>/endpoints/<e> --host <host> \\
        --app-role <the app's service principal client id> --alembic-ini <path to migrations/alembic.ini>
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from sqlalchemy import Connection, Engine, text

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
    "app role appends to the audit log only through audit_append": (  # Stage 12a (migration 0017)
        "SELECT has_function_privilege(:r, 'close.audit_append(jsonb)', 'EXECUTE') "
        "AND NOT has_table_privilege(:r, 'close.audit_events', 'INSERT') "
        "AND NOT has_table_privilege(:r, 'close.audit_chain_head', 'UPDATE')",
        True,
    ),
    "app role can't update or delete audit events": (
        "SELECT has_table_privilege(:r, 'close.audit_events', 'UPDATE') "
        "OR has_table_privilege(:r, 'close.audit_events', 'DELETE')",
        False,
    ),
    "app role can't delete group grants or write who holds a role": (  # Stage 13a (migration 0019)
        "SELECT has_table_privilege(:r, 'close.group_role_assignments', 'DELETE') "
        "OR has_table_privilege(:r, 'close.group_role_assignments', 'TRUNCATE') "
        "OR has_table_privilege(:r, 'close.effective_roles', 'INSERT') "
        "OR has_table_privilege(:r, 'close.effective_roles', 'UPDATE')",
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


def sample_snapshot(entity_id: str, order: Callable[[list[str]], list[str]] = sorted) -> dict[str, Any]:
    """Stage 10b, the dev workspace only: the journaling snapshot the app would take with the sample journaling
    configuration active and no period closed, so the journaling job can be checked on a workspace whose app has no
    configuration active yet. The data is sample data (rule 14).

    Each kind's versions are listed as the app reads them, by id in the database's collation (``order``), so the
    configuration's hash, which the check's run pins, is the one the app's own runs take once the sample
    configuration is active."""
    from close_contracts.samples.journal_workflow import SAMPLE_ENTITIES
    from close_contracts.samples.journaling import (
        SAMPLE_CHART,
        SAMPLE_DEFINITIONS,
        SAMPLE_DIMENSIONS,
        SAMPLE_EVENT_TYPES,
        SAMPLE_MAPPINGS,
        SAMPLE_POLICY,
    )

    def versions(models: Sequence[Any], ident: str) -> list[dict[str, Any]]:
        by_id = {getattr(m, ident): m for m in models}
        return [{"config_id": i, "version": 1, "spec": by_id[i].model_dump(mode="json")} for i in order(list(by_id))]

    return {
        "configuration": {
            "accounting_policy": [
                {"config_id": "accounting_policy", "version": 1, "spec": SAMPLE_POLICY.model_dump(mode="json")}
            ],
            "chart_of_accounts": versions([SAMPLE_CHART], "chart_id"),
            "dimension_set": versions([SAMPLE_DIMENSIONS], "dimension_set_id"),
            "account_mapping": versions(list(SAMPLE_MAPPINGS), "mapping_id"),
            "event_type": versions(list(SAMPLE_EVENT_TYPES), "type_id"),
            "auto_journal_definition": versions(list(SAMPLE_DEFINITIONS), "definition_id"),
            "entity_set": versions([SAMPLE_ENTITIES], "entity_set_id"),
        },
        "periods": {},
        "entity_id": entity_id,
    }


IN_DATABASE_ORDER: Final = text("SELECT id FROM unnest(CAST(:ids AS text[])) AS t(id) ORDER BY id")  # as config_id


LEFT_OPEN: Final = text(
    "SELECT run_id FROM journaling_runs WHERE entity_id = :e AND status = 'running' AND requested_by = :by"
)


def open_journaling_check(engine: Engine, entity_id: str) -> dict[str, str]:
    """Open the deploy check's journaling run for ``entity_id`` on the sample snapshot, or say why it can't be
    opened (an app's run in progress, or a ledger pinned to another configuration). A run an earlier check left open
    (stopped between opening and settling it) is settled as failed first: its job, if it still runs, is fenced out by
    this check's later token."""
    from close_app.errors import Problem
    from close_app.ledger.journaling import CHECKER, open_check, settle_check

    try:
        with engine.begin() as tx:
            tx.execute(text(f"SET LOCAL ROLE {MIGRATOR}"))
            for left in tx.execute(LEFT_OPEN, {"e": entity_id, "by": CHECKER}).scalars().all():
                settle_check(tx, left, "failed", None, "an earlier check left its run open")

            def in_database_order(ids: list[str]) -> list[str]:
                return [str(i) for i in tx.execute(IN_DATABASE_ORDER, {"ids": ids}).scalars()]

            return open_check(tx, entity_id, sample_snapshot(entity_id, order=in_database_order))
    except Problem as refused:
        return {"refused": f"{refused.title}: {refused.detail}"}


def reset_journaling_check(engine: Engine, entity_id: str) -> dict[str, str]:
    """Forget ``entity_id``'s pin when the deploy check wrote it, after the dev workspace's sample data was generated
    again (Stage 13c's gate), or say why not: an app's own pin, or a run in progress. A run an earlier check left open
    is settled as failed first, as opening a check does."""
    from close_app.errors import Problem
    from close_app.ledger.journaling import CHECKER, reset_check_pin, settle_check

    try:
        with engine.begin() as tx:
            tx.execute(text(f"SET LOCAL ROLE {MIGRATOR}"))
            for left in tx.execute(LEFT_OPEN, {"e": entity_id, "by": CHECKER}).scalars().all():
                settle_check(tx, left, "failed", None, "an earlier check left its run open")
            return reset_check_pin(tx, entity_id)
    except Problem as refused:
        return {"refused": f"{refused.title}: {refused.detail}"}


def settle_journaling_check(engine: Engine, workspace: Any, run_id: uuid.UUID, job_run: int) -> dict[str, str]:
    """Settle the deploy check's journaling run from its job run, read as the app reads its runs: the Jobs API's state
    and the job's one result line. With no job run (0: the check couldn't start one), or one whose state can't be
    read, the run is settled as failed, so it never holds up the entity; a failed run counts as a change to the
    ledger, as its job may have written."""
    from close_app.errors import Problem
    from close_app.ledger.journaling import settle_check
    from close_contracts.enums import JobStatus
    from close_platform.compute.databricks import DatabricksJobsBackend

    state = "failed"
    result: dict[str, Any] | None = None
    error: str | None = "the check couldn't start its journaling job"
    if job_run:
        jobs = DatabricksJobsBackend(workspace)
        observed = jobs.observe(job_run)
        states = {JobStatus.SUCCEEDED: "succeeded", JobStatus.FAILED: "failed", JobStatus.CANCELLED: "cancelled"}
        state = states.get(observed.status, "failed")
        error = observed.message if observed.status.is_terminal else f"the job run's state is {observed.status}"
        if observed.status == JobStatus.SUCCEEDED:
            try:
                result = dict(jobs.result(observed) or {}) or None
            except Exception as exc:  # an unreadable result settles the run as failed, with why
                error = f"the job's result couldn't be read: {type(exc).__name__}: {exc}"[:500]
    try:
        with engine.begin() as tx:
            tx.execute(text(f"SET LOCAL ROLE {MIGRATOR}"))
            status = settle_check(tx, run_id, state, result, error)
    except Problem as refused:
        return {"refused": f"{refused.title}: {refused.detail}"}
    return {"journaling_run_id": run_id.hex, "status": status}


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
    check = parser.add_mutually_exclusive_group()  # dev only (Stage 10b): the deploy check's journaling run
    check.add_argument("--open-journaling-check", default="", metavar="ENTITY", help="open it on the sample snapshot")
    check.add_argument("--settle-journaling-check", default="", metavar="RUN_ID", help="settle it from --job-run")
    check.add_argument(  # Stage 13c's gate: the sample data was generated again
        "--reset-journaling-check", default="", metavar="ENTITY", help="forget the pin the check's own run wrote"
    )
    parser.add_argument("--job-run", type=int, default=0, help="the Databricks run of the check's journaling job")
    args = parser.parse_args(argv)
    for flag, entity in (("open", args.open_journaling_check), ("reset", args.reset_journaling_check)):
        if entity and not re.fullmatch(r"[A-Z0-9]{2,16}", entity):
            parser.error(f"--{flag}-journaling-check takes an entity id")
    if args.settle_journaling_check:
        try:
            uuid.UUID(hex=args.settle_journaling_check)
        except ValueError:
            parser.error("--settle-journaling-check takes the check's run id")
        if args.job_run < 0:
            parser.error("--job-run is a Databricks run id, or 0 for none")
    return args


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
    check_run: dict[str, dict[str, str]] = {}
    if args.open_journaling_check:
        check_run["journaling_check"] = open_journaling_check(engine, args.open_journaling_check)
    if args.reset_journaling_check:
        check_run["journaling_check_reset"] = reset_journaling_check(engine, args.reset_journaling_check)
    if args.settle_journaling_check:
        check_run["journaling_check"] = settle_journaling_check(
            engine, workspace, uuid.UUID(hex=args.settle_journaling_check), args.job_run
        )
    with engine.connect() as conn:  # Stage 13a: people whose groups the app has read with their own tokens
        read = conn.execute(text("SELECT count(*) FROM close.group_memberships")).scalar_one()
        # Stage 13c: whether the app could read the workspace's users at its last try (its scan runs as it starts)
        found = conn.execute(text("SELECT readable, users, checked_at FROM close.workspace_directory")).first()
    directory = (
        None
        if found is None
        else {"readable": bool(found.readable), "users": found.users, "checked_at": found.checked_at.isoformat()}
    )
    report = {
        "checks": results,
        "ok": all(results.values()),
        "memberships_read": int(read),
        "directory": directory,
        **check_run,
    }
    sys.stdout.write(RESULT_PREFIX + json.dumps(report, sort_keys=True) + "\n")
    sys.stdout.flush()
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
