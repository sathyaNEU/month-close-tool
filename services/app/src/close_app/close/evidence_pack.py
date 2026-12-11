"""The period's evidence pack (Stage 11a, ADR-0024): one ZIP an auditor can take away for an entity and period.

- **The system of record, as it is.** Every file is rows of the app's own tables for the entity and period, read in
  one ``REPEATABLE READ`` transaction, so the files agree with each other. Nothing in a pack is computed anew.
- **CSV, readable anywhere.** One file per table, its columns as stored; JSON values as canonical JSON, timestamps in
  ISO 8601, amounts in minor units as integers. Text that starts like a spreadsheet formula (``=``, ``+``, ``-``,
  ``@``, a tab or a carriage return) is written with a leading apostrophe, as the journal population export does, so
  opening a file never runs what someone typed (CWE-1236); the manifest says so.
- **A manifest** (``manifest.json``, canonical JSON): the entity and period, who generated the pack and when, every
  file's row count and SHA-256, and the audit chain's head at the moment of reading, so a later reader can check the
  pack against the chain.
- **Who held access.** Every role assignment in the entity, or global, active at any time from the period's first
  day to the pack's generation, with its grant and revoke times, a person's and (Stage 13a) a group's.
- **The audit events** naming the entity, from the period's first day to the pack's generation (the close of a
  period happens after it ends), with their sequence numbers and hashes; and the access events of no one entity in
  that window (global grants and their reviews, people found gone), which reach every entity.
- **The change log:** every configuration version activated or retired in that window, global or the entity's, with
  its author, submitter, approver and activator (the specifications themselves by their SHA-256).
- **Access reviews** that covered the entity or global roles in that window, with every decision on their items,
  a person's and a group's.
- **Matching runs** (Stage 15a) of the entity asked for in that window: which match set's version ran, its outcome,
  and its totals.
- **The ERP's answers** (Stage 16c-1) for the period's journals: each check, post and reversal, with the ERP's code,
  message and document. And the period's file extracts (Stage 16c-2): who made each and when, its manifest, and the
  journals it holds at the revision and content hash it holds them at.
- **Comments and links** (Stage 16d-1) on the period's journals: who wrote or added each and when, removed links too.
- **Reconciliations' schedules** (Stage 17b): every prepaid and accrual line of the period's reconciliations, with who
  added, settled or removed it and when.
- **Action plans** (Stage 17c-1) on the period's required adjustments: who owns each, when it is due, what it said,
  and who closed it, when and why.
- **Reconciliation days** (Stage 17d-3): each business day of the period's daily reconciliations, with its balances,
  and whether the matched rule certified it (with its evidence) or its preparer explained it (who, when and why).
- **Journal rules' runs** (Stage 16b-2) for the entity and period: who or what asked, the rule's version, what each
  read, made and skipped, and why. The journals themselves carry the rule, its version and, for a prior-period
  adjustment, the period it belongs to; the matched groups whose difference a journal books are linked to it.
- **The writer check** (``ledger_writers.csv``): every commit to the engine's match and ledger tables from a day before
  the period's first day to the pack's generation, who made it and whether it was the engine's jobs, read from the
  tables' Delta history after the snapshot (``close.ledger_writers``); its summary is in the manifest.

Generating a pack is itself audited (``evidence.pack``), with the ZIP's SHA-256, in a transaction of its own after
the read: the pack's manifest shows the chain's head as it read it, before its own event.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import Connection, Engine, text

from close_app import audit
from close_app.close.ledger_writers import window_start
from close_app.journals.evidence import FORMULA_START, spreadsheet_safe
from close_contracts.canonical_json import canonical_json
from close_platform.query.writers import ROW_COLUMNS, WriterCheck

PACK_VERSION: Final = 1
# (file, query): each query reads one table for the entity and period, in a stable order.
TABLES: Final[tuple[tuple[str, str], ...]] = (
    ("period.csv", "SELECT * FROM accounting_periods WHERE entity_id = :e AND period = :p"),
    ("journals.csv", "SELECT * FROM journals WHERE entity_id = :e AND period = :p ORDER BY number"),
    (
        "journal_lines.csv",
        "SELECT * FROM journal_lines WHERE journal_id IN "
        "(SELECT journal_id FROM journals WHERE entity_id = :e AND period = :p) ORDER BY journal_id, revision, line_no",
    ),
    (
        "journal_approvals.csv",
        "SELECT * FROM journal_approvals WHERE journal_id IN "
        "(SELECT journal_id FROM journals WHERE entity_id = :e AND period = :p) ORDER BY journal_id, submission, level",
    ),
    (
        "journal_history.csv",
        "SELECT * FROM journal_history WHERE journal_id IN "
        "(SELECT journal_id FROM journals WHERE entity_id = :e AND period = :p) ORDER BY at, history_id",
    ),
    (  # Stage 15e-3: the matching items each of the period's journals was drafted from
        "journal_match_items.csv",
        "SELECT * FROM journal_match_items WHERE journal_id IN "
        "(SELECT journal_id FROM journals WHERE entity_id = :e AND period = :p) "
        "ORDER BY journal_id, match_set_id, match_item_id",
    ),
    (  # Stage 16b-2: the matched groups whose difference each of the period's journals books
        "journal_match_groups.csv",
        "SELECT * FROM journal_match_groups WHERE journal_id IN "
        "(SELECT journal_id FROM journals WHERE entity_id = :e AND period = :p) "
        "ORDER BY journal_id, match_set_id, group_id",
    ),
    (  # Stage 16c-1: the ERP's answers for the period's journals: checks, posts and reversals
        "erp_postings.csv",
        "SELECT * FROM erp_postings WHERE journal_id IN "
        "(SELECT journal_id FROM journals WHERE entity_id = :e AND period = :p) ORDER BY at, posting_id",
    ),
    (  # Stage 16d-1: the comments on the period's journals, and their links (removed ones too)
        "journal_comments.csv",
        "SELECT * FROM journal_comments WHERE journal_id IN "
        "(SELECT journal_id FROM journals WHERE entity_id = :e AND period = :p) ORDER BY created_at, comment_id",
    ),
    (
        "journal_links.csv",
        "SELECT * FROM journal_links WHERE journal_id IN "
        "(SELECT journal_id FROM journals WHERE entity_id = :e AND period = :p) ORDER BY added_at, link_id",
    ),
    (  # Stage 16c-2: the period's file extracts for an ERP without a connector, and the journals each holds
        "journal_extracts.csv",
        "SELECT * FROM journal_extracts WHERE entity_id = :e AND period = :p ORDER BY created_at, extract_id",
    ),
    (
        "journal_extract_journals.csv",
        "SELECT x.* FROM journal_extract_journals x JOIN journal_extracts e USING (extract_id) "
        "WHERE e.entity_id = :e AND e.period = :p ORDER BY e.created_at, x.extract_id, x.journal_id",
    ),
    (  # and the journal rules' runs for the period
        "journal_rule_runs.csv",
        "SELECT * FROM journal_rule_runs WHERE entity_id = :e AND period = :p ORDER BY requested_at, run_id",
    ),
    ("reconciliations.csv", "SELECT * FROM reconciliations WHERE entity_id = :e AND period = :p ORDER BY profile_id"),
    (
        "reconciliation_items.csv",
        "SELECT * FROM reconciliation_items WHERE entity_id = :e AND period = :p ORDER BY profile_id, item_id",
    ),
    (
        "reconciliation_events.csv",
        "SELECT * FROM reconciliation_events WHERE entity_id = :e AND period = :p ORDER BY at, event_id",
    ),
    (  # Stage 17c-1: the required adjustments' action plans, closed ones too
        "reconciliation_action_plans.csv",
        "SELECT * FROM reconciliation_action_plans WHERE entity_id = :e AND period = :p "
        "ORDER BY profile_id, created_at, plan_id",
    ),
    (  # Stage 17d-3: daily reconciliations' days
        "reconciliation_days.csv",
        "SELECT * FROM reconciliation_days WHERE entity_id = :e AND period = :p ORDER BY profile_id, day",
    ),
    (  # Stage 17b: prepaid and accrual reconciliations' schedules, removed lines too
        "reconciliation_schedule_lines.csv",
        "SELECT * FROM reconciliation_schedule_lines WHERE entity_id = :e AND period = :p "
        "ORDER BY profile_id, starts, created_at, line_id",
    ),
    (  # Stage 15e-3: the matching items each of the period's reconciling items was made of
        "reconciliation_item_matches.csv",
        "SELECT m.* FROM reconciliation_item_matches m JOIN reconciliation_items i ON i.item_id = m.recon_item_id "
        "WHERE i.entity_id = :e AND i.period = :p ORDER BY m.recon_item_id, m.match_set_id, m.match_item_id",
    ),
    ("close_checklist.csv", "SELECT * FROM close_checklists WHERE entity_id = :e AND period = :p"),
    ("close_tasks.csv", "SELECT * FROM close_tasks WHERE entity_id = :e AND period = :p ORDER BY position"),
    (
        "close_task_events.csv",
        "SELECT * FROM close_task_events WHERE entity_id = :e AND period = :p ORDER BY at, event_id",
    ),
    (
        "flux_explanations.csv",
        "SELECT * FROM flux_explanations WHERE entity_id = :e AND period = :p ORDER BY account, measure, explained_at",
    ),
    ("flux_reviews.csv", "SELECT * FROM flux_reviews WHERE entity_id = :e AND period = :p ORDER BY reviewed_at"),
    (
        "erp_trial_balances.csv",
        "SELECT * FROM erp_trial_balances WHERE entity_id = :e AND period = :p ORDER BY version",
    ),
    (  # Stage 15a: the entity's matching runs asked for in the window, with their outcomes and totals
        "matching_runs.csv",
        "SELECT * FROM matching_runs WHERE entity_id = :e AND requested_at >= :since AND requested_at <= :until "
        "ORDER BY requested_at, run_id",
    ),
    (  # Stage 15b-2: the people's commands on the entity's matching results made in the window, and their outcomes
        "matching_commands.csv",
        "SELECT * FROM matching_commands WHERE entity_id = :e AND requested_at >= :since AND requested_at <= :until "
        "ORDER BY requested_at, command_id",
    ),
    (  # Stage 15b-3: the comments written in the window, and the exceptions found, open or resolved in it
        "matching_comments.csv",
        "SELECT * FROM matching_comments WHERE entity_id = :e AND created_at >= :since AND created_at <= :until "
        "ORDER BY created_at, comment_id",
    ),
    (
        "matching_exceptions.csv",
        "SELECT * FROM matching_exceptions WHERE entity_id = :e AND found_at <= :until "
        "AND (resolved_at IS NULL OR resolved_at >= :since) ORDER BY transaction_date, exception_id",
    ),
    (
        "access.csv",
        "SELECT * FROM role_assignments WHERE scope IN (:e, 'GLOBAL') AND granted_at <= :until "
        "AND (revoked_at IS NULL OR revoked_at >= :since) ORDER BY scope, user_id, role, granted_at",
    ),
    (  # the change log: configuration versions activated or retired in the window, globally or for the entity
        "config_changes.csv",
        "SELECT kind, config_id, version, status, effective_from, effective_to, content_hash, entity_ids, authors, "
        "created_by, created_at, submitted_by, submitted_at, approved_by, approved_at, activated_by, activated_at, "
        "retired_by, retired_at FROM config_versions WHERE (cardinality(entity_ids) = 0 OR :e = ANY (entity_ids)) "
        "AND ((activated_at >= :since AND activated_at <= :until) OR (retired_at >= :since AND retired_at <= :until)) "
        "ORDER BY coalesce(activated_at, retired_at), kind, config_id, version",
    ),
    (  # the access reviews open at any time in the window that covered the entity or global roles
        "access_reviews.csv",
        "SELECT * FROM access_reviews WHERE (:e = ANY (scopes) OR 'GLOBAL' = ANY (scopes)) AND opened_at <= :until "
        "AND (closed_at IS NULL OR closed_at >= :since) ORDER BY opened_at",
    ),
    (
        "access_review_items.csv",
        "SELECT i.* FROM access_review_items i JOIN access_reviews r USING (review_id) "
        "WHERE i.scope IN (:e, 'GLOBAL') AND r.opened_at <= :until AND (r.closed_at IS NULL OR r.closed_at >= :since) "
        "ORDER BY r.opened_at, i.scope, i.user_id, i.role",
    ),
    (  # Stage 13a: the roles granted to groups in the entity or globally, held at any time in the window
        "access_groups.csv",
        "SELECT * FROM group_role_assignments WHERE scope IN (:e, 'GLOBAL') AND granted_at <= :until "
        "AND (revoked_at IS NULL OR revoked_at >= :since) ORDER BY scope, group_name, role, granted_at",
    ),
    (  # Stage 13a: the access reviews' group items, as the person items above
        "access_review_group_items.csv",
        "SELECT i.* FROM access_review_group_items i JOIN access_reviews r USING (review_id) "
        "WHERE i.scope IN (:e, 'GLOBAL') AND r.opened_at <= :until AND (r.closed_at IS NULL OR r.closed_at >= :since) "
        "ORDER BY r.opened_at, i.scope, i.group_name, i.role",
    ),
    (
        "audit_events.csv",
        "SELECT * FROM audit_events WHERE entity_ids @> ARRAY[CAST(:e AS text)] "  # the GIN index serves @>, not = ANY
        "AND recorded_at >= :since AND recorded_at <= :until ORDER BY seq",
    ),
    (  # Stage 13: access changes of no one entity (GLOBAL grants and their reviews, people found gone): they reach
        # every entity, so every entity's pack carries them
        "access_events_global.csv",
        "SELECT * FROM audit_events WHERE cardinality(entity_ids) = 0 "
        "AND split_part(action, '.', 1) IN ('access', 'access_review') "
        "AND recorded_at >= :since AND recorded_at <= :until ORDER BY seq",
    ),
)
_PERIOD: Final = text("SELECT starts_on FROM accounting_periods WHERE entity_id = :e AND period = :p")
_HEAD: Final = text("SELECT last_seq, last_hash FROM audit_chain_head WHERE id = 1")


class PeriodNotFoundError(LookupError):
    """The entity has no such accounting period."""


@dataclass(frozen=True)
class Pack:
    filename: str
    content: bytes
    sha256: str
    manifest: Mapping[str, Any]


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return spreadsheet_safe(value)  # only typed text: a number stays a number, a negative one too
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict | list):
        return canonical_json(value).decode("utf-8")
    if isinstance(value, bytes | memoryview):
        return bytes(value).hex()
    if isinstance(value, Decimal | uuid.UUID | int):
        return str(value)
    return str(value)


def _csv(columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> bytes:
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(v) for v in row])
    return out.getvalue().encode("utf-8")


def read_files(
    conn: Connection, entity_id: str, period: str, until: datetime
) -> tuple[dict[str, bytes], dict[str, int], date]:
    """Every file's bytes and row count, read on ``conn`` (one consistent snapshot), and the period's first day."""
    starts_on = conn.execute(_PERIOD, {"e": entity_id, "p": period}).scalar()
    if starts_on is None:
        raise PeriodNotFoundError(f"{entity_id} has no period {period}")
    since = datetime(starts_on.year, starts_on.month, starts_on.day, tzinfo=UTC)
    params = {"e": entity_id, "p": period, "since": since, "until": until}
    files: dict[str, bytes] = {}
    counts: dict[str, int] = {}
    for name, sql in TABLES:
        result = conn.execute(text(sql), params)
        rows = [tuple(r) for r in result]
        files[name] = _csv(list(result.keys()), rows)
        counts[name] = len(rows)
    return files, counts, starts_on


NOT_CHECKED: Final = {"checked": False, "reason": "no read path to the engine's tables is configured"}


def build(
    engine: Engine,
    entity_id: str,
    period: str,
    *,
    actor: str,
    request_id: str | None,
    ledger: Callable[[datetime], WriterCheck] | None = None,
) -> Pack:
    """Read the pack in one snapshot, then the writer check (``ledger``, from a window's start) outside it, then record
    the pack's generation with the ZIP's SHA-256."""
    generated_at = datetime.now(tz=UTC)
    with engine.connect() as conn:
        conn.execution_options(isolation_level="REPEATABLE READ")  # one snapshot for every file
        with conn.begin():
            files, counts, starts_on = read_files(conn, entity_id, period, generated_at)
            head = conn.execute(_HEAD).one()
    written = ledger(window_start(starts_on)) if ledger is not None else None  # never inside a transaction
    if written is not None:
        rows = written.rows()
        files["ledger_writers.csv"] = _csv(ROW_COLUMNS, rows)
        counts["ledger_writers.csv"] = len(rows)
    manifest: dict[str, Any] = {
        "pack_version": PACK_VERSION,
        "entity_id": entity_id,
        "period": period,
        "generated_by": actor,
        "generated_at": generated_at.isoformat(),
        "audit_head": {"seq": int(head.last_seq), "hash": str(head.last_hash)},
        "ledger_writers": written.summary() | {"checked": True} if written is not None else NOT_CHECKED,
        "csv": {"formula_guard": f"a text cell starting with one of {list(FORMULA_START)} has a leading apostrophe"},
        "files": {
            name: {"sha256": hashlib.sha256(body).hexdigest(), "rows": counts[name]}
            for name, body in sorted(files.items())
        },
    }
    content = zip_files({**files, "manifest.json": canonical_json(manifest)})
    digest = hashlib.sha256(content).hexdigest()
    with engine.begin() as tx:
        audit.append(
            tx,
            audit.Event(
                actor,
                "evidence.pack",
                entity_ids=(entity_id,),
                target=f"period:{entity_id}:{period}",
                payload={
                    "sha256": digest,
                    "files": len(files),
                    "audit_head_seq": manifest["audit_head"]["seq"],
                    "ledger_writers_passed": written.passed if written is not None else None,
                },
            ),
            request_id,
        )
    return Pack(f"evidence-{entity_id}-{period}.zip", content, digest, manifest)


def zip_files(files: Mapping[str, bytes]) -> bytes:
    """A ZIP whose bytes depend only on its files: fixed times, sorted names, no extra metadata."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, files[name])
    return out.getvalue()


def manifest_of(content: bytes) -> dict[str, Any]:
    """A pack's manifest, read back (for the checks, and for anyone verifying a pack)."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        parsed: dict[str, Any] = json.loads(archive.read("manifest.json"))
    return parsed
