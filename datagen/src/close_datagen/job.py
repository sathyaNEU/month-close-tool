"""The datagen job: ``close-job datagen --profile small --seed 11 [contract args]``.

It makes sure the lake is migrated, generates the profile in memory, replaces the landing and reference
tables, appends the answer key, break log and manifest (with a digest per landing table) and then the run record, and
checks the landing control totals Spark reads back against the ones the generator computed. The generator's batches
are written while it goes on generating, a few tables at a time (:class:`Writes`).

The landing rows are tokenized under the install's key as they leave the generator (Stage 11d, ADR-0027). The run
replaces the vault as it replaces the landing tables: each token's value once per scope, so when the run reports, every
landed token is in the vault. Without the key the job writes nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Final

from close_contracts.canonical_json import content_sha256
from close_contracts.personal import PersonalDataError, Tokenizer
from close_contracts.resolver import TableResolver, resolver_for
from close_contracts.table_schemas import REGISTRY, TableSchema
from close_datagen import __version__
from close_datagen.controls import Totals, accumulate, actual, running
from close_datagen.generate import break_counts, generate
from close_datagen.landing import VAULT
from close_datagen.profiles import PROFILES
from close_datagen.writer import insert_missing, write
from close_datagen.writes import Writes
from close_engine.io.digest import dataframe_digest
from close_engine.io.tables import read_table
from close_engine.jobs import RESULT_PREFIX
from close_engine.jobs.ddl_apply import apply_all
from close_engine.pii_key import add_key_args, load
from close_engine.runctx import RunContext, add_contract_args, context_from_args
from close_engine.session import get_session

EXIT_MIGRATIONS: Final = 3
EXIT_TOTALS: Final = 4
EXIT_KEY: Final = 5
MANIFEST: Final = "ops.datagen_manifest"
BREAKS: Final = "ops.injected_breaks"
READ_BACK_WORKERS: Final = 4  # landing tables read back side by side


def schema(key: str) -> TableSchema:
    return next(s for t, s in REGISTRY.items() if t.key == key)


def digests(spark: object, resolver: TableResolver, keys: list[str]) -> dict[str, str]:
    return {key: dataframe_digest(read_table(spark, resolver, schema(key).table)) for key in keys}  # type: ignore[arg-type]


def read_back(spark: object, resolver: TableResolver, landing: list[str]) -> tuple[Totals, dict[str, str]]:
    """Each landing table's control totals and digest, as Spark reads them back from the lake, a few tables at a time.

    Each read is small, and most of its time is the lake's fixed cost: the table's log, a scan and a shuffle, the same
    for a small run as for a medium one. Side by side, the reads share that cost out instead of paying it in turn,
    which keeps the small run through the stack within its three minutes, as writing side by side does
    (:class:`Writes`).
    """

    def one(key: str) -> tuple[Totals, str]:
        return actual(spark, resolver, [key]), digests(spark, resolver, [key])[key]  # type: ignore[arg-type]

    with ThreadPoolExecutor(max_workers=READ_BACK_WORKERS, thread_name_prefix="read-back") as pool:
        done = dict(zip(landing, pool.map(one, landing), strict=True))
    totals: Totals = {}
    for key in landing:
        totals.update(done[key][0])
    return totals, {key: done[key][1] for key in landing}


def store(spark: object, resolver: TableResolver, key: str, rows: list[dict[str, object]], meta: str) -> None:
    """Replace a data table, or insert only missing rows into append-only reference data."""
    if schema(key).append_only:
        insert_missing(spark, resolver, schema(key), rows)  # type: ignore[arg-type]
    else:
        write(spark, resolver, schema(key), rows, metadata=meta)  # type: ignore[arg-type]


def append(spark: object, resolver: TableResolver, key: str, rows: list[dict[str, object]], meta: str) -> None:
    if rows:
        write(spark, resolver, schema(key), rows, metadata=meta, append=True)  # type: ignore[arg-type]


def run(ctx: RunContext, profile_name: str, seed: int, key: bytes) -> dict[str, object]:
    spark = get_session("close-datagen")
    resolver = resolver_for(ctx.root_uri)
    started = time.monotonic()
    migrated = apply_all(spark, resolver, ctx)
    if not migrated["ok"]:
        return {"ok": False, "exit": EXIT_MIGRATIONS, "migrations": migrated}
    profile = PROFILES[profile_name]
    meta = ctx.commit_metadata()
    totals = running()

    started_tables: set[str] = set()
    vault_rows = 0

    def sink(table: str, rows: list[dict[str, object]]) -> None:
        nonlocal vault_rows
        if table.startswith("ops."):
            # the answer key, streamed out while generating
            writes.submit(table, len(rows), lambda: append(spark, resolver, table, rows, meta))
            return
        if table == VAULT:
            vault_rows += len(rows)  # each token and scope once in a run: replaced, then appended, like landing
        else:
            accumulate(totals, table, rows)
        if table in started_tables:
            # a later batch of a table already replaced in this run
            writes.submit(table, len(rows), lambda: append(spark, resolver, table, rows, meta))
        else:
            writes.submit(table, len(rows), lambda: store(spark, resolver, table, rows, meta))
            started_tables.add(table)

    with Writes() as writes:
        built = generate(seed, profile, ctx.run_id, sink, tokenizer=Tokenizer(key))
        built.flush(*sorted(k for k in built.rows if k.startswith(("landing.", "ref."))))  # the reference tables
        built.finish()  # the vault's last rows
        writes.wait()  # everything generated is in the lake before it is read back
        generated_s = time.monotonic() - started
        written = sorted(k for k in built.written if k.startswith(("landing.", "ref.")))
        landing = [k for k in written if k.startswith("landing.")]
        wanted = {k: (v[0], v[1]) for k, v in totals.items()}
        got, table_digests = read_back(spark, resolver, landing)
        config_hash = content_sha256({"profile": profile_name, "seed": seed, "generator": __version__})
        run_row = {
            "run_id": ctx.run_id,
            "profile": profile_name,
            "seed": seed,
            "config_hash": config_hash,
            "start_date": profile.start,
            "days": profile.days,
            "generator_version": __version__,
            "generated_at": ctx.requested_at,
        }
        manifest = [
            {
                "run_id": ctx.run_id,
                "table_key": table,
                "currency": currency,
                "row_count": rows,
                "amount_total_minor": amount,
                "digest": table_digests[table],
            }
            for (table, currency), (rows, amount) in sorted(wanted.items())
        ]
        breaks = built.rows.get(BREAKS, [])
        # the run's own records side by side, with the answer key's last batches (through the sink)
        writes.submit(MANIFEST, len(manifest), lambda: append(spark, resolver, MANIFEST, manifest, meta))
        writes.submit(BREAKS, len(breaks), lambda: append(spark, resolver, BREAKS, breaks, meta))
        built.flush_answers()
        writes.wait()
    append(spark, resolver, "ops.datagen_runs", [run_row], meta)  # last: a run's record means the rest of it is in
    mismatched = sorted(f"{t}/{c}" for t, c in set(wanted) | set(got) if wanted.get((t, c)) != got.get((t, c)))
    return {
        "ok": not mismatched,
        "exit": 0 if not mismatched else EXIT_TOTALS,
        "profile": profile_name,
        "seed": seed,
        "rows": {k: built.count(k) for k in written},
        "landing_rows": sum(built.count(k) for k in landing),
        "breaks": break_counts(built),
        "answer_key_groups": built.answer_total[0],
        "vault_rows": vault_rows,  # every token's row, once per scope
        "totals_mismatched": mismatched,
        "digests": table_digests,
        "generate_seconds": round(generated_s, 1),
        "seconds": round(time.monotonic() - started, 1),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="close-job datagen", description=__doc__)
    add_contract_args(parser)
    parser.add_argument("--profile", choices=sorted(PROFILES), default="small")
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--result-file", type=Path, default=None)
    add_key_args(parser)
    args = parser.parse_args(argv)
    ctx = context_from_args(parser, args)
    try:
        key = load(args.pii_scope)
    except PersonalDataError as exc:
        outcome: dict[str, object] = {"ok": False, "exit": EXIT_KEY, "error": str(exc)}
    else:
        outcome = run(ctx, args.profile, args.seed, key)
    result = {"job": "datagen", "run_id": ctx.run_id, **outcome}
    line = json.dumps(result, sort_keys=True, default=str)
    sys.stdout.write(f"{RESULT_PREFIX}{line}\n")
    sys.stdout.flush()
    if args.result_file is not None:
        args.result_file.write_text(line + "\n", encoding="utf-8")
    return int(str(result["exit"]))
