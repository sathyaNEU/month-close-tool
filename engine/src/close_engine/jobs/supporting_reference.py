"""The supporting-balances stand-in (Stage 8c-2, ADR-0023): the subledger side of templates 8 and 12 for one entity,
from the lake, for every period from the first with data to the one the run names.

It runs the pure-Python reference (:mod:`close_engine.reference.supporting`) over its inputs, read into Python, so it
is for sample volumes only, like the journaling stand-in. It writes nothing to the lake: its one ``CLOSE_JOB_RESULT``
line carries every balance and the digest of its inputs, and the control plane keeps them with the run. Reading only,
it needs no writer fence.

A refusal is a result, not a failure: inputs it can't compute from exactly (a missing rate or currency, an entry it
can't read) end the run ``refused`` with the reason.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from close_contracts.resolver import PathTableResolver
from close_contracts.table_schemas import ALL_TABLES
from close_engine import __version__ as ENGINE_VERSION
from close_engine.io.digest import dataframe_digest
from close_engine.io.tables import read_table
from close_engine.jobs import RESULT_PREFIX
from close_engine.jobs.journal_reference import inputs_digest
from close_engine.reference.supporting import INPUTS, SupportingInputError, compute
from close_engine.runctx import RunContext, add_contract_args, context_from_args
from close_engine.session import get_session

BY_KEY: Final = {t.table.key: t.table for t in ALL_TABLES}
PERIOD: Final = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def _parse(argv: Sequence[str] | None) -> tuple[RunContext, str, str, Path | None]:
    parser = argparse.ArgumentParser(prog="close-job supporting_ref", description=__doc__)
    add_contract_args(parser)
    parser.add_argument("--entity-id", required=True)
    parser.add_argument("--through", required=True, help="the last period to compute (YYYY-MM)")
    parser.add_argument("--result-file", type=Path, default=None, help="also write the JSON result here")
    args = parser.parse_args(argv)
    if not PERIOD.fullmatch(args.through):
        parser.error(f"--through must be a period (YYYY-MM): {args.through!r}")
    return context_from_args(parser, args), args.entity_id, args.through, args.result_file


def _emit(result: dict[str, object], result_file: Path | None) -> None:
    line = json.dumps(result, sort_keys=True, default=str)
    sys.stdout.write(f"{RESULT_PREFIX}{line}\n")
    sys.stdout.flush()
    if result_file is not None:
        result_file.write_text(line + "\n", encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    ctx, entity_id, through, result_file = _parse(argv)
    spark = get_session("close-supporting-reference")
    resolver = PathTableResolver(lake_root=ctx.root_uri)
    base: dict[str, object] = {
        "job": "supporting_ref",
        "run_id": ctx.run_id,
        "attempt": ctx.attempt,
        "fencing_token": ctx.fencing_token,
        "entity_id": entity_id,
        "through": through,
        "engine_version": ENGINE_VERSION,
        "fenced": False,
    }
    frames = {key: read_table(spark, resolver, BY_KEY[key]) for key in INPUTS}
    digest = inputs_digest({key: dataframe_digest(df) for key, df in frames.items()})
    tables = {key: df.toArrow().to_pylist() for key, df in frames.items()}
    try:
        balances = compute(tables, entity_id, through)
    except SupportingInputError as refused:
        _emit({**base, "inputs_digest": digest, "refused": str(refused)}, result_file)
        return 0
    _emit(
        {
            **base,
            "inputs_digest": digest,
            "balances": [
                {
                    "period": b.period,
                    "source": b.source,
                    "currency": b.currency,
                    "balance_minor": b.balance_minor,
                    "components": dict(b.components),
                }
                for b in balances
            ],
        },
        result_file,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
