"""The upload stand-in (Stage 15e-1, ADR-0037): one uploaded file's accepted rows into ``landing.matching_uploads``.

1. **Claim** the writer fence: the app runs it under the lease of the upload's data source and entity, so one upload
   of a source in an entity lands at a time.
2. **Read** the upload's accepted rows as ``close_ledger_reader`` (:mod:`close_engine.ledger_reader`) through
   ``job_upload_rows``, which shows an upload's rows only while its ingest runs. None visible refuses the run.
3. **Write** them with an insert-only merge on the source, entity, upload and row: a retry writes nothing twice, and
   the table is append-only.
4. **Check** the fence again, and print one ``CLOSE_JOB_RESULT`` line with how many rows the upload has, which the app
   records when it settles the ingest.

A refusal is a result, not a failure: the ingest ends ``refused`` with the reason, and nothing is written.
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from pyspark.sql import functions as F

from close_contracts.canonical_json import canonical_json
from close_contracts.resolver import resolver_for
from close_contracts.table_schemas import REGISTRY, UPLOAD_TABLES
from close_engine import __version__ as ENGINE_VERSION
from close_engine.faults import pause_point
from close_engine.io.fence import Fence, FencedError
from close_engine.io.rows import insert_missing
from close_engine.jobs import RESULT_PREFIX
from close_engine.ledger_reader import Lakebase, add_lakebase_args, fetch, lakebase_from_args
from close_engine.runctx import RunContext, add_contract_args, context_from_args
from close_engine.session import get_session

JOB: Final = "upload_ref"
EXIT_FENCED: Final = 3
UPLOADS: Final = UPLOAD_TABLES[0]
ROWS_SQL: Final = (
    "SELECT source_id, entity_id, upload_id, uploaded_at, row_number, row_values FROM job_upload_rows "
    "WHERE upload_id = %s ORDER BY row_number"
)


class RefusedError(Exception):
    """The upload can't be written: the reason is the run's outcome."""


def rows_of(found: Sequence[Mapping[str, Any]], upload_id: str) -> list[dict[str, Any]]:
    """The upload's rows as the table holds them, each row's values as canonical JSON text; a refusal when none is
    visible or a row isn't the upload's."""
    if not found:
        raise RefusedError(f"upload {upload_id} shows no rows (is its ingest still running?)")
    out = []
    for row in found:
        if str(row["upload_id"]) != upload_id:
            raise RefusedError(f"a row of upload {row['upload_id']} came back for upload {upload_id}")
        values = row["row_values"]
        uploaded = row["uploaded_at"]
        values = dict(values) if isinstance(values, Mapping) else json.loads(values)
        out.append(
            {
                "source_id": str(row["source_id"]),
                "entity_id": str(row["entity_id"]),
                "upload_id": upload_id,
                "row_number": int(row["row_number"]),
                "uploaded_at": uploaded if isinstance(uploaded, datetime) else datetime.fromisoformat(str(uploaded)),
                "row_values": canonical_json(values).decode(),
            }
        )
    sources = {(r["source_id"], r["entity_id"]) for r in out}
    if len(sources) != 1:
        raise RefusedError(f"upload {upload_id} names more than one data source or entity: {sorted(sources)}")
    return out


def _parse(argv: Sequence[str] | None) -> tuple[RunContext, str, Path | None, Lakebase | None]:
    parser = argparse.ArgumentParser(prog="close-job upload_ref", description=__doc__)
    add_contract_args(parser)
    add_lakebase_args(parser)
    parser.add_argument("--upload-id", required=True)
    parser.add_argument("--result-file", type=Path, default=None, help="also write the JSON result here")
    args = parser.parse_args(argv)
    try:
        uuid.UUID(args.upload_id)
    except ValueError:
        parser.error(f"--upload-id must be a UUID: {args.upload_id!r}")
    return context_from_args(parser, args), args.upload_id, args.result_file, lakebase_from_args(parser, args)


def _emit(result: Mapping[str, object], result_file: Path | None) -> None:
    line = json.dumps(result, sort_keys=True, default=str)
    sys.stdout.write(f"{RESULT_PREFIX}{line}\n")
    sys.stdout.flush()
    if result_file is not None:
        result_file.write_text(line + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    ctx, upload_id, result_file, lakebase = _parse(argv)
    spark = get_session("close-upload-reference")
    resolver = resolver_for(ctx.root_uri)
    fence = Fence(spark, resolver, ctx, job=JOB)
    base: dict[str, object] = {
        "job": JOB,
        "run_id": ctx.run_id,
        "attempt": ctx.attempt,
        "fencing_token": ctx.fencing_token,
        "upload_id": upload_id,
        "engine_version": ENGINE_VERSION,
        "fenced": False,
    }
    fence.claim()
    pause_point("after_claim")
    try:
        rows = rows_of(fetch(lakebase, ROWS_SQL, (upload_id,)), upload_id)
        fence.check("before_rows")
        pause_point("before_rows")
        within = F.col("t.source_id") == F.lit(rows[0]["source_id"])
        recorded = insert_missing(
            spark, resolver, REGISTRY[UPLOADS.table], rows, within=within, metadata=ctx.commit_metadata()
        )
        fence.check("after_rows")
    except RefusedError as refused:
        _emit({**base, "refused": str(refused)}, result_file)
        return 0
    except FencedError as err:
        _emit({**base, "fenced": True, "fenced_stage": err.stage, "highest_token": err.highest}, result_file)
        return EXIT_FENCED
    _emit(
        {
            **base,
            "source_id": rows[0]["source_id"],
            "entity_id": rows[0]["entity_id"],
            "rows": len(rows),
            "commit_metadata": recorded,
        },
        result_file,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
