"""A restore drill's checks on Lakebase (Stage 11c, ADR-0026).

``tools/databricks_drill.py`` runs this as a one-off serverless job, twice: on the install's database, just before it
branches the project at that moment, and then on the branch. Neither run migrates or writes anything: a restored copy
is checked as it was restored.

- ``--head``: the audit chain's head and the key tables' row counts.
- ``--verify SEQ:HASH``: the whole chain verified on the copy, the event at ``SEQ`` carrying ``HASH`` (so nothing
  committed before the head was read is missing from it), and the same counts, for the drill to compare.

Each run prints one line, ``CLOSE_DRILL_RESULT`` and its JSON.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Sequence
from typing import Any, Final

from sqlalchemy import Connection, text

from close_app import audit

RESULT_PREFIX: Final = "CLOSE_DRILL_RESULT "
MIGRATOR: Final = "close_migrator"  # owns the schema, so it reads every table; nothing here writes
COUNTED: Final = (
    "audit_events",
    "accounting_periods",
    "journals",
    "journal_lines",
    "journal_approvals",
    "role_assignments",
    "config_versions",
    "close_tasks",
    "reconciliations",
    "access_reviews",
)
_HEAD: Final = text("SELECT last_seq, last_hash FROM audit_chain_head WHERE id = 1")
_AT: Final = text("SELECT hash FROM audit_events WHERE seq = :seq")
_POSITION: Final = re.compile(r"^(\d{1,18}):([0-9a-f]{64})$")


def counts(conn: Connection) -> dict[str, int]:
    """Each key table's rows (the table names are this module's constants)."""
    return {t: int(conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()) for t in COUNTED}  # noqa: S608  # nosec B608


def head(conn: Connection) -> dict[str, Any]:
    """The audit chain's head: its last event's position and hash."""
    row = conn.execute(_HEAD).one()
    return {"seq": int(row.last_seq), "hash": bytes(row.last_hash).hex()}


def check_copy(conn: Connection, seq: int, hash_hex: str) -> dict[str, Any]:
    """Whether a restored copy holds the chain whole, up to and past the event read before it was made."""
    verdict = audit.verify(conn)
    found = conn.execute(_AT, {"seq": seq}).scalar()
    head_found = found is not None and bytes(found).hex() == hash_hex
    return {
        "ok": verdict.ok and head_found,
        "chain_ok": verdict.ok,
        "events": verdict.events,
        "head_seq": verdict.head_seq,
        "head_found": head_found,
        "reason": verdict.reason,
        "counts": counts(conn),
    }


def position(value: str) -> tuple[int, str]:
    """``SEQ:HASH``, the head a copy must hold."""
    found = _POSITION.fullmatch(value)
    if found is None:
        raise argparse.ArgumentTypeError("a position is SEQ:HASH, the hash as 64 hex characters")
    return int(found[1]), found[2]


def _parse(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="close_app.drill")
    parser.add_argument("--endpoint", required=True, help="projects/<p>/branches/<b>/endpoints/<e>")
    parser.add_argument("--host", required=True, help="the endpoint's host")
    parser.add_argument("--database", default="databricks_postgres")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--head", action="store_true", help="the chain's head and the key counts, before branching")
    what.add_argument("--verify", type=position, metavar="SEQ:HASH", help="check a copy against the head read")
    return parser.parse_args(argv)


def main(argv: Sequence[str]) -> int:
    from databricks.sdk import WorkspaceClient

    from close_platform.db.credentials import StaticCredentialProvider, lakebase_minter
    from close_platform.db.engine import make_engine

    args = _parse(argv)
    workspace = WorkspaceClient()
    me = workspace.current_user.me()
    login = me.user_name if me.user_name else str(me.id)  # a user's Postgres role is their user name
    token, _ = lakebase_minter(args.endpoint, lambda: workspace)()
    os.environ |= {
        "PGHOST": args.host,
        "PGPORT": "5432",
        "PGDATABASE": args.database,
        "PGUSER": login,
        "PGSSLMODE": "require",
        "PGAPPNAME": "close-drill",
        "PGPASSWORD": token,
    }
    engine = make_engine(StaticCredentialProvider.from_env(), pool_size=1, max_overflow=0)
    with engine.begin() as tx:  # read only: the transaction writes nothing, and ends with the run
        tx.execute(text(f"SET LOCAL ROLE {MIGRATOR}"))
        if args.head:
            result: dict[str, Any] = {"ok": True, "head": head(tx), "counts": counts(tx)}
        else:
            result = check_copy(tx, *args.verify)
    sys.stdout.write(RESULT_PREFIX + json.dumps(result, sort_keys=True) + "\n")
    sys.stdout.flush()
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
