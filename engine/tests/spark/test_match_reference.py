"""The matching stand-in on a local lake (Gate 15a).

- **It equals the plan, through Delta.** The generator's ``tiny`` rows (seed 11) are written to a lake, and the job runs
  a template match set for US01. Its Delta rows (item versions, items, groups and their members, the state log) equal
  the plan worked out in memory on the same rows, and its digest the reference matcher's.
- **Reruns** write nothing to the match set's tables.
- **Corrections:** a landing row changed in Delta breaks its group, and the next run matches its items again.
- **Crashes:** a run that dies before committing its items is completed by the retry, from the inputs the first
  attempt pinned, though the landing table has grown since; nothing is written twice.
- **Refusals and fencing:** a tampered snapshot, another entity's snapshot, and a match set that doesn't cover the
  entity write nothing; a writer fenced between its commits writes no groups or items.
- **People's commands** (Stage 15b-2) in the snapshot are applied first, in order: a group unmatched holds its items
  and names its command in the lake; a stale command is refused; each outcome is in the result line and the run's
  metrics, and the commands don't change the configuration's hash.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from close_contracts.canonical_json import content_sha256
from close_contracts.config.match_set import MatchSet
from close_contracts.default_sources import DEFAULT_SOURCES
from close_contracts.matching_commands import CommandKind, ItemRef, MatchingCommand
from close_contracts.personal import TEST_KEY, Tokenizer
from close_contracts.resolver import PathTableResolver
from close_contracts.table_schemas import ITEM_FIELD_NAMES, REGISTRY
from close_contracts.tables import LogicalTable, Tables
from close_contracts.templates import BY_ID
from close_datagen.generate import generate
from close_datagen.job import run as generate_lake
from close_datagen.profiles import PROFILES
from close_datagen.world import CALENDARS
from close_datagen.writer import write
from close_engine.io.fence import Fence
from close_engine.io.tables import current_version, delta_table, read_table
from close_engine.jobs import RESULT_PREFIX, match_reference
from close_engine.reference.match_run import SourceRows, State, plan_run
from close_engine.runctx import RunContext

pytestmark = pytest.mark.spark
GENERATOR_RUN = "6" * 32
ENTITY = "US01"
BANK = "t3_stripe_bank_bai2_us01"
AT = datetime(2026, 10, 1, 9, tzinfo=UTC)
SOURCES = {s.source_id: s for s in DEFAULT_SOURCES}
MATCH = (
    Tables.MATCH_ITEMS,
    Tables.MATCH_ITEM_VERSIONS,
    Tables.MATCH_GROUPS,
    Tables.MATCH_GROUP_ITEMS,
    Tables.MATCH_ITEM_STATE_LOG,
)


def _ctx(root: Path) -> RunContext:
    return RunContext(
        run_id=GENERATOR_RUN,
        attempt=1,
        lease_resource="datagen:lake",
        fencing_token=1,
        requested_at=datetime(2026, 9, 28, tzinfo=UTC),
        root_uri=root.as_uri(),
        request_id=None,
    )


def _lake(root: Path) -> Path:
    assert generate_lake(_ctx(root), "tiny", 11, TEST_KEY)["ok"]
    return root


def snapshot(match_set: MatchSet, entity: str = ENTITY) -> dict[str, Any]:
    """The run's snapshot as the app writes it: the match set's and its data sources' active versions, the entity."""
    bound = sorted({b.source_id for b in match_set.sources})
    return {
        "match_set": {"config_id": match_set.match_set_id, "version": 1, "spec": match_set.model_dump(mode="json")},
        "data_sources": [{"config_id": s, "version": 1, "spec": SOURCES[s].model_dump(mode="json")} for s in bound],
        "entity_id": entity,
    }


def _run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    root: Path,
    content: dict[str, Any],
    *,
    run: str,
    token: int,
    attempt: int = 1,
    entity: str = ENTITY,
    claimed: str | None = None,
) -> tuple[int, dict[str, Any]]:
    monkeypatch.setattr(match_reference, "read_snapshot", lambda _h, _lakebase=None: content)
    match_set_id = content["match_set"]["config_id"]
    claimed = claimed or content_sha256(content)
    code = match_reference.main(
        [
            "--run-id", run, "--attempt", str(attempt), "--lease-resource", f"match:{match_set_id}.{entity}",
            "--fencing-token", str(token), "--requested-at", AT.isoformat(), "--root-uri", root.as_uri(),
            "--match-set-id", match_set_id, "--entity-id", entity, "--snapshot-hash", claimed,
        ]
    )  # fmt: skip
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(RESULT_PREFIX)]
    assert len(lines) == 1
    result: dict[str, Any] = json.loads(lines[0][len(RESULT_PREFIX) :])
    return code, result


