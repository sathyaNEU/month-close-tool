"""The matching stand-in (Stage 15a, ADR-0031): one match set's run for one entity, written to Delta.

The Spark matching job waits for the rule compiler. Until then this job runs the pure-Python reference matcher, the one
Stage 3 scores against the generator's answer key, continued from the match set's state
(:mod:`close_engine.reference.match_run`). It is for sample volumes: it reads its inputs into Python.

1. **Claim** the writer fence with this attempt's token (first action).
2. **Read the snapshot** the run was started with, as ``close_ledger_reader`` through ``job_config_snapshots``, and
   recompute its SHA-256: a mismatch is refused. It holds the active versions of the match set and of the data sources
   it binds, the entity, and from Stage 15b the people's commands the run applies first, in the order they were made.
3. **Pin the inputs.** The first attempt records in ``ops.run_metrics``, once per run, the Delta version of every table
   the run reads: the landing tables, ``ref.calendars``, and the match set's own tables. Every attempt reads at those
   versions, so a retry sees what the first attempt saw, the match set's state before the run included, and decides
   the same rows.
4. **Plan** the run (:func:`close_engine.reference.match_run.plan_run`).
5. **Write**, each commit after a fence check and in this order: item versions (read back: another match set may
   have recorded other versions of shared items meanwhile, which refuses the run), group members, groups, timing
   classifications, the state log, and last the items, the run's commit point. Every MERGE is insert-only on
   deterministic keys, but those of the two current-state tables (items and groups), which update what differs, and
   every MERGE names the partitions it writes. A crash part way is completed by the retry. Then the run's totals in
   ``ops.run_metrics``, and its manifest.
6. **Check** the fence again, and print one ``CLOSE_JOB_RESULT`` line with the run's totals and each command's
   outcome (applied, or refused with the reason), which the app records when it settles the run; and from Stage
   15b-3 the items open past the match set's threshold (its exceptions, the oldest first) and the items the run
   matched or voided, whose exceptions end.

A refusal is a result, not a failure: the run ends ``refused`` with the reason, and its items are not written, so
nothing it decided takes effect.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC
from pathlib import Path
from typing import Any, Final

from pyspark.sql import Column, SparkSession
from pyspark.sql import functions as F

from close_contracts.binding import registered_columns
from close_contracts.canonical_json import content_sha256
from close_contracts.config.data_source import DataSource, is_registered
from close_contracts.config.match_set import MatchSet
from close_contracts.matching_commands import MatchingCommand
from close_contracts.resolver import TableResolver, resolver_for
from close_contracts.table_schemas import ALL_TABLES, REGISTRY, TableSchema
from close_contracts.tables import LogicalTable, Tables
from close_engine import __version__ as ENGINE_VERSION
from close_engine.faults import pause_point
from close_engine.io.fence import Fence, FencedError
from close_engine.io.manifest import write_manifest
from close_engine.io.rows import insert_missing, upsert
from close_engine.io.tables import current_version, read_registered, read_table, registered_version
from close_engine.jobs import RESULT_PREFIX
from close_engine.jobs.journal_reference import calendars_from
from close_engine.ledger_reader import Lakebase, add_lakebase_args, fetch, lakebase_from_args
from close_engine.reference.match_run import LIVE, Plan, RefusedError, SourceRows, State, plan_run
from close_engine.reference.uploads import keyed, upload_rows
from close_engine.runctx import RunContext, add_contract_args, context_from_args
from close_engine.session import get_session

JOB: Final = "match_ref"
EXIT_FENCED: Final = 3
PIN: Final = "input.version"
BY_KEY: Final = {t.table.key: t.table for t in ALL_TABLES}
SNAPSHOT_SQL: Final = "SELECT content FROM job_config_snapshots WHERE snapshot_hash = %s"
STATE: Final = (  # pinned in this order: a table is pinned after the ones written after it (items last)
    Tables.MATCH_ITEMS,
    Tables.MATCH_ITEM_VERSIONS,
    Tables.MATCH_TIMING_CLASSIFICATIONS,
    Tables.MATCH_GROUPS,
    Tables.MATCH_GROUP_ITEMS,
)


class _StoppedError(Exception):
    def __init__(self, err: FencedError) -> None:
        self.err = err


def read_snapshot(snapshot_hash: str, lakebase: Lakebase | None = None) -> dict[str, Any]:
    """The run's snapshot, as ``close_ledger_reader`` (:mod:`close_engine.ledger_reader`): visible only while the
    run is in progress."""
    found = fetch(lakebase, SNAPSHOT_SQL, (snapshot_hash,))
    if not found:
        raise RefusedError(f"snapshot {snapshot_hash} is not visible (is its run still in progress?)")
    content: dict[str, Any] = found[0]["content"]
    return content


def configuration_from(snapshot: Mapping[str, Any]) -> tuple[MatchSet, list[DataSource], str]:
    """The match set, the data sources it binds (each once), and the entity."""
    match_set = MatchSet.model_validate(snapshot["match_set"]["spec"])
    sources = {s["spec"]["source_id"]: DataSource.model_validate(s["spec"]) for s in snapshot["data_sources"]}
    bound = sorted({b.source_id for b in match_set.sources})
    missing = [s for s in bound if s not in sources]
    if missing:
        raise RefusedError(f"the snapshot lacks the data sources {missing}")
    return match_set, [sources[s] for s in bound], str(snapshot["entity_id"])


def commands_from(snapshot: Mapping[str, Any]) -> list[tuple[str, MatchingCommand]]:
    """The people's commands the run applies first (Stage 15b), in the order the app put them: refused if one is
    malformed, since the app checks each with the same contract when it records it."""
    out: list[tuple[str, MatchingCommand]] = []
    for entry in snapshot.get("commands", ()):
        try:
            out.append((str(entry["command_id"]), MatchingCommand.model_validate(entry["command"])))
        except (KeyError, TypeError, ValueError) as exc:
            raise RefusedError(f"the snapshot holds a malformed command: {exc}") from None
    return out


def configuration_hash(snapshot: Mapping[str, Any]) -> str:
    """The digest of what the run runs: the match set's and data sources' versions, as the app records it."""
    return content_sha256({"match_set": snapshot["match_set"], "data_sources": snapshot["data_sources"]})


def _landing(source: DataSource) -> LogicalTable | str:
    """The table a source reads: a platform landing table, or a table registered from the workspace by its three-part
    name (Stage 15e-2)."""
    if is_registered(source.landing_table):
        return source.landing_table
    table = BY_KEY.get(source.landing_table)
    if table is None:
        raise RefusedError(f"{source.source_id} reads {source.landing_table}, which is not a registered table")
    return table


def _key(table: LogicalTable | str) -> str:
    """How a run pins a table: a platform table by its key, a registered one by its name."""
    return table if isinstance(table, str) else table.key


def tables_from(snapshot: Mapping[str, Any], sources: Sequence[DataSource]) -> dict[str, dict[str, Any]]:
    """The columns of each registered table the sources read, as the app put them in the snapshot (Stage 15e-2): the
    run never reads the app's registry. Refused when one is missing."""
    given = snapshot.get("tables") or {}
    found: dict[str, dict[str, Any]] = {}
    for s in sources:
        if not is_registered(s.landing_table):
            continue
        columns = given.get(s.landing_table)
        if not isinstance(columns, list) or not columns:
            raise RefusedError(f"the snapshot lacks the columns of {s.landing_table}, which {s.source_id} reads")
        found[s.landing_table] = dict(registered_columns(columns))
    return found


