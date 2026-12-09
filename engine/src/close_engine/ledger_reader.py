"""How a job reads the control plane's Postgres (Stage 10b, ADR-0021): as ``close_ledger_reader``, and nothing more.

- **Locally** the jobs service's libpq ``PG*`` variables log in as ``close_ledger_reader`` itself.
- **On Databricks** there is no password to hand a job. It mints a Lakebase token for its run-as identity, logs in as
  that identity's role, and takes ``close_ledger_reader`` (``SET ROLE``), the role the migration job grants it. So
  the session reads the views the role may read (the journaling snapshot, the posting queue) and nothing else. TLS is
  required.
- **In a process of its own.** On Databricks the query runs in a fresh Python process (:func:`fetch`): the login,
  with its token, goes in on stdin, and the rows come back as typed JSON. psycopg is never loaded into the job's own
  process, so a failure in its native libraries can only end the read, which the job then reports.
- **Without a FIPS switch that says off** (:func:`child_environment`). Serverless compute (aarch64) sets
  ``OPENSSL_FORCE_FIPS_MODE=0``. psycopg's aarch64 wheel bundles a RHEL build of OpenSSL 1.1.1 (through Kerberos),
  which turns FIPS mode on when that variable merely exists, then fails its self-test and aborts the process. The
  child runs without the variable when its value says off; any other value is passed on, and where FIPS is really
  on, the read fails rather than run outside it.

The connection details (the endpoint, its host and the database) are job parameters: names, not secrets.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Final

READER: Final = "close_ledger_reader"
ENDPOINT_RE: Final = re.compile(r"^projects/[a-z0-9-]{1,63}/branches/[a-z0-9-]{1,63}/endpoints/[a-z0-9-]{1,63}$")
HOST_RE: Final = re.compile(r"^[A-Za-z0-9.-]{1,253}$")
DATABASE_RE: Final = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


@dataclass(frozen=True)
class Lakebase:
    endpoint: str  # projects/<p>/branches/<b>/endpoints/<e>
    host: str
    database: str


def add_lakebase_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--lakebase-endpoint", default="", help="on Databricks: the Lakebase endpoint's name")
    parser.add_argument("--lakebase-host", default="", help="on Databricks: the endpoint's read-write host")
    parser.add_argument("--lakebase-database", default="", help="on Databricks: the database")


def lakebase_from_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> Lakebase | None:
    """The Lakebase target the arguments name, or None for the jobs service's libpq environment. All three or none."""
    given = (args.lakebase_endpoint, args.lakebase_host, args.lakebase_database)
    if not any(given):
        return None
    if not all(given):
        parser.error("--lakebase-endpoint, --lakebase-host and --lakebase-database go together")
    if not ENDPOINT_RE.fullmatch(args.lakebase_endpoint):
        parser.error("--lakebase-endpoint must be projects/<p>/branches/<b>/endpoints/<e>")
    if not HOST_RE.fullmatch(args.lakebase_host) or not DATABASE_RE.fullmatch(args.lakebase_database):
        parser.error("--lakebase-host or --lakebase-database is malformed")
    return Lakebase(args.lakebase_endpoint, args.lakebase_host, args.lakebase_database)


def login_parameters(target: Lakebase, workspace: Any) -> dict[str, Any]:
    """What to log in to Lakebase with, as the job's run-as identity: a user's role is their user name, a service
    principal's its application id. ``workspace`` is a ``WorkspaceClient``."""
    me = workspace.current_user.me()
    login = me.user_name or str(me.id)
    credential = workspace.postgres.generate_database_credential(endpoint=target.endpoint)
    if not credential.token:
        raise RuntimeError("Lakebase returned no token")
    return {
        "host": target.host,
        "port": 5432,
        "dbname": target.database,
        "user": login,
        "password": credential.token,
        "sslmode": "require",
        "application_name": "close-job",
    }


class LedgerReadError(RuntimeError):
    """The read as ``close_ledger_reader`` failed."""


def fetch(target: Lakebase | None, sql: str, params: Sequence[Any]) -> list[dict[str, Any]]:
    """The rows of one SELECT, read as ``close_ledger_reader``: in this process locally, in a fresh one on
    Databricks (see the module notes)."""
    if target is None:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(row_factory=dict_row) as conn, conn.cursor() as cur:  # the jobs service logs in as it
            cur.execute(sql, params)
            return list(cur.fetchall())
    from databricks.sdk import WorkspaceClient  # Databricks' runtimes ship the SDK; local runs never get here

    request = {"login": login_parameters(target, WorkspaceClient()), "sql": sql, "params": [encode(p) for p in params]}
    done = subprocess.run(
        [sys.executable, "-m", "close_engine.ledger_reader"],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
        env=child_environment(os.environ),
    )
    if done.returncode != 0:
        raise LedgerReadError(f"the read as {READER} failed ({done.returncode}): {done.stderr[-1500:]}")
    return [{k: decode(v) for k, v in row.items()} for row in json.loads(done.stdout)]


FIPS_SWITCH: Final = "OPENSSL_FORCE_FIPS_MODE"


def child_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """The reading process's environment: the job's, without a FIPS switch whose value says off (see the module
    notes). Any other value is passed on."""
    return {k: v for k, v in environ.items() if not (k == FIPS_SWITCH and v.strip() == "0")}


def encode(value: Any) -> Any:
    """A value as JSON that says its type, so a parameter reaches psycopg, and a row comes back, as it was."""
    if isinstance(value, datetime):
        return {"$": "datetime", "v": value.isoformat()}
    if isinstance(value, date):
        return {"$": "date", "v": value.isoformat()}
    if isinstance(value, Decimal):
        return {"$": "decimal", "v": str(value)}
    if isinstance(value, uuid.UUID):
        return {"$": "uuid", "v": str(value)}
    if isinstance(value, dict | list):
        return {"$": "json", "v": value}
    return value


def decode(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    kind, raw = value["$"], value["v"]
    decoders: dict[str, Any] = {
        "datetime": datetime.fromisoformat,
        "date": date.fromisoformat,
        "decimal": Decimal,
        "uuid": uuid.UUID,
        "json": lambda v: v,
    }
    return decoders[kind](raw)


def main() -> int:
    """The fresh process's side of :func:`fetch`: log in, take the reader role, run the query, print the rows."""
    import psycopg
    from psycopg.rows import dict_row

    request = json.loads(sys.stdin.read())
    with psycopg.connect(**request["login"], row_factory=dict_row) as conn, conn.cursor() as cur:
        cur.execute(f"SET ROLE {READER}")
        cur.execute("SET search_path TO close")  # the views' schema, which a login's own path doesn't name
        cur.execute(request["sql"], [decode(p) for p in request["params"]])  # a run id stays a UUID
        rows = [{k: encode(v) for k, v in r.items()} for r in cur.fetchall()]
    sys.stdout.write(json.dumps(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