def _lake_rows(spark: SparkSession, root: Path, table: LogicalTable, match_set_id: str = BANK) -> list[dict[str, Any]]:
    df = read_table(spark, PathTableResolver(lake_root=root.as_uri()), table)
    column = "data_source_id" if table == Tables.MATCH_ITEM_VERSIONS else "match_set_id"
    wanted = (
        sorted({b.source_id for b in BY_ID[match_set_id].sources}) if column == "data_source_id" else [match_set_id]
    )
    rows: list[dict[str, Any]] = df.where(F.col(column).isin(wanted)).toArrow().to_pylist()
    return rows


def _versions(spark: SparkSession, root: Path) -> dict[str, int]:
    resolver = PathTableResolver(lake_root=root.as_uri())
    return {t.key: current_version(spark, resolver, t) for t in MATCH}


def _by(rows: list[dict[str, Any]], *columns: str) -> set[tuple[Any, ...]]:
    return {tuple(r[c] for c in columns) for r in rows}


ITEM = ("item_id", "data_source_id", "role", "item_version", "status", "group_id", "suggestion_group_id", "cleared_on")
GROUP = ("group_id", "rule_id", "match_type", "status", "ambiguous", "currency", "difference_minor", "reason_code")
MEMBER = ("group_id", "item_id", "item_version", "role", "amount_minor")
MOVE = ("item_id", "seq", "from_status", "to_status", "group_id", "reason")