def _rows(
    spark: SparkSession, resolver: TableResolver, table: LogicalTable, version: int, where: Column | None = None
) -> list[dict[str, Any]]:
    df = read_table(spark, resolver, table, version=version)
    found: list[dict[str, Any]] = (df if where is None else df.where(where)).toArrow().to_pylist()
    return found


def _latest(rows: Iterable[Mapping[str, Any]], order: Sequence[str]) -> dict[str, Mapping[str, Any]]:
    """Each item's last row by ``order``."""
    out: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        held = out.get(row["item_id"])
        if held is None or tuple(row[k] for k in order) > tuple(held[k] for k in order):
            out[str(row["item_id"])] = row
    return out


class _Job:
    """One attempt's reads and writes."""

    def __init__(self, spark: SparkSession, resolver: TableResolver, ctx: RunContext, fence: Fence) -> None:
        self.spark, self.resolver, self.ctx, self.fence = spark, resolver, ctx, fence
        self.recorded = True

    def check(self, stage: str) -> None:
        try:
            self.fence.check(stage)
        except FencedError as err:
            raise _StoppedError(err) from None
        pause_point(stage)

    def pins(self, tables: Sequence[LogicalTable | str]) -> dict[str, int]:
        """The Delta version of each input for the run: recorded once, by the run's first attempt to get here. A
        table registered from the workspace is pinned as a landing table is (Stage 15e-2)."""
        metrics = read_table(self.spark, self.resolver, Tables.OPS_RUN_METRICS)
        earlier = metrics.where((F.col("run_id") == F.lit(self.ctx.run_id)) & (F.col("metric") == F.lit(PIN)))
        pinned = {str(r["dimension"]): int(r["value"]) for r in earlier.toArrow().to_pylist()}
        missing = [t for t in tables if _key(t) not in pinned]
        if missing:
            now = {
                _key(t): (
                    registered_version(self.spark, self.resolver, t)
                    if isinstance(t, str)
                    else current_version(self.spark, self.resolver, t)
                )
                for t in missing
            }
            self.check("before_pins")
            self.write(REGISTRY[Tables.OPS_RUN_METRICS], [self.metric(PIN, k, v) for k, v in now.items()], None)
            pinned |= now
        return {_key(t): pinned[_key(t)] for t in tables}

    def metric(self, name: str, dimension: str, value: int | None, text: str | None = None) -> dict[str, Any]:
        return {
            "run_id": self.ctx.run_id,
            "attempt": self.ctx.attempt,
            "fencing_token": self.ctx.fencing_token,
            "job": JOB,
            "metric": name,
            "dimension": dimension,
            "value": value,
            "text": text,
            "recorded_at": self.ctx.requested_at,
        }

    def write(
        self, schema: TableSchema, rows: list[dict[str, Any]], within: Column | None, *, merge: bool = False
    ) -> None:
        if not rows:
            return
        writer = upsert if merge else insert_missing
        metadata = self.ctx.commit_metadata()
        recorded = writer(self.spark, self.resolver, schema, rows, within=within, metadata=metadata)
        self.recorded = recorded and self.recorded

    def state(self, match_set_id: str, sources: Sequence[str], pins: Mapping[str, int]) -> State:
        """What earlier runs left for the match set, at the pinned versions."""
        ms = F.col("match_set_id") == F.lit(match_set_id)

        def rows(table: LogicalTable, where: Column) -> list[dict[str, Any]]:
            return _rows(self.spark, self.resolver, table, pins[table.key], where)

        items = {str(r["item_id"]): r for r in rows(Tables.MATCH_ITEMS, ms)}
        versions = rows(Tables.MATCH_ITEM_VERSIONS, F.col("data_source_id").isin(list(sources)))
        timing = rows(Tables.MATCH_TIMING_CLASSIFICATIONS, ms)
        live = F.col("status").isin(sorted(LIVE))
        groups = {str(r["group_id"]): r for r in rows(Tables.MATCH_GROUPS, ms & live)}
        members: dict[str, list[str]] = {}
        for r in rows(Tables.MATCH_GROUP_ITEMS, ms):
            if r["group_id"] in groups:
                members.setdefault(str(r["group_id"]), []).append(str(r["item_id"]))
        return State(
            items=items,
            versions=_latest(versions, ("item_version",)),
            groups=groups,
            members=members,
            timing=_latest(timing, ("classified_at", "run_id")),
        )

    def versions_agree(self, plan: Plan, sources: Sequence[str]) -> None:
        """Every version this run planned is in the table as planned: another match set binding the same source may
        have recorded other versions of the same items since the pins."""
        if not plan.item_versions:
            return
        planned = {(r["item_id"], r["item_version"]): (r["row_hash"], r["is_void"]) for r in plan.item_versions}
        ids = sorted({item for item, _ in planned})
        table = read_table(self.spark, self.resolver, Tables.MATCH_ITEM_VERSIONS)
        found = table.where(F.col("data_source_id").isin(list(sources)) & F.col("item_id").isin(ids))
        written = {
            (r["item_id"], r["item_version"]): (r["row_hash"], r["is_void"]) for r in found.toArrow().to_pylist()
        }
        other = sorted(k for k, v in planned.items() if written.get(k) != v)
        if other:
            raise RefusedError(
                f"another run recorded other versions of {len(other)} items while this one ran (first: {other[0]}): "
                "run it again"
            )

    def commit(self, plan: Plan, match_set_id: str, sources: Sequence[str]) -> None:
        """The plan's rows, in order, the items last."""
        ms = F.col("t.match_set_id") == F.lit(match_set_id)
        self.check("before_versions")
        self.write(
            REGISTRY[Tables.MATCH_ITEM_VERSIONS], plan.item_versions, F.col("t.data_source_id").isin(list(sources))
        )
        self.versions_agree(plan, sources)
        steps = (
            ("before_group_items", Tables.MATCH_GROUP_ITEMS, plan.group_items, False),
            ("before_groups", Tables.MATCH_GROUPS, plan.groups, True),
            ("before_timing", Tables.MATCH_TIMING_CLASSIFICATIONS, plan.timing, False),
            ("before_state_log", Tables.MATCH_ITEM_STATE_LOG, plan.state_log, False),
            ("before_items", Tables.MATCH_ITEMS, plan.items, True),
        )
        for stage, table, rows, merge in steps:
            self.check(stage)
            self.write(REGISTRY[table], rows, ms, merge=merge)

    def totals(self, plan: Plan, match_set_id: str, entity_id: str) -> None:
        """The run's control totals, per-rule metrics and digest, in ``ops.run_metrics``, and its manifest."""
        totals, where = plan.totals, f"{match_set_id}/{entity_id}"
        rows = [self.metric(f"control_total.{k}", where, int(totals[k])) for k in _COUNTED]
        rows += [self.metric(f"status.{k}", where, int(v)) for k, v in totals["statuses"].items()]
        rows += [self.metric(f"groups.{k}", where, int(v)) for k, v in totals["groups"].items()]
        rows += [self.metric(f"commands.{k}", where, int(v)) for k, v in totals["commands"].items()]
        rows += [
            self.metric(f"rule.{name}", f"{where}/{rule}", int(value))
            for rule, metrics in totals["by_rule"].items()
            for name, value in metrics.items()
        ]
        rows.append(self.metric("digest", where, None, str(totals["digest"])))
        self.check("before_totals")
        self.write(REGISTRY[Tables.OPS_RUN_METRICS], rows, None)
        written = sum(int(n) for n in totals["rows"].values())
        write_manifest(
            self.spark,
            self.resolver,
            self.ctx,
            job=JOB,
            rows_by_entity={entity_id: written},
            digests_by_entity={entity_id: str(totals["digest"])},
        )


