"""Every hot query has an index it can use (Stage 12a, migration 0015).

The planner is asked for each query's plan with sequential scans priced out of reach (``enable_seqscan = off``), on
the test database. If an index can serve the query, the plan uses it; a query no index serves still scans, and the
test names it. This holds the indexes to the queries as both change, whatever the tables' sizes in a test.
"""

from __future__ import annotations

import json
import uuid
from datetime import date
from typing import Any

import pytest
from sqlalchemy import Engine, TextClause, text

from close_app import paging, pii
from close_app.close import checklists, supporting
from close_app.journals import posting, rules, tasks
from close_app.journals.delegations import _MINE
from close_app.journals.workflow import _DELEGATORS

pytestmark = pytest.mark.pg

U, E, B = "1001", "US01", str(uuid.uuid4())

_NEWEST = " ORDER BY requested_at DESC, run_id LIMIT :n"
QUERIES: list[tuple[str, TextClause | str, dict[str, Any]]] = [
    (
        "journals_by_entity_number",
        "SELECT journal_id FROM journals j WHERE j.entity_id = ANY (CAST(:e AS text[])) "
        "AND j.entity_id >= :ce AND (j.entity_id > :ce OR j.number < :cn) ORDER BY j.entity_id, j.number DESC LIMIT 50",
        {"e": [E, "EU01"], "ce": E, "cn": 100},
    ),
    ("journals_waiting", tasks._WAITING_JOURNALS, {"since": "2026-12-08"}),
    ("journal_batches_waiting", tasks._WAITING_BATCHES, {"since": "2026-12-08"}),
    (
        "journal_batches_by_entity",
        "SELECT batch_id FROM journal_batches b WHERE b.entity_id = :e ORDER BY b.created_at DESC, b.batch_id DESC "
        "LIMIT 50",
        {"e": E},
    ),
    ("journal_approvals_by_batch", tasks._BATCH_APPROVED_BY, {"b": [B]}),
    ("journals_by_batch", tasks._BATCH_PREPARERS, {"b": [B]}),
    ("journal_approvals_pkey", tasks._APPROVED_BY, {"ids": [B], "subs": [1]}),
    ("journals_once_per_recurring_period", tasks._MISSING, {"ids": ["r1"], "periods": ["2026-09"], "entities": [E]}),
    ("attachments_by_journal", "SELECT attachment_id FROM attachments WHERE journal_id = :j", {"j": B}),
    ("delegations_by_delegator", _MINE, {"u": U, "ct": None, "ci": None, "n": 51}),
    ("delegations_by_delegate", _DELEGATORS, {"u": U, "e": E, "d": date(2026, 12, 9)}),
    (
        "notifications_inbox",
        "SELECT * FROM notifications WHERE user_id = :u "
        "ORDER BY read_at IS NOT NULL, created_at DESC, notification_id LIMIT 200",
        {"u": U},
    ),
    ("audit_events_by_actor", "SELECT seq FROM audit_events WHERE actor = :a ORDER BY seq LIMIT 100", {"a": U}),
    ("audit_events_by_action", "SELECT seq FROM audit_events WHERE action = :a ORDER BY seq LIMIT 100", {"a": "x"}),
    ("close_tasks_due", checklists._DUE, {"today": date(2026, 12, 9)}),
    ("posting_runs_posting", posting._FINISHED, {}),
    ("supporting_runs_running", supporting._FINISHED, {}),
    ("pii_erasures_running", pii._FINISHED, {}),
    (
        "run_attempts_to_observe",
        "SELECT run_id FROM run_attempts WHERE state IN ('submitted', 'running') AND external_run_id IS NOT NULL "
        "ORDER BY first_submitted_at, run_id, attempt LIMIT 100",
        {},
    ),
    (
        "run_attempts_quarantined",
        "SELECT run_id FROM run_attempts a WHERE a.state = 'terminated' AND a.quarantine_until IS NOT NULL "
        "AND a.quarantine_until <= now()",
        {},
    ),
    (
        "outbox_undelivered",
        "SELECT 1 FROM outbox e WHERE e.aggregate_id = :a AND e.id < :i AND e.delivered_at IS NULL",
        {"a": "run:x", "i": 10},
    ),
    ("idempotency_keys_expiry", "SELECT key FROM idempotency_keys WHERE expires_at < now() LIMIT 10000", {}),
    # Stage 12a's pages (migrations 0016 and 0018)
    ("posting_runs_by_entity", paging._RECENT["posting_runs"] + _NEWEST, {"e": [E], "n": 51}),
    ("journaling_runs_by_entity", paging._RECENT["journaling_runs"] + _NEWEST, {"e": [E], "n": 51}),
    ("supporting_runs_by_entity", paging._RECENT["supporting_runs"] + _NEWEST, {"e": [E], "n": 51}),
    ("pii_erasures_by_time", paging._RECENT["pii_erasures"] + _NEWEST, {"n": 51}),
    # Stage 16b-2: a rule's runs, the queued ones the scheduler claims, the stale ones it fails, the groups booked
    ("journal_rule_runs_by_rule", paging._RECENT["journal_rule_runs"] + _NEWEST, {"e": [E], "r": "r1", "n": 51}),
    ("journal_rule_runs_waiting", rules._CLAIM, {}),
    ("journal_rule_runs_waiting", rules._STALE, {}),
    ("journal_match_groups_by_group", rules._GROUPS_BOOKED, {"ms": "t1_orders_stripe", "ids": ["g1"]}),
    (
        "access_review_items_in_order",
        "SELECT * FROM access_review_items WHERE review_id = :id AND scope = ANY (:s) "
        "AND (scope, user_id, role) > (:cs, :cu, :cr) ORDER BY scope, user_id, role LIMIT 101",
        {"id": B, "s": [E], "cs": E, "cu": U, "cr": "auditor"},
    ),
    (
        "role_assignments_active",
        "SELECT a.user_id FROM role_assignments a WHERE a.revoked_at IS NULL "
        "AND (a.user_id, a.role, a.scope) > (:cu, :cr, :cs) ORDER BY a.user_id, a.role, a.scope LIMIT 101",
        {"cu": U, "cr": "auditor", "cs": E},
    ),
    ("outbox_delivered", "SELECT id FROM outbox WHERE delivered_at < now() - interval '7 days' LIMIT 5000", {}),
    (
        "outbox_receipts_by_time",
        "SELECT ctid FROM outbox_receipts WHERE applied_at < now() - interval '7 days' LIMIT 5000",
        {},
    ),
    (
        "notifications_purgeable",
        "SELECT notification_id FROM notifications WHERE kind IN ('reminder', 'escalation', 'task_due', "
        "'task_escalation') AND created_at < clock_timestamp() - interval '90 days' LIMIT 5000",
        {},
    ),
]


