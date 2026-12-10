"""Uploaded rows into the lake, and a matching run reading them (Gate 15e-1).

- **The upload stand-in** writes an upload's accepted rows to ``landing.matching_uploads``, each row's values as
  canonical JSON text, and reports how many the upload has. A retry writes nothing twice; an upload whose rows aren't
  visible (its ingest isn't running) is refused and writes nothing; a writer fenced before its rows writes none.
- **The matching stand-in reads them** through the source's file layout: a match set whose side b reads an upload
  source matches an uploaded row with the generator's Stripe payout it copies, in the entity it was uploaded for; the
  same row uploaded again with another amount is the item's next version, and its match is broken.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from close_contracts.canonical_json import content_sha256
from close_contracts.config.data_source import DataSource
from close_contracts.config.match_set import MatchSet
from close_contracts.resolver import PathTableResolver
from close_contracts.tables import LogicalTable, Tables
from close_contracts.templates import BY_ID
from close_engine.io.fence import Fence
from close_engine.io.tables import current_version, read_table
from close_engine.jobs import RESULT_PREFIX, match_reference, upload_reference
from close_engine.runctx import RunContext

from .test_match_reference import AT, ENTITY, SOURCES, _lake

UPLOAD = DataSource.model_validate(
    {
        "source_id": "payout_credits",
        "kind": "upload",
        "landing_table": "landing.matching_uploads",
        "file_columns": [
            {"name": "payout", "header": "Payout", "type": "text", "required": True},
            {"name": "credited_on", "header": "Credited on", "type": "date", "required": True},
            {"name": "amount", "header": "Amount", "type": "amount", "required": True},
            {"name": "currency", "header": "Currency", "type": "text", "required": True},
        ],
        "identity_key": ["payout"],
        "mapping": {
            "entity_id": {"col": "entity_id"},
            "currency": {"col": "currency"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"col": "currency"}]},
            "transaction_date": {"col": "credited_on"},
            "value_date": {"col": "credited_on"},
            "reference": {"col": "payout"},
        },
    }
)
TEMPLATE = BY_ID["t3_stripe_bank_bai2_us01"]
MATCH_SET = TEMPLATE.model_copy(
    update={
        "match_set_id": "t3_stripe_uploads_us01",
        "sources": tuple(
            b.model_copy(update={"source_id": UPLOAD.source_id, "scope": None}) if b.role.value == "b" else b
            for b in TEMPLATE.sources
        ),
    }
)
UPLOADS = Tables.LANDING_MATCHING_UPLOADS


def _resolver(root: Path) -> PathTableResolver:
    return PathTableResolver(lake_root=root.as_uri())


def _uploaded(spark: SparkSession, root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = read_table(spark, _resolver(root), UPLOADS).orderBy("upload_id", "row_number")
    return rows.toArrow().to_pylist()  # type: ignore[attr-defined, no-any-return]


def _view_rows(upload_id: str, at: datetime, rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """An upload's rows as ``job_upload_rows`` shows them while its ingest runs."""
    return [
        {"source_id": UPLOAD.source_id, "entity_id": ENTITY, "upload_id": upload_id, "uploaded_at": at,
         "row_number": n, "row_values": values}
        for n, values in enumerate(rows, start=2)
    ]  # fmt: skip


def _ingest(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    root: Path,
    upload_id: str,
    visible: list[dict[str, Any]],
    *,
    run: str,
    token: int,
    attempt: int = 1,
) -> tuple[int, dict[str, Any]]:
    def fetch(_target: object, _sql: str, params: tuple[str, ...]) -> list[dict[str, Any]]:
        return [r for r in visible if r["upload_id"] == params[0]]  # the view shows an upload's rows while it ingests

    monkeypatch.setattr(upload_reference, "fetch", fetch)
    code = upload_reference.main(
        [
            "--run-id", run, "--attempt", str(attempt), "--lease-resource", f"upload:{UPLOAD.source_id}.{ENTITY}",
            "--fencing-token", str(token), "--requested-at", AT.isoformat(), "--root-uri", root.as_uri(),
            "--upload-id", upload_id,
        ]
    )  # fmt: skip
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(RESULT_PREFIX)]
    assert len(lines) == 1
    result: dict[str, Any] = json.loads(lines[0][len(RESULT_PREFIX) :])
    return code, result