_COUNTED: Final = (
    "items",
    "held",
    "pool",
    "new_items",
    "corrected",
    "voided",
    "matched",
    "suggested",
    "in_transit",
    "open",
    "exceptions",
)


def _parse(argv: Sequence[str] | None) -> tuple[RunContext, str, str, str, Path | None, Lakebase | None]:
    parser = argparse.ArgumentParser(prog="close-job match_ref", description=__doc__)
    add_contract_args(parser)
    add_lakebase_args(parser)
    parser.add_argument("--match-set-id", required=True)
    parser.add_argument("--entity-id", required=True)
    parser.add_argument("--snapshot-hash", required=True)
    parser.add_argument("--result-file", type=Path, default=None, help="also write the JSON result here")
    args = parser.parse_args(argv)
    return (
        context_from_args(parser, args),
        args.match_set_id,
        args.entity_id,
        args.snapshot_hash,
        args.result_file,
        lakebase_from_args(parser, args),
    )


def _emit(result: Mapping[str, object], result_file: Path | None) -> None:
    line = json.dumps(result, sort_keys=True, default=str)
    sys.stdout.write(f"{RESULT_PREFIX}{line}\n")
    sys.stdout.flush()
    if result_file is not None:
        result_file.write_text(line + "\n", encoding="utf-8")