def test_the_stand_in_writes_the_plan_reruns_write_nothing_and_a_correction_is_matched_again(
    spark: SparkSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _lake(tmp_path)
    bank = BY_ID[BANK]
    code, result = _run(monkeypatch, capsys, root, snapshot(bank), run="a" * 32, token=1)
    assert (code, "refused" in result, result["fenced"]) == (0, False, False), result
    rows = generate(11, PROFILES["tiny"], GENERATOR_RUN, tokenizer=Tokenizer(TEST_KEY)).rows
    landing = [
        SourceRows(SOURCES[s], rows[SOURCES[s].landing_table], 0) for s in sorted({b.source_id for b in bank.sources})
    ]
    expected = plan_run(bank, ENTITY, landing, State(), run_id="a" * 32, at=AT, as_of=AT.date(), calendars=CALENDARS)
    assert result["digest"] == expected.totals["digest"]
    assert (result["items"], result["matched"], result["groups"]) == (
        expected.totals["items"],
        expected.totals["matched"],
        expected.totals["groups"],
    )
    assert _by(_lake_rows(spark, root, Tables.MATCH_ITEMS), *ITEM) == _by(expected.items, *ITEM)
    assert _by(_lake_rows(spark, root, Tables.MATCH_GROUPS), *GROUP) == _by(expected.groups, *GROUP)
    assert _by(_lake_rows(spark, root, Tables.MATCH_GROUP_ITEMS), *MEMBER) == _by(expected.group_items, *MEMBER)
    assert _by(_lake_rows(spark, root, Tables.MATCH_ITEM_STATE_LOG), *MOVE) == _by(expected.state_log, *MOVE)
    content = ("item_id", "item_version", *ITEM_FIELD_NAMES, "source_table", "source_key", "is_void")
    assert _by(_lake_rows(spark, root, Tables.MATCH_ITEM_VERSIONS), *content) == _by(expected.item_versions, *content)
    assert result["configuration_hash"] == match_reference.configuration_hash(snapshot(bank))
    assert set(result["inputs"]) >= {"landing.stripe_payouts", "landing.bank_statement_lines", "match.items"}

    # A rerun of the same inputs: nothing to write, and no commit to the match set's tables.
    before = _versions(spark, root)
    code, again = _run(monkeypatch, capsys, root, snapshot(bank), run="b" * 32, token=2)
    assert (code, again["rows"], again["held"]) == (0, dict.fromkeys(again["rows"], 0), expected.totals["matched"])
    assert _versions(spark, root) == before

    # A bank line corrected in the landing table: its group breaks, and the run matches the pair again.
    resolver = PathTableResolver(lake_root=root.as_uri())
    group = next(g for g in expected.groups if g["status"] == "active")
    line = next(
        r for r in expected.item_versions
        if r["data_source_id"] == "bank_bai2"
        and r["item_id"] in {m["item_id"] for m in expected.group_items if m["group_id"] == group["group_id"]}
    )  # fmt: skip
    statement, number = json.loads(line["source_key"])
    lines = next(t for t in REGISTRY if t.key == "landing.bank_statement_lines")
    delta_table(spark, resolver, lines).update(
        (F.col("statement_id") == statement) & (F.col("line_id") == number),
        {"text": F.concat(F.col("text"), F.lit(" CORRECTED"))},
    )
    code, corrected = _run(monkeypatch, capsys, root, snapshot(bank), run="c" * 32, token=3)
    assert (code, corrected["corrected"], corrected["groups"]["broken"], corrected["groups"]["automatic"]) == (
        0,
        1,
        1,
        1,
    )
    groups = {r["group_id"]: r for r in _lake_rows(spark, root, Tables.MATCH_GROUPS)}
    assert (groups[group["group_id"]]["status"], groups[group["group_id"]]["reason_code"]) == (
        "broken",
        "source_corrected",
    )
    items = {r["item_id"]: r for r in _lake_rows(spark, root, Tables.MATCH_ITEMS)}
    now = items[line["item_id"]]
    assert (now["status"], now["item_version"], groups[now["group_id"]]["status"]) == ("matched", 2, "active")
    assert now["group_id"] != group["group_id"]
    assert len(groups) == len(expected.groups) + 1  # one update and one new group, nothing written twice


def test_a_run_that_dies_before_its_items_is_completed_by_the_retry_from_its_pinned_inputs(
    spark: SparkSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _lake(tmp_path)
    bank = BY_ID[BANK]
    real = match_reference.upsert

    def dies_before_the_items(spark_: SparkSession, resolver_: Any, schema: Any, *a: Any, **kw: Any) -> bool:
        if schema.table == Tables.MATCH_ITEMS:
            raise RuntimeError("the driver died")
        return real(spark_, resolver_, schema, *a, **kw)

    monkeypatch.setattr(match_reference, "upsert", dies_before_the_items)
    monkeypatch.setattr(match_reference, "read_snapshot", lambda _h, _lakebase=None: snapshot(bank))
    with pytest.raises(RuntimeError, match="the driver died"):
        match_reference.main(
            [
                "--run-id", "d" * 32, "--attempt", "1", "--lease-resource", f"match:{BANK}.{ENTITY}",
                "--fencing-token", "1", "--requested-at", AT.isoformat(), "--root-uri", root.as_uri(),
                "--match-set-id", BANK, "--entity-id", ENTITY, "--snapshot-hash", content_sha256(snapshot(bank)),
            ]
        )  # fmt: skip
    capsys.readouterr()
    groups = _lake_rows(spark, root, Tables.MATCH_GROUPS)
    assert groups
    assert _lake_rows(spark, root, Tables.MATCH_ITEMS) == []
    # The landing table grows before the retry: one more US01 payout, which the retry must not see.
    resolver = PathTableResolver(lake_root=root.as_uri())
    payouts = next(s for t, s in REGISTRY.items() if t.key == "landing.stripe_payouts")
    one = read_table(spark, resolver, payouts.table).where(F.col("account_id") == "acct_1PlatformUS01").limit(1)
    write(spark, resolver, payouts, [one.toArrow().to_pylist()[0] | {"id": "po_ZZLATE"}], metadata="late", append=True)

    monkeypatch.setattr(match_reference, "upsert", real)
    code, retry = _run(monkeypatch, capsys, root, snapshot(bank), run="d" * 32, token=2, attempt=2)
    assert code == 0, retry
    items = _lake_rows(spark, root, Tables.MATCH_ITEMS)
    assert len(items) == retry["items"] == 6  # the late payout isn't among them: the inputs are the first attempt's
    assert _by(_lake_rows(spark, root, Tables.MATCH_GROUPS), *GROUP) == _by(groups, *GROUP)  # written once
    assert {r["group_id"] for r in items if r["group_id"]} <= {r["group_id"] for r in groups}
    # The next run sees the late payout.
    code, later = _run(monkeypatch, capsys, root, snapshot(bank), run="e" * 32, token=3)
    assert (code, later["new_items"], later["items"]) == (0, 1, 7)


def test_refusals_and_a_fenced_writer_commit_no_items(
    spark: SparkSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _lake(tmp_path)
    bank = BY_ID[BANK]
    _, tampered = _run(monkeypatch, capsys, root, snapshot(bank), run="1" * 32, token=1, claimed="0" * 64)
    assert "doesn't hash" in tampered["refused"]
    _, other = _run(monkeypatch, capsys, root, snapshot(bank, "UK01"), run="2" * 32, token=2)
    assert "not this run's" in other["refused"]
    _, uncovered = _run(monkeypatch, capsys, root, snapshot(bank, "UK01"), run="3" * 32, token=3, entity="UK01")
    assert "doesn't cover UK01" in uncovered["refused"]
    assert _lake_rows(spark, root, Tables.MATCH_ITEMS) == []

    newer = RunContext(
        run_id="5" * 32,
        attempt=2,
        lease_resource=f"match:{BANK}.{ENTITY}",
        fencing_token=9,
        requested_at=AT,
        root_uri=root.as_uri(),
        request_id=None,
    )

    def a_retry_claims_after_the_members(name: str, *_: Any, **__: Any) -> bool:
        if name == "before_group_items":
            Fence(spark, PathTableResolver(lake_root=root.as_uri()), newer, job="match_ref").claim()
        return False

    monkeypatch.setattr(match_reference, "pause_point", a_retry_claims_after_the_members)
    code, fenced = _run(monkeypatch, capsys, root, snapshot(bank), run="4" * 32, token=4)
    assert (code, fenced["fenced"], fenced["fenced_stage"], fenced["highest_token"]) == (
        match_reference.EXIT_FENCED,
        True,
        "before_groups",
        9,
    )
    assert _lake_rows(spark, root, Tables.MATCH_GROUP_ITEMS)  # committed before the newer claim
    assert _lake_rows(spark, root, Tables.MATCH_GROUPS) == []
    assert _lake_rows(spark, root, Tables.MATCH_ITEMS) == []


def test_peoples_commands_in_the_snapshot_are_applied_first_and_their_outcomes_reported(
    spark: SparkSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _lake(tmp_path)
    bank = BY_ID[BANK]
    assert _run(monkeypatch, capsys, root, snapshot(bank), run="a" * 32, token=1)[0] == 0
    items = {r["item_id"]: r for r in _lake_rows(spark, root, Tables.MATCH_ITEMS)}
    group = min(r["group_id"] for r in _lake_rows(spark, root, Tables.MATCH_GROUPS) if r["status"] == "active")
    members = sorted(i for i, r in items.items() if r["group_id"] == group)
    unmatch = MatchingCommand(
        kind=CommandKind.UNMATCH,
        match_set_id=BANK,
        entity_id=ENTITY,
        group_id=group,
        items=tuple(ItemRef(item_id=i, item_version=items[i]["item_version"]) for i in members),
        reason_code="wrong_pair",
    )
    stale = MatchingCommand(
        kind=CommandKind.RELEASE,
        match_set_id=BANK,
        entity_id=ENTITY,
        items=(ItemRef(item_id=members[0], item_version=9),),
    )
    content = {
        **snapshot(bank),
        "commands": [
            {"command_id": "c-1", "command": unmatch.model_dump(mode="json")},
            {"command_id": "c-2", "command": stale.model_dump(mode="json")},
        ],
    }
    code, result = _run(monkeypatch, capsys, root, content, run="b" * 32, token=2)
    assert code == 0, result
    assert result["command_outcomes"] == [
        {"command_id": "c-1", "kind": "unmatch", "outcome": "applied", "reason": None, "group_id": group},
        {
            "command_id": "c-2",
            "kind": "release",
            "outcome": "refused",
            "reason": f"item {members[0]} is at version 1 now, not 9",
            "group_id": None,
        },
    ]
    assert (result["commands"], result["groups"]["unmatched"]) == ({"applied": 1, "refused": 1}, 1)
    assert result["configuration_hash"] == match_reference.configuration_hash(snapshot(bank))  # not the commands'
    groups = {r["group_id"]: r for r in _lake_rows(spark, root, Tables.MATCH_GROUPS)}
    assert (groups[group]["status"], groups[group]["reason_code"], groups[group]["command_id"]) == (
        "unmatched",
        "wrong_pair",
        "c-1",
    )
    after = {r["item_id"]: r for r in _lake_rows(spark, root, Tables.MATCH_ITEMS)}
    assert {i: (after[i]["status"], after[i]["group_id"]) for i in members} == dict.fromkeys(members, ("held", None))
    moves = [r for r in _lake_rows(spark, root, Tables.MATCH_ITEM_STATE_LOG) if r["run_id"] == "b" * 32]
    assert _by(moves, "item_id", "from_status", "to_status", "reason", "command_id") == {
        (i, "matched", "held", "unmatched", "c-1") for i in members
    }
    resolver = PathTableResolver(lake_root=root.as_uri())
    metrics = read_table(spark, resolver, Tables.OPS_RUN_METRICS).where(F.col("run_id") == "b" * 32)
    counted = {r["metric"]: r["value"] for r in metrics.toArrow().to_pylist() if r["metric"].startswith("commands.")}
    assert counted == {"commands.applied": 1, "commands.refused": 1}

    # The next run without commands keeps the hold: the waterfall doesn't match the pair again.
    before = _versions(spark, root)
    code, again = _run(monkeypatch, capsys, root, snapshot(bank), run="c" * 32, token=3)
    assert (code, again["rows"], again["command_outcomes"]) == (0, dict.fromkeys(again["rows"], 0), [])
    assert _versions(spark, root) == before
