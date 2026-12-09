"""Erasing people from the vault (Stage 11d, ADR-0027): ``close-job pii_erase --tokens pii_...,pii_...``.

A person's tokens stay where they are (the landing tables, the books, the audit log). Only the vault rows that turn
those tokens back into values go, in every scope, so the books keep balancing and nobody can say whose they were.

Deletion vectors are off on the vault, so the delete rewrites the files that held the values. The files it replaced
stay readable by time travel for the vault's retention (``VAULT_RETENTION``, seven days). After that, a vacuum removes
them. Every erase run starts with that vacuum, so each run finishes the earlier erasures that are old enough.

1. Claim the writer fence (lease ``pii:vault``).
2. Vacuum the vault.
3. Check the fence, then delete every row of the tokens.
4. Check the fence again, and print one ``CLOSE_JOB_RESULT`` line: how many tokens were asked for and how many rows
   went. The line names no value.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from pyspark.sql import functions as F

from close_contracts.personal import TOKEN_RE
from close_contracts.resolver import resolver_for
from close_contracts.tables import Tables
from close_engine import __version__ as ENGINE_VERSION
from close_engine.faults import pause_point
from close_engine.io.fence import Fence, FencedError
from close_engine.io.rows import commit_metadata
from close_engine.io.tables import delta_table
from close_engine.jobs import RESULT_PREFIX
from close_engine.runctx import RunContext, add_contract_args, context_from_args
from close_engine.session import get_session

MAX_TOKENS: Final = 100  # one request: a person's tokens; the app asks for no more (job parameters stay small)


def parse_tokens(text: str) -> list[str]:
    tokens = list(dict.fromkeys(t.strip() for t in text.split(",") if t.strip()))
    if not tokens or len(tokens) > MAX_TOKENS:
        raise ValueError(f"--tokens takes 1 to {MAX_TOKENS} tokens")
    bad = [t for t in tokens if not TOKEN_RE.fullmatch(t)]
    if bad:
        raise ValueError(f"{len(bad)} of the --tokens are not tokens")  # never echo what was given
    return tokens


def _parse(argv: Sequence[str] | None) -> tuple[RunContext, list[str], Path | None]:
    parser = argparse.ArgumentParser(prog="close-job pii_erase", description=__doc__)
    add_contract_args(parser)
    parser.add_argument("--tokens", required=True, help="the tokens to erase, comma-separated")
    parser.add_argument("--result-file", type=Path, default=None, help="also write the JSON result here")
    args = parser.parse_args(argv)
    try:
        tokens = parse_tokens(args.tokens)
    except ValueError as exc:
        parser.error(str(exc))
    return context_from_args(parser, args), tokens, args.result_file


def _emit(result: dict[str, object], result_file: Path | None) -> None:
    line = json.dumps(result, sort_keys=True, default=str)
    sys.stdout.write(f"{RESULT_PREFIX}{line}\n")
    sys.stdout.flush()
    if result_file is not None:
        result_file.write_text(line + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    ctx, tokens, result_file = _parse(argv)
    spark = get_session("close-pii-erase")
    resolver = resolver_for(ctx.root_uri)
    fence = Fence(spark, resolver, ctx, job="pii_erase")
    base: dict[str, object] = {
        "job": "pii_erase",
        "run_id": ctx.run_id,
        "attempt": ctx.attempt,
        "fencing_token": ctx.fencing_token,
        "tokens": len(tokens),
        "engine_version": ENGINE_VERSION,
    }
    fence.claim()
    pause_point("after_claim")
    vault = delta_table(spark, resolver, Tables.PII_VAULT)
    with commit_metadata(spark, ctx.commit_metadata()):
        vault.vacuum()  # the vault's own retention: earlier erasures' files older than it go
    try:
        fence.check("before_commit")
    except FencedError as err:
        _emit({**base, "fenced": True, "fenced_stage": err.stage, "highest_token": err.highest}, result_file)
        return 0
    with commit_metadata(spark, ctx.commit_metadata()):
        vault.delete(F.col("token").isin(tokens))
    (last,) = vault.history(1).select("operation", "operationMetrics").collect()  # the delete's own commit
    deleted = int((last["operationMetrics"] or {}).get("numDeletedRows", 0)) if last["operation"] == "DELETE" else 0
    result: dict[str, object] = {**base, "fenced": False, "deleted_rows": deleted}
    try:
        fence.check("after_commit")
    except FencedError as err:
        result.update({"fenced": True, "fenced_stage": err.stage, "highest_token": err.highest})
    _emit(result, result_file)
    return 0