def _prepare(
    job: _Job, snapshot_hash: str, match_set_id: str, entity_id: str, lakebase: Lakebase | None
) -> tuple[dict[str, Any], Plan, dict[str, int]]:
    """The verified snapshot, the run's plan from its pinned inputs, and the pins; or a refusal."""
    snapshot = read_snapshot(snapshot_hash, lakebase)
    if content_sha256(snapshot) != snapshot_hash:
        raise RefusedError("the snapshot's content doesn't hash to the run's snapshot hash")
    match_set, sources, snapshot_entity = configuration_from(snapshot)
    if (match_set.match_set_id, snapshot_entity) != (match_set_id, entity_id):
        raise RefusedError(f"the snapshot is {match_set.match_set_id} for {snapshot_entity}, not this run's")
    landing = {s.source_id: _landing(s) for s in sources}
    registered = tables_from(snapshot, sources)
    pins = job.pins([*STATE, Tables.REF_CALENDARS, *sorted(set(landing.values()), key=_key)])
    calendars = calendars_from(_rows(job.spark, job.resolver, Tables.REF_CALENDARS, pins[Tables.REF_CALENDARS.key]))
    rows = []
    for s in sources:
        table = landing[s.source_id]
        version = pins[_key(table)]
        if isinstance(table, str):  # Stage 15e-2: a registered table, read at its pinned version
            found = read_registered(job.spark, job.resolver, table, version=version).toArrow().to_pylist()
            rows.append(SourceRows(s, found, version, registered[table]))
        elif s.kind == "upload":  # Stage 15e-1: its rows for the entity in landing.matching_uploads, typed by layout
            mine = (F.col("source_id") == s.source_id) & (F.col("entity_id") == entity_id)
            uploaded = _rows(job.spark, job.resolver, table, version, mine)
            rows.append(SourceRows(keyed(s), upload_rows(s, uploaded), version))
        else:
            rows.append(SourceRows(s, _rows(job.spark, job.resolver, table, version), version))
    at = job.ctx.requested_at.astimezone(UTC)  # the run's clock: jobs never read the wall clock
    state = job.state(match_set_id, [s.source_id for s in sources], pins)
    plan = plan_run(
        match_set,
        entity_id,
        rows,
        state,
        run_id=job.ctx.run_id,
        at=at,
        as_of=at.date(),
        calendars=calendars,
        commands=commands_from(snapshot),
    )
    return snapshot, plan, pins