def _indexes_used(plan: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(plan, dict):
        if "Index Name" in plan:
            found.add(str(plan["Index Name"]))
        for value in plan.values():
            found |= _indexes_used(value)
    elif isinstance(plan, list):
        for value in plan:
            found |= _indexes_used(value)
    return found


# Where the planner may rightly prefer another index: the close reminders start from the open periods, whose tasks
# the unique (entity, period, position) index finds, so closed periods' tasks are never read either way.
ALSO: dict[str, set[str]] = {
    "close_tasks_due": {"close_tasks_entity_id_period_position_key"},
    "journal_approvals_pkey": {"journal_approvals_journal_id_submission_approver_key"},  # both lead with the pair
    "journal_rule_runs_waiting": {"journal_rule_runs_one_queued"},  # the queued runs either way, never the finished
}


def _seq_scans(plan: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(plan, dict):
        if plan.get("Node Type") == "Seq Scan":
            found.add(str(plan.get("Relation Name")))
        for value in plan.values():
            found |= _seq_scans(value)
    elif isinstance(plan, list):
        for value in plan:
            found |= _seq_scans(value)
    return found


@pytest.mark.parametrize(("index", "query", "params"), QUERIES, ids=[q[0] for q in QUERIES])
def test_the_planner_can_serve_each_hot_query_from_an_index(
    engine: Engine, index: str, query: TextClause | str, params: dict[str, Any]
) -> None:
    sql = query.text if isinstance(query, TextClause) else query
    with engine.begin() as tx:
        tx.execute(text("SET LOCAL enable_seqscan = off"))
        (plan,) = tx.execute(text(f"EXPLAIN (FORMAT JSON) {sql}"), params).scalar_one()
    assert not _seq_scans(plan), json.dumps(plan)[:1500]  # no table is read whole
    assert ({index} | ALSO.get(index, set())) & _indexes_used(plan), json.dumps(plan)[:1500]


_AUDIT_BY_ENTITY = (
    "SELECT seq FROM audit_events WHERE entity_ids @> ARRAY[CAST(:e AS text)] AND recorded_at >= :since "
    "AND recorded_at <= :until ORDER BY seq"
)


def test_an_entitys_audit_events_in_a_window_read_the_entity_index(admin_engine: Engine) -> None:
    """Judged at volume, as the role holders are: on a small table the planner reads the primary key in ``seq`` order
    and filters, and which it picks then depends on what the suite's earlier tests left. 20,000 events in 100
    entities over a year, analysed in a transaction that is rolled back."""
    seed = text(
        "INSERT INTO audit_events (seq, recorded_at, actor, action, outcome, entity_ids, payload, prev_hash, hash) "
        "SELECT 1000000000 + n, TIMESTAMPTZ '2026-01-01' + n * INTERVAL '26 minutes', 'load', 'load.test', 'ok', "
        "ARRAY['E' || lpad((n % 100)::text, 3, '0')], '{}', decode(md5(n::text) || md5(n::text), 'hex'), "
        "decode(md5('h' || n) || md5('i' || n), 'hex') FROM generate_series(1, 20000) AS n"
    )
    with admin_engine.connect() as conn, conn.begin() as tx:
        conn.execute(seed)
        conn.execute(text("ANALYZE audit_events"))
        conn.execute(text("SET LOCAL enable_seqscan = off"))
        (plan,) = conn.execute(
            text(f"EXPLAIN (FORMAT JSON) {_AUDIT_BY_ENTITY}"),
            {"e": "E007", "since": "2026-09-01", "until": "2026-10-01"},
        ).scalar_one()
        tx.rollback()
    assert not _seq_scans(plan), json.dumps(plan)[:1500]
    assert "audit_events_entities" in _indexes_used(plan), json.dumps(plan)[:1500]


def test_who_holds_a_role_in_an_entity_reads_that_entitys_assignments_only(admin_engine: Engine) -> None:
    """On an empty table any index looks free, so this one is judged at volume: 20,000 assignments in 100 entities,
    analysed in a transaction that is rolled back."""
    seed = text(
        "INSERT INTO role_assignments (assignment_id, user_id, role, scope, granted_by) "
        "SELECT gen_random_uuid(), 'load-' || n, "
        "(ARRAY['journal_preparer', 'journal_approver_l1', 'controller', 'auditor'])[1 + n % 4], "
        "'E' || lpad((n % 100)::text, 3, '0'), 'seed' FROM generate_series(1, 20000) AS n"
    )
    with admin_engine.connect() as conn, conn.begin() as tx:
        conn.execute(seed)
        conn.execute(text("ANALYZE role_assignments"))
        conn.execute(text("SET LOCAL enable_seqscan = off"))
        (plan,) = conn.execute(
            text(f"EXPLAIN (FORMAT JSON) {tasks._HOLDERS.text}"), {"roles": ["journal_approver_l1"], "e": "E007"}
        ).scalar_one()
        tx.rollback()
    assert not _seq_scans(plan), json.dumps(plan)[:1500]
    assert "role_assignments_holders" in _indexes_used(plan), json.dumps(plan)[:1500]