U1, U2, U3 = (f"00000000-0000-4000-8000-00000000000{n}" for n in (1, 2, 3))


def test_the_upload_stand_in_writes_an_uploads_rows_once_and_refuses_or_is_fenced_writing_none(
    spark: SparkSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _lake(tmp_path)
    at = datetime(2026, 10, 2, 8, tzinfo=UTC)
    rows = [
        {"payout": "po_1", "credited_on": "2026-10-01", "amount": "1250.00", "currency": "USD"},
        {"currency": "USD", "amount": "-7.5", "credited_on": "2026-10-02", "payout": "po_2"},
    ]
    visible = _view_rows(U1, at, rows)
    code, first = _ingest(monkeypatch, capsys, root, U1, visible, run="1" * 32, token=1)
    assert (code, first["rows"], first["source_id"], first["entity_id"], first["fenced"]) == (
        0, 2, UPLOAD.source_id, ENTITY, False
    )  # fmt: skip
    written = _uploaded(spark, root)
    assert [(r["upload_id"], r["row_number"], r["entity_id"], r["uploaded_at"]) for r in written] == [
        (U1, 2, ENTITY, at.replace(tzinfo=None)), (U1, 3, ENTITY, at.replace(tzinfo=None))
    ]  # fmt: skip
    assert written[1]["row_values"] == '{"amount":"-7.5","credited_on":"2026-10-02","currency":"USD","payout":"po_2"}'
    version = current_version(spark, _resolver(root), UPLOADS)

    code, again = _ingest(monkeypatch, capsys, root, U1, visible, run="1" * 32, token=2, attempt=2)
    assert (code, again["rows"]) == (0, 2)  # a retry reports the upload's rows, and writes none of them again
    assert current_version(spark, _resolver(root), UPLOADS) == version

    _, refused = _ingest(monkeypatch, capsys, root, U2, visible, run="2" * 32, token=3)
    assert "shows no rows" in refused["refused"]

    newer = RunContext(
        run_id="4" * 32, attempt=2, lease_resource=f"upload:{UPLOAD.source_id}.{ENTITY}", fencing_token=9,
        requested_at=AT, root_uri=root.as_uri(), request_id=None,
    )  # fmt: skip

    def a_retry_claims_before_the_rows(name: str, *_: Any, **__: Any) -> bool:
        if name == "after_claim":
            Fence(spark, _resolver(root), newer, job=upload_reference.JOB).claim()
        return False

    monkeypatch.setattr(upload_reference, "pause_point", a_retry_claims_before_the_rows)
    code, fenced = _ingest(monkeypatch, capsys, root, U3, _view_rows(U3, at, rows[:1]), run="3" * 32, token=4)
    assert (code, fenced["fenced"], fenced["fenced_stage"], fenced["highest_token"]) == (
        upload_reference.EXIT_FENCED, True, "before_rows", 9
    )  # fmt: skip
    assert current_version(spark, _resolver(root), UPLOADS) == version  # neither wrote a row


def _snapshot(match_set: MatchSet) -> dict[str, Any]:
    specs = {"stripe_payouts": SOURCES["stripe_payouts"].model_dump(mode="json"),
             UPLOAD.source_id: UPLOAD.model_dump(mode="json")}  # fmt: skip
    return {
        "match_set": {"config_id": match_set.match_set_id, "version": 1, "spec": match_set.model_dump(mode="json")},
        "data_sources": [{"config_id": s, "version": 1, "spec": specs[s]} for s in sorted(specs)],
        "entity_id": ENTITY,
    }


def _match(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], root: Path, *, run: str, token: int
) -> dict[str, Any]:
    content = _snapshot(MATCH_SET)
    monkeypatch.setattr(match_reference, "read_snapshot", lambda _h, _lakebase=None: content)
    code = match_reference.main(
        [
            "--run-id", run, "--attempt", "1", "--lease-resource", f"match:{MATCH_SET.match_set_id}.{ENTITY}",
            "--fencing-token", str(token), "--requested-at", AT.isoformat(), "--root-uri", root.as_uri(),
            "--match-set-id", MATCH_SET.match_set_id, "--entity-id", ENTITY, "--snapshot-hash", content_sha256(content),
        ]
    )  # fmt: skip
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith(RESULT_PREFIX)]
    result: dict[str, Any] = json.loads(lines[-1][len(RESULT_PREFIX) :])
    assert code == 0, result
    assert "refused" not in result, result
    return result