def main(argv: Sequence[str] | None = None) -> int:
    ctx, match_set_id, entity_id, snapshot_hash, result_file, lakebase = _parse(argv)
    spark = get_session("close-match-reference")
    resolver = resolver_for(ctx.root_uri)
    fence = Fence(spark, resolver, ctx, job=JOB)
    job = _Job(spark, resolver, ctx, fence)
    base: dict[str, object] = {
        "job": JOB,
        "run_id": ctx.run_id,
        "attempt": ctx.attempt,
        "fencing_token": ctx.fencing_token,
        "match_set_id": match_set_id,
        "entity_id": entity_id,
        "snapshot_hash": snapshot_hash,
        "engine_version": ENGINE_VERSION,
        "fenced": False,
    }
    fence.claim()
    pause_point("after_claim")
    try:
        snapshot, plan, pins = _prepare(job, snapshot_hash, match_set_id, entity_id, lakebase)
        sources = sorted({b.source_id for b in MatchSet.model_validate(snapshot["match_set"]["spec"]).sources})
        job.commit(plan, match_set_id, sources)
        job.totals(plan, match_set_id, entity_id)
        job.check("after_commit")
    except RefusedError as refused:
        _emit({**base, "refused": str(refused)}, result_file)
        return 0
    except _StoppedError as fenced:
        err = fenced.err
        _emit({**base, "fenced": True, "fenced_stage": err.stage, "highest_token": err.highest}, result_file)
        return EXIT_FENCED
    _emit(
        {
            **base,
            "configuration_hash": configuration_hash(snapshot),
            "match_set_version": int(snapshot["match_set"]["version"]),
            "inputs": pins,
            **plan.totals,
            "command_outcomes": plan.commands,
            "exception_items": plan.exceptions,  # Stage 15b-3: the oldest open past the threshold
            "cleared_items": plan.cleared,
            "commit_metadata": job.recorded,
        },
        result_file,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