def _of(spark: SparkSession, root: Path, table: LogicalTable, **where: str) -> list[dict[str, Any]]:
    df = read_table(spark, _resolver(root), table)
    for column, value in where.items():
        df = df.where(F.col(column) == value)
    return df.toArrow().to_pylist()  # type: ignore[no-any-return]


def test_a_run_matches_an_uploaded_row_and_a_row_uploaded_again_is_its_items_next_version(
    spark: SparkSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _lake(tmp_path)
    _match(monkeypatch, capsys, root, run="1" * 32, token=1)  # the payouts alone: nothing uploaded yet
    payouts = _of(spark, root, Tables.MATCH_ITEMS, match_set_id=MATCH_SET.match_set_id, data_source_id="stripe_payouts")
    payout = next(p for p in sorted(payouts, key=lambda p: p["item_id"]) if p["reference_2"] and p["currency"] == "USD")
    credit = {
        "payout": payout["reference_2"],
        "credited_on": payout["value_date"].isoformat(),
        "amount": str(Decimal(payout["amount_minor"]).scaleb(-2)),
        "currency": "USD",
    }
    at = datetime(2026, 10, 2, 8, tzinfo=UTC)
    assert _ingest(monkeypatch, capsys, root, U1, _view_rows(U1, at, [credit]), run="2" * 32, token=1)[1]["rows"] == 1
    _match(monkeypatch, capsys, root, run="3" * 32, token=2)
    [item] = _of(spark, root, Tables.MATCH_ITEMS, match_set_id=MATCH_SET.match_set_id, data_source_id=UPLOAD.source_id)
    assert (item["entity_id"], item["role"], item["status"], item["item_version"]) == (ENTITY, "b", "matched", 1)
    assert (item["amount_minor"], item["reference"]) == (payout["amount_minor"], payout["reference_2"])
    [group] = _of(spark, root, Tables.MATCH_GROUPS, match_set_id=MATCH_SET.match_set_id, group_id=item["group_id"])
    assert (group["rule_id"], group["status"], group["item_count"]) == ("on_time", "active", 2)

    later = at + timedelta(days=1)  # the same payout uploaded again, its amount corrected: the item's next version
    corrected = credit | {"amount": str(Decimal(credit["amount"]) + 1)}
    assert _ingest(monkeypatch, capsys, root, U2, _view_rows(U2, later, [corrected]), run="4" * 32, token=2)[1]["rows"]
    _match(monkeypatch, capsys, root, run="5" * 32, token=3)
    [again] = _of(spark, root, Tables.MATCH_ITEMS, match_set_id=MATCH_SET.match_set_id, data_source_id=UPLOAD.source_id)
    assert (again["item_id"], again["item_version"], again["amount_minor"]) == (
        item["item_id"], 2, payout["amount_minor"] + 100
    )  # fmt: skip
    assert again["status"] == "open"  # no longer the payout's amount: its match is broken
    [broken] = _of(spark, root, Tables.MATCH_GROUPS, match_set_id=MATCH_SET.match_set_id, group_id=item["group_id"])
    assert broken["status"] != "active"
    versions = _of(spark, root, Tables.MATCH_ITEM_VERSIONS, data_source_id=UPLOAD.source_id)
    assert sorted(v["item_version"] for v in versions) == [1, 2]
