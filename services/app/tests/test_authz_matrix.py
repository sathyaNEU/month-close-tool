"""The authorization matrix (Gate 4): every role x every operation x every scope, 0 unexpected allows and
0 unexpected denies.

The expectations below are written by hand from the Stage 4 plan, and deliberately do not import
``close_app.authz``, so a change to the enforced policy fails here until the expectations are reviewed too.

- **Allowed** means the request got past authorization: any status except 401, 403 and 404. A 409 or 412
  from the object's state counts as allowed.
- **Denied** means a 403, or a 404 for an object in none of the caller's entities.
- **Setup.** The objects exist before the matrix runs: the ``orders`` data source (version 1, a draft), a US01
  match set (version 1, a draft), and a smoke run. From Stage 7: the sample journal setup made active, an open
  September period, a draft journal with an attachment, a batch, a rejected import, a delegation and a
  notification, all in US01, and (7b) a posting run over a second, approved journal, so the ledger lease is held.
- **Ledger reads** (``/gl/...``) are called with ``entity_id=US01``, which they require.
- **Authorization comes first.** Every operation checks permission before an object's state or ETag, so these
  fixed objects give the same verdicts whatever state earlier calls leave them in.
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from apptestkit import assign, journal_samples
from fastapi.testclient import TestClient
from journalkit import APPROVER_1, CONTROLLER, PREPARER, activate, approved, create, open_period, set_up
from journalkit import body as journal_body
from journalkit import h as journal_headers
from sqlalchemy import Engine, text
from test_route_inventory import operations

from close_app.config_bundles import bundle_hash
from close_app.context import AppContext, build_context
from close_app.groups import Identity
from close_app.journals import extracts
from close_app.main import create_app
from close_app.settings import Settings
from close_contracts.canonical_json import content_sha256
from close_contracts.config.data_source import DataSource
from close_contracts.config.envelope import ConfigKind
from close_contracts.default_sources import BY_ID as SOURCES
from close_contracts.queryable import MATCH_GROUP_ITEMS, MATCH_GROUPS, MATCH_ITEM_STATE_LOG, MATCH_ITEMS
from close_contracts.samples.journal_rules import SAMPLE_RULES
from close_contracts.templates import BY_ID as TEMPLATES
from close_platform.query.reference import ReferenceBackend
from close_platform.query.tables import TableColumn

pytestmark = pytest.mark.pg

ROLES = (
    "platform_admin", "config_author", "config_approver", "match_preparer", "match_approver", "journal_preparer",
    "journal_approver_l1", "journal_approver_l2", "journal_approver_l3", "controller", "auditor", "integration_client",
    "pii_viewer", "privacy_officer",
)  # fmt: skip
SCOPES = ("US01", "EU01", "GLOBAL")
EVERYONE = frozenset(ROLES)
AUTHORS = frozenset({"config_author"})
APPROVERS = frozenset({"config_approver"})
OVERSEERS = frozenset({"platform_admin", "controller", "auditor"})  # audit.read and access.read
ADMINS = frozenset({"platform_admin"})
RUNNERS = frozenset({"match_preparer", "integration_client"})
READERS = frozenset(
    {"journal_preparer", "journal_approver_l1", "journal_approver_l2", "journal_approver_l3", "controller", "auditor"}
)
PREPARERS = frozenset({"journal_preparer"})
APPROVE_ANY = frozenset({"journal_approver_l1", "journal_approver_l2", "journal_approver_l3"})
CONTROLLERS = frozenset({"controller"})
EXPORTERS = frozenset({"controller", "auditor"})
INTEGRATIONS = frozenset({"integration_client"})  # the ERP feed and write-back
CLOSE_PREPARERS = frozenset({"journal_preparer", "controller"})  # Stage 8b: close.prepare
CLOSE_REVIEWERS = APPROVE_ANY | {"controller"}  # close.review
PII_READERS = frozenset({"pii_viewer", "privacy_officer"})  # Stage 11d: pii.read
PRIVACY = frozenset({"privacy_officer"})  # pii.erase
MATCH_RUNNERS = frozenset({"match_preparer", "controller"})  # Stage 15a: matching.run
MATCH_READERS = MATCH_RUNNERS | {"match_approver", "auditor"}  # matching.read
MATCH_COMMANDERS = frozenset({"match_preparer", "controller"})  # Stage 15b-2: matching.command
MATCH_APPROVERS = frozenset({"match_approver", "controller"})  # matching.approve
MATCH_UPLOADERS = MATCH_COMMANDERS | INTEGRATIONS  # Stage 15e-1: matching.upload, the ERP feed's client too

Rule = Callable[[str, str], bool]


def anywhere(group: frozenset[str]) -> Rule:
    return lambda role, _scope: role in group


def global_(group: frozenset[str]) -> Rule:
    return lambda role, scope: role in group and scope == "GLOBAL"


def in_us01(group: frozenset[str]) -> Rule:
    return lambda role, scope: role in group and scope == "US01"


def in_an_entity(group: frozenset[str]) -> Rule:
    """Exports cover the caller's own entities, so any entity scope may read its own."""
    return lambda role, scope: role in group and scope != "GLOBAL"


def nobody(_role: str, _scope: str) -> bool:
    return False


DS = "/api/v1/data-sources"
MS = "/api/v1/match-sets"
MS_ID = "t1_orders_stripe"
SETUP_AUTHOR = "setup-author"

# (method, OpenAPI path, rule, body)
# Global configurations: (resource, configuration kind, the configuration the matrix acts on).
GLOBAL_RESOURCES: dict[str, tuple[str, str]] = {
    "data-sources": ("data_source", "orders"),
    "accounts": ("chart_of_accounts", "sample_chart"),
    "dimensions": ("dimension_set", "sample_dimensions"),
    "account-mappings": ("account_mapping", "sample_psp_receivable_account"),
    "event-types": ("event_type", "sample_order_captured"),
    "auto-journal-definitions": ("auto_journal_definition", "sample_order_capture"),
    "programs": ("accounting_policy", "accounting_policy"),
    "entities": ("entity_set", "sample_entities"),
    "approval-matrices": ("approval_matrix", "sample_approval_matrix"),
    "journal-templates": ("journal_template", "sample_standard_journal"),
    "close-checklists": ("close_checklist", "sample_month_end_close"),  # Stage 8b
    "flux-rules": ("flux_rules", "sample_flux_rules"),
    "reconciliation-profiles": ("reconciliation_profiles", "sample_reconciliations"),  # Stage 8c
}
ENTITY_RESOURCES: dict[str, tuple[str, str]] = {
    "match-sets": ("match_set", "t1_orders_stripe"),
    "recurring-journals": ("recurring_journal", "sample_reserve_top_up"),
    "journal-rules": ("journal_rule", "sample_cash_adjustments"),  # Stage 16b
}


def _global_rows(resource: str) -> list[tuple[str, str, Rule, Any]]:
    """The same hand-written expectations for every global configuration."""
    base, body = f"/api/v1/{resource}", f"body:{resource}"
    version = base + "/{config_id}/versions/{version}"
    return [
        ("GET", base, anywhere(EVERYONE), None),
        ("POST", base, global_(AUTHORS), body),
        ("GET", base + "/{config_id}/versions", anywhere(EVERYONE), None),
        ("POST", base + "/{config_id}/versions", global_(AUTHORS), body),
        ("GET", version, anywhere(EVERYONE), None),
        ("PUT", version, global_(AUTHORS), body),
        ("POST", version + ":submit", global_(AUTHORS), None),
        ("POST", version + ":approve", global_(APPROVERS), None),
        ("POST", version + ":reject", global_(APPROVERS), {"reason": "matrix"}),
        ("POST", version + ":activate", global_(APPROVERS), None),
        ("POST", version + ":retire", global_(APPROVERS), {"effective_to": "2027-01-01"}),
    ]


def _entity_rows(resource: str, body: str) -> list[tuple[str, str, Rule, Any]]:
    """Configurations that belong to entities (US01 here): match sets, recurring journals and journal rules."""
    base = f"/api/v1/{resource}"
    version = base + "/{config_id}/versions/{version}"
    return [
        ("GET", base, in_us01(EVERYONE), None),
        ("POST", base, in_us01(AUTHORS), body),
        ("GET", base + "/{config_id}/versions", in_us01(EVERYONE), None),
        ("POST", base + "/{config_id}/versions", in_us01(AUTHORS), body),
        ("GET", version, in_us01(EVERYONE), None),
        ("PUT", version, in_us01(AUTHORS), body),
        ("POST", version + ":submit", in_us01(AUTHORS), None),
        ("POST", version + ":approve", in_us01(APPROVERS), None),
        ("POST", version + ":reject", in_us01(APPROVERS), {"reason": "matrix"}),
        ("POST", version + ":activate", in_us01(APPROVERS), None),
        ("POST", version + ":retire", in_us01(APPROVERS), {"effective_to": "2027-01-01"}),
    ]


J, B, P = "/api/v1/journals", "/api/v1/journal-batches", "/api/v1/periods"
JID, BID, PID = J + "/{journal_id}", B + "/{batch_id}", P + "/{entity_id}/{period}"
R = "/api/v1/posting/runs"
JR = "/api/v1/journaling/runs"  # Stage 8a
T = "/api/v1/close/tasks/{entity_id}/{period}/{task_id}"  # Stage 8b
RC = "/api/v1/reconciliations"  # Stage 8c
RCO = RC + "/{entity_id}/{period}/{profile_id}"
SR = "/api/v1/supporting/runs"  # Stage 8c-2
MR = "/api/v1/matching/runs"  # Stage 15a
MSR = "/api/v1/matching/sets/{match_set_id}"  # Stage 15b: a match set's results
MC = "/api/v1/matching/commands"  # Stage 15b-2: people's commands on them
MX = "/api/v1/matching/exceptions"  # Stage 15b-3: items left open too long
MV = "/api/v1/matching/views"  # Stage 15d: the workspace's saved views
MU = "/api/v1/matching/uploads"  # Stage 15e-1: files uploaded to data sources
MT = "/api/v1/matching/tables"  # Stage 15e-2: tables already in Databricks, registered as data sources' inputs
JRR = "/api/v1/journal-rules/{rule_id}/runs"  # Stage 16b-2: a journal rule's runs, queued and listed
JRN = "/api/v1/journal-rule-runs"  # and one of them
XT = "/api/v1/journal-extracts"  # Stage 16c-2: file extracts for an ERP without a connector
MATRIX_RULE = SAMPLE_RULES[1]  # active in US01 in the world, so a run of it can be queued
UPLOAD_SOURCE = DataSource.model_validate(
    {
        "source_id": "matrix_uploads",
        "kind": "upload",
        "landing_table": "landing.matching_uploads",
        "file_columns": [
            {"name": "reference", "header": "Reference", "type": "text", "required": True},
            {"name": "booked_on", "header": "Booked on", "type": "date", "required": True},
            {"name": "amount", "header": "Amount", "type": "amount", "required": True},
        ],
        "identity_key": ["reference"],
        "mapping": {
            "entity_id": {"col": "entity_id"},
            "currency": {"lit": "USD", "type": "string"},
            "amount_minor": {"fn": "to_minor_units", "args": [{"col": "amount"}, {"lit": "USD", "type": "string"}]},
            "transaction_date": {"col": "booked_on"},
        },
    }
)
LISTED = {
    J: "journal_id", B: "batch_id", P: "period", R: "run_id", JR: "run_id", MR: "run_id", MC: "command_id",
    MX: "exception_id", MU: "upload_id", XT: "extract_id",
}  # fmt: skip
QUERY = {  # the ledger reads, the ERP extract, the checklist and the flux need their entity and period
    "/api/v1/close/checklists": "entity_id=US01&period=2026-09",
    "/api/v1/flux": "entity_id=US01&period=2026-09",
    RC: "entity_id=US01&period=2026-09",
    "/api/v1/evidence-packs": "entity_id=US01&period=2026-09",  # Stage 11a
    RC + "/summary": "entity_id=US01&period=2026-09",
    RC + "/action-plans": "entity_id=US01",  # Stage 17c-1
    SR: "entity_id=US01",
    "/api/v1/gl/balances": "entity_id=US01&period=2026-09",
    "/api/v1/gl/roll-forward": "entity_id=US01&from=2026-08&to=2026-09",
    "/api/v1/gl/erp-tie-out": "entity_id=US01&period=2026-09",
    "/api/v1/erp/trial-balances": "entity_id=US01&period=2026-09",
    "/api/v1/journal-setup": "entity_id=US01",  # Stage 9a
    "/api/v1/recurring-schedule": "entity_id=US01",  # Stage 9b
    "/api/v1/people": "ids=1001",
    "/api/v1/journal-counts": "entity_id=US01",  # Stage 12a
    MU: "entity_id=US01",  # Stage 15e-1: the uploads in US01; and an upload's entity
    JRR: "entity_id=US01",  # Stage 16b-2: the rule's runs in US01
    "/api/v1/journal-rule-summary": "entity_id=US01",  # Stage 16b-3
    XT: "entity_id=US01",  # Stage 16c-2: US01's extracts, and what waits for the next one
    XT + "/waiting": "entity_id=US01&period=2026-09",
}
JOURNAL_ROWS: list[tuple[str, str, Rule, Any]] = [
    ("GET", J, in_us01(READERS), None),
    ("GET", "/api/v1/journal-counts", in_us01(READERS), None),  # Stage 12a: Home's tiles
    ("GET", "/api/v1/journal-setup", in_us01(READERS), None),  # Stage 9a: what an editor needs
    ("GET", "/api/v1/recurring-schedule", in_us01(READERS), None),  # Stage 9b: the recurring journals' schedule
    ("POST", JRR, in_us01(PREPARERS), {"entity_id": "US01", "period": "2026-09"}),  # Stage 16b-2
    ("GET", JRR, in_us01(READERS), None),
    ("GET", JRN + "/{run_id}", in_us01(READERS), None),
    ("GET", "/api/v1/journal-rule-summary", in_us01(READERS), None),  # Stage 16b-3: the active rules, for readers
    ("POST", J, in_us01(PREPARERS), "journal"),
    ("GET", JID, in_us01(READERS), None),
    ("PUT", JID, in_us01(PREPARERS), "journal"),
    ("POST", JID + ":submit", in_us01(PREPARERS), None),
    ("POST", JID + ":approve", in_us01(APPROVE_ANY), None),
    ("POST", JID + ":reject", in_us01(APPROVE_ANY), {"reason": "matrix"}),
    ("POST", JID + ":recall", in_us01(PREPARERS), None),
    ("POST", JID + ":cancel", in_us01(PREPARERS | CONTROLLERS), None),
    ("POST", JID + ":reverse", in_us01(PREPARERS), None),
    ("POST", JID + ":copy", in_us01(PREPARERS), None),  # Stage 16c: a new draft with its content
    ("GET", JID + "/erp-answers", in_us01(READERS), None),  # and the ERP's answers for it
    ("GET", JID + "/history", in_us01(READERS), None),
    ("GET", JID + "/attachments", in_us01(READERS), None),
    ("POST", JID + "/attachments", in_us01(PREPARERS), "attachment"),
    ("GET", JID + "/attachments/{attachment_id}", in_us01(READERS), None),
    ("POST", JID + "/attachments/{attachment_id}:remove", in_us01(PREPARERS), None),
    # Stage 16d-1: comments from anyone who may read it; links by its preparer (another preparer: 409, theirs only)
    ("GET", JID + "/comments", in_us01(READERS), None),
    ("POST", JID + "/comments", in_us01(READERS), {"body": "A question from the matrix"}),
    ("GET", JID + "/links", in_us01(READERS), None),
    ("POST", JID + "/links", in_us01(PREPARERS), {"url": "https://matrix.example/doc", "label": "Matrix"}),
    ("POST", JID + "/links/{link_id}:remove", in_us01(PREPARERS), None),
    ("POST", "/api/v1/journal-imports", in_us01(PREPARERS), "csv"),
    ("GET", "/api/v1/journal-imports/{import_id}", in_us01(READERS), None),
    ("GET", B, in_us01(READERS), None),
    ("POST", B, in_us01(PREPARERS), "batch"),
    ("GET", BID, in_us01(READERS), None),
    ("POST", BID + "/journals", in_us01(PREPARERS), "member"),
    ("POST", BID + "/journals/{journal_id}:remove", in_us01(PREPARERS), None),
    ("POST", BID + ":submit", in_us01(PREPARERS), None),
    ("POST", BID + ":approve", in_us01(APPROVE_ANY), None),
    ("POST", BID + ":reject", in_us01(APPROVE_ANY), {"reason": "matrix"}),
    ("POST", BID + ":recall", in_us01(PREPARERS), None),
    ("POST", BID + ":cancel", in_us01(PREPARERS), None),  # only its creator; the controller cancels journals
    ("GET", "/api/v1/journal-population", in_an_entity(EXPORTERS), None),
    ("GET", "/api/v1/journal-population/summary", in_an_entity(EXPORTERS), None),
    ("GET", "/api/v1/journal-exceptions", in_an_entity(EXPORTERS), None),
    ("GET", P, in_us01(READERS), None),
    ("POST", P, in_us01(CONTROLLERS), "period"),
    ("GET", PID, in_us01(READERS), None),
    ("POST", PID + ":soft-close", in_us01(CONTROLLERS), None),  # Stage 8b; the reopen below opens it again
    ("POST", PID + ":close", in_us01(CONTROLLERS), None),
    ("POST", PID + ":lock", in_us01(CONTROLLERS), None),
    ("POST", PID + ":reopen", in_us01(CONTROLLERS), {"reason": "matrix"}),
    ("GET", "/api/v1/delegations", anywhere(EVERYONE), None),
    ("GET", "/api/v1/people", anywhere(EVERYONE), None),  # Stage 9a: names, never entity data
    ("POST", "/api/v1/delegations", in_us01(APPROVE_ANY), "delegation"),
    ("POST", "/api/v1/delegations/{delegation_id}:revoke", global_(ADMINS), None),
    ("GET", "/api/v1/notifications", anywhere(EVERYONE), None),
    ("POST", "/api/v1/notifications/{notification_id}:read", nobody, None),  # only its owner, who isn't in the matrix
]
POSTING_ROWS: list[tuple[str, str, Rule, Any]] = [
    ("POST", R, in_us01(CONTROLLERS), {"entity_id": "US01"}),
    ("GET", R, in_us01(READERS), None),
    ("GET", R + "/{run_id}", in_us01(READERS), None),
    ("POST", "/api/v1/posting/status", in_us01(INTEGRATIONS), "write-back"),
    ("GET", "/api/v1/posting/tie-out", in_an_entity(EXPORTERS), None),
    ("GET", "/api/v1/gl/trial-balance", in_us01(READERS), None),
    ("GET", "/api/v1/gl/lines", in_us01(READERS), None),
    ("GET", "/api/v1/gl/postings", in_us01(INTEGRATIONS), None),
    # Stage 16c-2: made by those who may post (409 here: the world's extract holds its posted journal), read and
    # downloaded by those who may export journals
    ("POST", XT, in_us01(CONTROLLERS), {"entity_id": "US01", "period": "2026-09"}),
    ("GET", XT, in_us01(EXPORTERS), None),
    ("GET", XT + "/waiting", in_us01(EXPORTERS), None),
    ("GET", XT + "/{extract_id}", in_us01(EXPORTERS), None),
    ("GET", XT + "/{extract_id}/download", in_us01(EXPORTERS), None),
    # Stage 7c: any journal reader, in an entity of theirs; the world's pair and day have a seeded rate
    ("GET", "/api/v1/fx-rates/{from_currency}/{to_currency}/{on}", in_an_entity(READERS), None),
    # Stage 8a: the general ledger
    ("POST", JR, in_us01(CONTROLLERS), {"entity_id": "US01"}),
    ("GET", JR, in_us01(READERS), None),
    ("GET", JR + "/{run_id}", in_us01(READERS), None),
    # Stage 15a: matching runs; an allowed caller's start is a 202, or a 409 once a run is in progress
    ("POST", MR, in_us01(MATCH_RUNNERS), {"match_set_id": "t3_stripe_bank_bai2_us01", "entity_id": "US01"}),
    ("GET", MR, in_us01(MATCH_READERS), None),
    ("GET", MR + "/{run_id}", in_us01(MATCH_READERS), None),
    ("GET", "/api/v1/matching/catalog", anywhere(EVERYONE), None),  # Stage 15c: what the builders offer
    ("GET", "/api/v1/matching/sets", anywhere(EVERYONE), None),  # the library, filtered to what one may see
    ("GET", "/api/v1/journaling/catalog", anywhere(EVERYONE), None),  # Stage 16e: what the journaling builders offer
    ("GET", "/api/v1/journaling/setup", anywhere(EVERYONE), None),  # and the live definitions they pick from
    # Stage 15b: a match set's results, read in an entity of the reader's (the world puts one match in US01)
    ("GET", MSR + "/items", in_us01(MATCH_READERS), None),
    ("GET", MSR + "/groups", in_us01(MATCH_READERS), None),
    ("GET", MSR + "/groups/{group_id}", in_us01(MATCH_READERS), None),
    ("GET", MSR + "/items/{item_id}/history", in_us01(MATCH_READERS), None),
    # Stage 15e-3: handing items on needs the step's own action and matching.read; no one role holds journal.prepare
    # with matching.read, so drafting a journal from matching takes a person with both roles
    ("POST", MSR + "/to-reconciliation", in_us01(CLOSE_PREPARERS & MATCH_READERS), "to-reconciliation"),
    ("POST", MSR + "/to-journal", nobody, "to-journal"),
    ("GET", MSR + "/items/{item_id}/links", in_us01(MATCH_READERS), None),
    # Stage 16a: configuration moved between installs; importing the world's chart needs its author at GLOBAL
    ("GET", "/api/v1/configuration/export", anywhere(EVERYONE), None),
    ("POST", "/api/v1/configuration/import", global_(AUTHORS), "bundle"),
    # Stage 15b-2: commands on the results; the world's command waits for a second person (made by someone else)
    ("POST", MSR + "/commands", in_us01(MATCH_COMMANDERS), "command"),
    ("GET", MC, in_us01(MATCH_READERS), None),
    ("GET", MC + "/{command_id}", in_us01(MATCH_READERS), None),
    ("POST", MC + "/{command_id}:approve", in_us01(MATCH_APPROVERS), None),
    ("POST", MC + "/{command_id}:decline", in_us01(MATCH_APPROVERS), None),
    ("POST", MC + "/{command_id}:cancel", in_us01(MATCH_COMMANDERS), None),  # past authorization, only its maker's
    # Stage 15b-3: comments by those who command or approve matching; exceptions worked on by those who command it
    ("GET", MSR + "/comments", in_us01(MATCH_READERS), None),
    ("POST", MSR + "/comments", in_us01(MATCH_COMMANDERS | MATCH_APPROVERS), "comment"),
    ("GET", MX, in_us01(MATCH_READERS), None),
    ("GET", MX + "/{exception_id}", in_us01(MATCH_READERS), None),
    ("POST", MX + "/{exception_id}:assign", in_us01(MATCH_COMMANDERS), {"owner": "me"}),
    ("POST", MX + "/{exception_id}:investigate", in_us01(MATCH_COMMANDERS), None),
    ("POST", MX + "/{exception_id}:resolve", in_us01(MATCH_COMMANDERS), {"resolution": "matrix"}),
    ("POST", MX + "/{exception_id}:reopen", in_us01(MATCH_COMMANDERS), None),
    # Stage 15d: batches of commands; the workspace's views, each its owner's (a fresh one of the caller's in US01)
    ("POST", MSR + "/commands:batch", in_us01(MATCH_COMMANDERS), "command-batch"),
    ("GET", MSR + "/views", in_us01(MATCH_READERS), None),
    ("GET", MSR + "/members", in_us01(MATCH_READERS), None),
    ("POST", MSR + "/views", in_us01(MATCH_READERS), "view"),
    ("PUT", MV + "/{view_id}", in_us01(MATCH_READERS), "view-change"),
    ("POST", MV + "/{view_id}:remove", in_us01(MATCH_READERS), None),
    # Stage 15e-1: a file for the world's upload source in US01 (a 201 for an allowed caller); the world's upload
    ("POST", MU, in_us01(MATCH_UPLOADERS), "upload"),
    ("GET", MU, in_us01(MATCH_READERS), None),
    ("GET", MU + "/{upload_id}", in_us01(MATCH_READERS), None),
    ("GET", MU + "/{upload_id}/rejects.csv", in_us01(MATCH_READERS), None),
    # Stage 15e-2: registered tables, listed by any reader of configuration; an administrator registers one the world's
    # workspace has (a 409 once registered), and refreshes or removes the world's (a 428 without the ETag)
    ("GET", MT, anywhere(EVERYONE), None),
    ("GET", MT + "/{table_name}", anywhere(EVERYONE), None),
    ("POST", MT, global_(ADMINS), "table"),
    ("POST", MT + "/{table_name}:refresh", global_(ADMINS), None),
    ("POST", MT + "/{table_name}:remove", global_(ADMINS), None),
    ("GET", "/api/v1/gl/balances", in_us01(READERS), None),
    ("GET", "/api/v1/gl/roll-forward", in_us01(READERS), None),
    ("POST", "/api/v1/erp/trial-balances", in_us01(INTEGRATIONS), "erp-csv"),
    ("GET", "/api/v1/erp/trial-balances", in_us01(EXPORTERS), None),
    ("GET", "/api/v1/gl/erp-tie-out", in_us01(EXPORTERS), None),
]

FLUX_LINE = {"entity_id": "US01", "period": "2026-09", "account": "1110", "explanation": "matrix"}
RECONCILING_ITEM = {"kind": "list_component", "description": "matrix", "amount_minor": 1, "arose_on": "2026-09-01"}
SCHEDULE_LINE = {"description": "matrix", "amount_minor": 1, "starts": "2026-09", "expected_by": "2026-10"}
ACTION_PLAN = {"owner": "matrix-owner", "due_on": "2026-10-15", "action": "matrix"}
CLOSE_ROWS: list[tuple[str, str, Rule, Any]] = [  # Stage 8b: on an automatic task, so assignees never matter
    ("GET", "/api/v1/close/checklists", in_us01(READERS), None),
    ("POST", "/api/v1/close/checklists", in_us01(CONTROLLERS), {"entity_id": "US01", "period": "2026-09"}),
    ("GET", T, in_us01(READERS), None),
    ("POST", T + ":prepare", in_us01(CLOSE_PREPARERS), None),
    ("POST", T + ":check", in_us01(CLOSE_PREPARERS), None),
    ("POST", T + ":review", in_us01(CLOSE_REVIEWERS), None),
    ("POST", T + ":send-back", in_us01(CLOSE_REVIEWERS), {"reason": "matrix"}),
    ("POST", T + ":reopen", in_us01(CONTROLLERS), {"reason": "matrix"}),
    ("POST", T + ":reassign", in_us01(CONTROLLERS), {"reviewer": "matrix-reviewer"}),
    ("GET", "/api/v1/flux", in_us01(READERS), None),
    ("GET", "/api/v1/evidence-packs", in_us01(EXPORTERS), None),  # Stage 11a: controllers and auditors
    ("POST", "/api/v1/flux/explanations", in_us01(CLOSE_PREPARERS), FLUX_LINE),
    ("POST", "/api/v1/flux/reviews", in_us01(CLOSE_REVIEWERS), {"entity_id": "US01", "period": "2026-09"}),
]
AR = "/api/v1/access-reviews"  # Stage 11a
ACCESS_REVIEW_ROWS: list[tuple[str, str, Rule, Any]] = [  # the world's review covers US01, opened by an admin
    ("POST", AR, global_(ADMINS), {"scopes": ["EU01"], "due_on": "2026-12-31"}),  # 409 while the world's is open
    ("GET", AR, anywhere(OVERSEERS), None),
    ("GET", AR + "/{review_id}", anywhere(OVERSEERS), None),
    ("POST", AR + "/{review_id}/items/{assignment_id}:decide", in_us01(CONTROLLERS | ADMINS), {"decision": "keep"}),
    ("POST", AR + "/{review_id}:close", global_(ADMINS), None),  # 409 while items are undecided
    # Stage 13a: a group's grant under review; the allowed hear their groups aren't known (409: no token here)
    (
        "POST",
        AR + "/{review_id}/group-items/{assignment_id}:decide",
        in_us01(CONTROLLERS | ADMINS),
        {"decision": "keep"},
    ),
]
RECONCILIATION_ROWS: list[tuple[str, str, Rule, Any]] = [  # Stage 8c: assigned to someone outside the matrix
    ("GET", RC, in_us01(READERS), None),
    ("GET", RC + "/summary", in_us01(READERS), None),
    ("POST", RC, in_us01(CONTROLLERS), {"entity_id": "US01", "period": "2026-09"}),
    ("POST", RC + ":refresh", in_us01(CONTROLLERS), {"entity_id": "US01", "period": "2026-09"}),
    ("GET", RCO, in_us01(READERS), None),
    ("GET", RCO + "/matching-items", in_us01(READERS), None),  # Stage 15e-3
    ("POST", RCO + ":refresh", in_us01(CLOSE_PREPARERS), None),
    ("POST", RCO + ":support", in_us01(CLOSE_PREPARERS), {"supporting_minor": 0, "note": "matrix"}),
    ("POST", RCO + "/items", in_us01(CLOSE_PREPARERS), RECONCILING_ITEM),
    ("POST", RCO + "/items/{item_id}:remove", in_us01(CLOSE_PREPARERS), None),
    ("POST", RCO + "/items/{item_id}:link", in_us01(CLOSE_PREPARERS), {"journal_id": str(uuid.UUID(int=1))}),
    ("POST", RCO + "/schedule", in_us01(CLOSE_PREPARERS), SCHEDULE_LINE),  # Stage 17b
    ("POST", RCO + "/schedule/{line_id}:remove", in_us01(CLOSE_PREPARERS), None),
    ("POST", RCO + "/schedule/{line_id}:settle", in_us01(CLOSE_PREPARERS), {"settled_in": "2026-09"}),
    ("POST", RCO + "/items/{item_id}/plan", in_us01(CLOSE_PREPARERS), ACTION_PLAN),  # Stage 17c-1
    ("POST", RCO + "/plans/{plan_id}:done", in_us01(CLOSE_PREPARERS), {"note": "matrix"}),
    ("GET", RC + "/action-plans", in_us01(READERS), None),
    ("POST", RCO + ":answer", in_us01(CLOSE_PREPARERS), {"answers": [{"question_id": "q", "answer": "yes"}]}),
    ("POST", RCO + "/days/{day}:explain", in_us01(CLOSE_PREPARERS), {"explanation": "matrix"}),  # Stage 17d-3
    ("POST", RCO + ":prepare", in_us01(CLOSE_PREPARERS), None),
    ("POST", RCO + ":review", in_us01(CLOSE_REVIEWERS), None),
    ("POST", RCO + ":approve", in_us01(CLOSE_REVIEWERS), None),
    ("POST", RCO + ":send-back", in_us01(CLOSE_REVIEWERS), {"reason": "matrix"}),
    ("POST", RCO + ":reopen", in_us01(CONTROLLERS), {"reason": "matrix"}),
    ("POST", RCO + ":reassign", in_us01(CONTROLLERS), {"reviewer": "matrix-reviewer"}),
    ("POST", SR, in_us01(CONTROLLERS), {"entity_id": "US01"}),  # Stage 8c-2: supporting-balances runs
    ("GET", SR, in_us01(READERS), None),
    ("GET", SR + "/{run_id}", in_us01(READERS), None),
]

PD = "/api/v1/personal-data"  # Stage 11d
MATRIX_TOKEN = "pii_" + "0" * 32
PERSONAL_DATA_ROWS: list[tuple[str, str, Rule, Any]] = [
    ("POST", PD + "/reveal", in_us01(PII_READERS), {"scope": "US01", "tokens": [MATRIX_TOKEN], "case": "MATRIX-1"}),
    ("POST", PD + "/search", in_us01(PII_READERS), {"scope": "US01", "value": "SUS01", "case": "MATRIX-1"}),
    ("POST", PD + "/erasures", global_(PRIVACY), {"tokens": [MATRIX_TOKEN], "case": "MATRIX-1"}),  # then 409: in turn
    ("GET", PD + "/erasures", global_(PRIVACY), None),
    ("GET", PD + "/erasures/{run_id}", global_(PRIVACY), None),
]

MATRIX: list[tuple[str, str, Rule, Any]] = [
    *(row for resource in GLOBAL_RESOURCES for row in _global_rows(resource)),
    *_entity_rows("recurring-journals", "rj"),
    *_entity_rows("journal-rules", "jr"),  # Stage 16b
    *JOURNAL_ROWS,
    *POSTING_ROWS,
    *CLOSE_ROWS,
    *RECONCILIATION_ROWS,
    *ACCESS_REVIEW_ROWS,
    *PERSONAL_DATA_ROWS,
    ("GET", MS, in_us01(EVERYONE), None),
    ("POST", MS, in_us01(AUTHORS), "ms"),
    ("GET", MS + "/{config_id}/versions", in_us01(EVERYONE), None),
    ("POST", MS + "/{config_id}/versions", in_us01(AUTHORS), "ms"),
    ("GET", MS + "/{config_id}/versions/{version}", in_us01(EVERYONE), None),
    ("PUT", MS + "/{config_id}/versions/{version}", in_us01(AUTHORS), "ms"),
    ("POST", MS + "/{config_id}/versions/{version}:submit", in_us01(AUTHORS), None),
    ("POST", MS + "/{config_id}/versions/{version}:approve", in_us01(APPROVERS), None),
    ("POST", MS + "/{config_id}/versions/{version}:reject", in_us01(APPROVERS), {"reason": "matrix"}),
    ("POST", MS + "/{config_id}/versions/{version}:activate", in_us01(APPROVERS), None),
    ("POST", MS + "/{config_id}/versions/{version}:retire", in_us01(APPROVERS), {"effective_to": "2027-01-01"}),
    ("GET", "/api/v1/audit-events", anywhere(OVERSEERS), None),
    ("GET", "/api/v1/audit-chain/verification", global_(OVERSEERS), None),  # Stage 9c: the whole chain
    ("GET", "/api/v1/users", global_(OVERSEERS), None),
    ("GET", "/api/v1/role-assignments", global_(OVERSEERS), None),
    ("POST", "/api/v1/role-assignments", global_(ADMINS), "grant"),
    ("POST", "/api/v1/role-assignments/{assignment_id}:revoke", global_(ADMINS), None),
    ("GET", "/api/v1/group-role-assignments", global_(OVERSEERS), None),  # Stage 13a
    ("GET", "/api/v1/workspace-directory", global_(OVERSEERS), None),  # Stage 13c
    ("POST", "/api/v1/group-role-assignments", global_(ADMINS), "group-grant"),  # 409 without the granter's groups
    ("POST", "/api/v1/group-role-assignments/{assignment_id}:revoke", global_(ADMINS), None),
    ("POST", "/api/v1/smoke/runs", anywhere(RUNNERS), {"rows": 10}),
    ("POST", "/api/v1/smoke/runs/{run_id}:cancel", anywhere(RUNNERS), None),
    ("GET", "/api/v1/whoami", anywhere(EVERYONE), None),
    ("GET", "/api/v1/roles", anywhere(EVERYONE), None),
    ("GET", "/api/v1/smoke/runs/{run_id}", anywhere(EVERYONE), None),
    ("GET", "/api/v1/smoke/runs/{run_id}/rows", anywhere(EVERYONE), None),
    ("GET", "/api/v1/smoke/runs/{run_id}/totals", anywhere(EVERYONE), None),
]


def _headers(user: str, **extra: str) -> dict[str, str]:
    return {"X-Forwarded-User": user, "X-Forwarded-Email": f"{user}@example.com", **extra}


def _ms_spec() -> dict[str, Any]:
    return TEMPLATES[MS_ID].model_dump(mode="json") | {"entity_ids": ["US01"]}


_IDS = (  # a journal rule's or recurring journal's id before the template it names
    "rule_id", "recurring_id", "type_id", "definition_id", "mapping_id", "chart_id", "dimension_set_id",
    "entity_set_id", "matrix_id", "template_id", "checklist_id", "rules_id", "profiles_id",
)  # fmt: skip
SAMPLE_BODIES = {
    (res, next((body["spec"][k] for k in _IDS if k in body["spec"]), "accounting_policy")): body
    for res, body in journal_samples()
}
CSV = "journal_key,template_id,accounting_date,description,account,side,amount\nJ1,nope,2026-09-10,x,5020,DR,1\n"
DELEGATION = {"delegate": PREPARER, "entity_ids": ["US01"], "starts_on": "2026-01-01", "ends_on": "2027-12-31"}


def _body(kind: Any) -> Any:
    if isinstance(kind, str) and kind in {"body:data-sources", "ds"}:
        return {"effective_from": "2026-10-01", "spec": SOURCES["orders"].model_dump(mode="json")}
    if isinstance(kind, str) and kind.startswith("body:"):
        resource = kind.removeprefix("body:")
        return SAMPLE_BODIES[(resource, GLOBAL_RESOURCES[resource][1])]
    if kind == "ms":
        return {"effective_from": "2026-10-01", "spec": _ms_spec()}
    if kind == "rj":
        return SAMPLE_BODIES[("recurring-journals", "sample_reserve_top_up")]
    if kind == "jr":  # Stage 16b: a rule reading the sample profiles' cash reconciliations
        return SAMPLE_BODIES[("journal-rules", "sample_cash_adjustments")]
    if kind == "journal":
        return journal_body()
    if kind == "attachment":
        pdf = base64.b64encode(b"%PDF matrix").decode()
        return {"file_name": "m.pdf", "content_type": "application/pdf", "content_base64": pdf}
    if kind == "batch":
        return {"entity_id": "US01", "description": "matrix batch"}
    if kind == "period":
        return {"entity_id": "US01", "period": "2027-01"}
    if kind == "delegation":
        return DELEGATION
    if kind == "grant":
        return {"user_id": "matrix-target", "role": "auditor", "scope": "US01"}
    if kind == "group-grant":
        return {"group": "Matrix Group", "role": "auditor", "scope": "US01"}
    if kind == "command-batch":  # Stage 15d: the world's unmatch, as a batch of one
        return {"entity_id": "US01", "commands": [{k: v for k, v in _body("command").items() if k != "entity_id"}]}
    if kind == "table":  # Stage 15e-2: one the world's workspace has
        return {"table_name": "matrix.ext.other"}
    if kind == "view":
        return {"entity_id": "US01", "name": f"matrix {uuid.uuid4().hex[:8]}", "spec": {"sides": [{"role": "a"}]}}
    if kind == "view-change":
        return {"name": f"matrix {uuid.uuid4().hex[:8]}", "spec": {"sides": [{"role": "b"}]}}
    if kind == "to-reconciliation":  # Stage 15e-3: the world's item, to the world's reconciliation
        items = [{"item_id": RESULT_ITEMS[0], "item_version": 1}]
        return {"entity_id": "US01", "period": "2026-09", "profile_id": "matrix_rec", "kind": "adjustment",
                "description": "matrix", "items": items}  # fmt: skip
    if kind == "to-journal":
        items = [{"item_id": RESULT_ITEMS[0], "item_version": 1}]
        return {"entity_id": "US01", "template_id": "sample_standard_journal", "accounting_date": "2026-09-30",
                "account": "6030", "offset_account": "2430", "items": items}  # fmt: skip
    if kind == "bundle":  # Stage 16a: the world's chart, as another install would export it
        chart = SAMPLE_BODIES[("accounts", "sample_chart")]
        item = {"kind": "chart_of_accounts", "config_id": "sample_chart", "version": 1,
                "effective_from": chart["effective_from"], "content_hash": content_sha256(chart["spec"]),
                "spec": chart["spec"]}  # fmt: skip
        bundle = {"format": "closewise.configuration", "format_version": 1, "exported_at": "2026-12-10T00:00:00+00:00",
                  "exported_by": "matrix", "items": [item], "bundle_hash": bundle_hash([item])}  # fmt: skip
        return {"bundle": bundle, "dry_run": True}
    if kind == "comment":  # Stage 15b-3: on the world's item
        return {"entity_id": "US01", "item_id": RESULT_ITEMS[0], "body": "matrix"}
    if kind == "command":  # Stage 15b-2: unmatch the world's match, as the results show it
        items = [{"item_id": i, "item_version": 1} for i in RESULT_ITEMS]
        return {"entity_id": "US01", "kind": "unmatch", "group_id": RESULT_GROUP, "items": items}
    return kind


def _etag(engine: Engine, kind: str, config_id: str) -> str:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT row_version, content_hash FROM config_versions "
                "WHERE kind = :k AND config_id = :c AND version = 1"
            ),
            {"k": kind, "c": config_id},
        ).one()
    return f'"{row.row_version}-{row.content_hash[:16]}"'


def _fresh_assignment(engine: Engine) -> str:
    assignment_id = uuid.uuid4()
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO role_assignments (assignment_id, user_id, role, scope, granted_by) "
                "VALUES (:id, :u, 'auditor', 'EU01', 'matrix')"
            ),
            {"id": assignment_id, "u": f"revoke-{assignment_id}"},
        )
    return str(assignment_id)


def _fresh_view(engine: Engine, owner: str) -> str:
    """Stage 15d: a view of the caller's own in US01, which only they may change or remove."""
    view_id = uuid.uuid4()
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO matching_views (view_id, match_set_id, entity_id, owner, name, spec) "
                "VALUES (:id, :ms, 'US01', :o, :n, CAST(:spec AS jsonb))"
            ),
            {"id": view_id, "ms": MS_ID, "o": owner, "n": f"matrix {view_id}", "spec": '{"sides": [{"role": "a"}]}'},
        )
    return str(view_id)


def _fresh_group_assignment(engine: Engine) -> str:
    assignment_id = uuid.uuid4()
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO group_role_assignments (assignment_id, group_name, role, scope, granted_by) "
                "VALUES (:id, :g, 'auditor', 'EU01', 'matrix')"
            ),
            {"id": assignment_id, "g": f"revoke-{assignment_id}"},
        )
    return str(assignment_id)


def _journal_world(client: TestClient, engine: Engine) -> dict[str, str]:
    """The Stage 7 objects: an open period, a draft journal with an attachment, a batch, a rejected import, a
    delegation and a notification, all in US01."""
    open_period(engine)
    journal = client.post("/api/v1/journals", json=journal_body(), headers=journal_headers(PREPARER))
    assert journal.status_code == 201, journal.text
    journal_id = journal.json()["journal_id"]
    attached = client.post(
        f"/api/v1/journals/{journal_id}/attachments", json=_body("attachment"), headers=journal_headers(PREPARER)
    )
    linked = client.post(  # Stage 16d-1: a link its preparer added, for the matrix to try to remove
        f"/api/v1/journals/{journal_id}/links",
        json={"url": "https://matrix.example/contract", "label": "Contract"},
        headers=journal_headers(PREPARER),
    )
    assert linked.status_code == 201, linked.text
    batch = client.post("/api/v1/journal-batches", json=_body("batch"), headers=journal_headers(PREPARER))
    imported = client.post(
        "/api/v1/journal-imports?entity_id=US01",
        content=CSV.encode(),
        headers=journal_headers(PREPARER) | {"Content-Type": "text/csv"},
    )
    delegation = client.post("/api/v1/delegations", json=DELEGATION, headers=journal_headers(APPROVER_1))
    assert (attached.status_code, batch.status_code, imported.status_code, delegation.status_code) == (
        201,
        201,
        422,
        201,
    )
    posted = approved(client, create(client))
    run = client.post("/api/v1/posting/runs", json={"entity_id": "US01"}, headers=journal_headers(CONTROLLER))
    assert (run.status_code, run.json()["journal_count"]) == (202, 1), run.text
    assert posted["status"] == "approved"
    with engine.begin() as tx:  # Stage 16c-2: the GL took it, and a file extract holds it
        tx.execute(
            text("UPDATE journals SET status = 'posted', posted_at = clock_timestamp() WHERE journal_id = :id"),
            {"id": posted["journal_id"]},
        )
        made = extracts.create(tx, "US01", "2026-09", actor="matrix-maker")
    assert made is not None
    notification_id = uuid.uuid4()
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO notifications (notification_id, user_id, kind, dedup_key, entity_id, message) "
                "VALUES (:id, :u, 'reminder', :k, 'US01', 'matrix')"
            ),
            {"id": notification_id, "u": APPROVER_1, "k": f"matrix:{notification_id}"},
        )
    return {
        "journal_id": journal_id,
        "attachment_id": attached.json()["attachment_id"],
        "link_id": linked.json()["link_id"],
        "batch_id": batch.json()["batch_id"],
        "import_id": imported.json()["import_id"],
        "delegation_id": delegation.json()["delegation_id"],
        "notification_id": str(notification_id),
        "posting_run_id": run.json()["run_id"],
        "extract_id": made[0]["extract_id"],
        **_ledger_world(engine),
        **_close_world(engine),
        "from_currency": "EUR",
        "to_currency": "USD",
        "on": "2026-09-15",
        "entity_id": "US01",
        "period": "2026-09",
    }


def _ledger_world(engine: Engine) -> dict[str, str]:
    """Stage 8a: a settled journaling run and an accepted ERP extract for US01, written directly."""
    run_id, extract_id, digest = uuid.uuid4(), uuid.uuid4(), "e" * 64
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO config_snapshots (snapshot_hash, purpose, configuration_hash, entity_id, content, "
                "created_by) VALUES (:h, 'journaling', :h, 'US01', '{}'::jsonb, 'matrix') ON CONFLICT DO NOTHING"
            ),
            {"h": digest},
        )
        tx.execute(
            text(
                "INSERT INTO journaling_runs (run_id, entity_id, requested_by, snapshot_hash, configuration_hash, "
                "status, reconciled_at) VALUES (:id, 'US01', 'matrix', :h, :h, 'reconciled', clock_timestamp())"
            ),
            {"id": run_id, "h": digest},
        )
        tx.execute(
            text(
                "INSERT INTO erp_trial_balances (extract_id, entity_id, period, version, status, sha256, currency, "
                "line_count, uploaded_by) VALUES (:id, 'US01', '2026-09', 1, 'accepted', :h, 'USD', 1, 'matrix')"
            ),
            {"id": extract_id, "h": digest},
        )
        tx.execute(
            text("INSERT INTO erp_trial_balance_lines (extract_id, account, balance_minor) VALUES (:id, '1110', 0)"),
            {"id": extract_id},
        )
    matching_run = uuid.uuid4()  # Stage 15a: a settled matching run for US01
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO config_snapshots (snapshot_hash, purpose, configuration_hash, entity_id, content, "
                "created_by) VALUES (:h, 'matching', :h, 'US01', '{}'::jsonb, 'matrix') ON CONFLICT DO NOTHING"
            ),
            {"h": "f" * 64},
        )
        tx.execute(
            text(
                "INSERT INTO matching_runs (run_id, match_set_id, match_set_version, entity_id, requested_by, "
                "snapshot_hash, configuration_hash, status, reason, settled_at) VALUES (:id, "
                "'t3_stripe_bank_bai2_us01', 1, 'US01', 'matrix', :h, :h, 'refused', 'a sample', clock_timestamp())"
            ),
            {"id": matching_run, "h": "f" * 64},
        )
    return {"journaling_run_id": str(run_id), "matching_run_id": str(matching_run)}


def _close_world(engine: Engine) -> dict[str, str]:
    """Stage 8b: US01's September checklist with one automatic task, written directly; and (8c) a reconciliation."""
    item_id, supporting_run, erasure_id, plan_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO close_checklists (entity_id, period, checklist_id, checklist_version, calendar_code, "
                "escalate_after_days, generated_by) VALUES ('US01', '2026-09', 'matrix', 1, 'US_FED', 2, 'matrix')"
            )
        )
        tx.execute(
            text(
                "INSERT INTO close_tasks (entity_id, period, task_id, position, name, due_day, due_on, check_name, "
                "status) VALUES ('US01', '2026-09', 'matrix_check', 1, 'Matrix', 1, '2026-10-01', "
                "'journals_settled', 'open')"
            )
        )
        tx.execute(  # Stage 8c: a reconciliation with an item, prepared by someone outside the matrix
            text(
                "INSERT INTO reconciliations (entity_id, period, profile_id, profiles_id, profiles_version, name, "
                "account, risk, frequency, preparer, reviewer, supporting_source, currency, tolerance_minor, status, "
                "generated_by) VALUES ('US01', '2026-09', 'matrix_rec', 'matrix', 1, 'Matrix', '1110', 'medium', "
                "'monthly', :prep, :rev, 'entered', 'USD', 0, 'open', 'matrix')"
            ),
            {"prep": PREPARER, "rev": APPROVER_1},
        )
        tx.execute(
            text(
                "INSERT INTO reconciliation_items (item_id, entity_id, period, profile_id, kind, description, "
                "amount_minor, arose_on, created_by) VALUES (:id, 'US01', '2026-09', 'matrix_rec', 'list_component', "
                "'matrix', 1, '2026-09-01', 'matrix')"
            ),
            {"id": item_id},
        )
        tx.execute(  # Stage 17c-1: an action plan on the item, owned by someone outside the matrix
            text(
                "INSERT INTO reconciliation_action_plans (plan_id, item_id, entity_id, period, profile_id, owner, "
                "due_on, action, created_by) VALUES (:id, :item, 'US01', '2026-09', 'matrix_rec', 'matrix-owner', "
                "'2026-10-15', 'matrix', 'matrix')"
            ),
            {"id": plan_id, "item": item_id},
        )
        tx.execute(  # Stage 8c-2: a settled supporting-balances run
            text(
                "INSERT INTO supporting_runs (run_id, entity_id, through, requested_by, status, inputs_digest, "
                "balances, settled_at) VALUES (:id, 'US01', '2026-09', 'matrix', 'succeeded', :d, 0, clock_timestamp())"
            ),
            {"id": supporting_run, "d": "f" * 64},
        )
        tx.execute(  # Stage 11d: a settled erasure
            text(
                "INSERT INTO pii_erasures (run_id, requested_by, case_ref, tokens, status, deleted_rows, settled_at) "
                "VALUES (:id, 'matrix', 'MATRIX-0', ARRAY[:t], 'erased', 1, clock_timestamp())"
            ),
            {"id": erasure_id, "t": MATRIX_TOKEN},
        )
    return {
        "task_id": "matrix_check",
        "profile_id": "matrix_rec",
        "item_id": str(item_id),
        "line_id": str(uuid.UUID(int=17)),  # Stage 17b: the preparer's refusal comes before the line is looked for
        "plan_id": str(plan_id),  # Stage 17c-1
        "day": "2026-09-01",  # Stage 17d-3: the preparer's refusal comes before the day is looked for
        "supporting_run_id": str(supporting_run),
        "erasure_id": str(erasure_id),
    }


RESULT_GROUP, RESULT_ITEMS = "g-matrix", ("i-matrix-a", "i-matrix-b")


def _results() -> dict[str, list[dict[str, Any]]]:
    """Stage 15b: one match of the matrix's match set in US01, as the read path reads the tables a run writes."""
    at = 1_790_000_000_000_000  # microseconds since the epoch
    items = [
        {c.name: None for c in MATCH_ITEMS.columns}
        | {
            "match_set_id": MS_ID,
            "item_id": item_id,
            "entity_id": "US01",
            "data_source_id": "orders",
            "role": role,
            "item_version": 1,
            "status": "matched",
            "group_id": RESULT_GROUP,
            "updated_run_id": "r-matrix",
            "updated_at": at,
            "currency": "USD",
            "amount_minor": 1250,
            "transaction_date": "2026-09-30",
        }
        for item_id, role in zip(RESULT_ITEMS, ("a", "b"), strict=True)
    ]
    group = {
        "match_set_id": MS_ID,
        "group_id": RESULT_GROUP,
        "entity_id": "US01",
        "rule_id": "exact",
        "match_type": "automatic",
        "status": "active",
        "currency": "USD",
        "difference_minor": 0,
        "reason_code": None,
        "item_count": 2,
        "created_run_id": "r-matrix",
        "created_at": at,
        "updated_run_id": "r-matrix",
        "updated_at": at,
    }
    members = [
        {k: i[k] for k in ("match_set_id", "item_id", "entity_id", "item_version", "role", "amount_minor")}
        | {"group_id": RESULT_GROUP}
        for i in items
    ]
    moves = [
        {
            "match_set_id": MS_ID,
            "item_id": i["item_id"],
            "run_id": "r-matrix",
            "seq": 1,
            "entity_id": "US01",
            "from_status": None,
            "to_status": "matched",
            "group_id": RESULT_GROUP,
            "reason": "auto_rule",
            "at": at,
        }
        for i in items
    ]
    return {
        MATCH_ITEMS.key: items,
        MATCH_GROUPS.key: [group],
        MATCH_GROUP_ITEMS.key: members,
        MATCH_ITEM_STATE_LOG.key: moves,
    }


class _Workspace:
    """Stage 15e-2: the workspace's tables as the column lookup sees them: any in the matrix's catalog."""

    def columns(self, name: str) -> list[TableColumn] | None:
        return [TableColumn("line_id", "bigint", False)] if name.startswith("matrix.ext.") else None


@pytest.fixture
def world(client: TestClient, engine: Engine, lake: ReferenceBackend, ctx: AppContext) -> dict[str, str]:
    set_up(engine)  # the Stage 7 configuration, active, and the journal people (journalkit)
    ctx.tables = _Workspace()  # Stage 15e-2
    for table, rows in _results().items():  # Stage 15b: one match of the matrix's match set in US01
        lake.load(table, rows)
    for scope in ("US01", "GLOBAL"):
        assign(engine, SETUP_AUTHOR, "config_author", scope)
    assign(engine, SETUP_AUTHOR, "match_preparer", "US01")
    activate(engine, ConfigKind.DATA_SOURCE, UPLOAD_SOURCE.source_id, UPLOAD_SOURCE)  # Stage 15e-1
    activate(engine, ConfigKind.JOURNAL_RULE, MATRIX_RULE.rule_id, MATRIX_RULE)  # Stage 16b-2
    for resource in GLOBAL_RESOURCES:  # in dependency order: a definition needs its event type and mapping
        key = {"Idempotency-Key": f"setup-{uuid.uuid4()}"}
        r = client.post(f"/api/v1/{resource}", json=_body(f"body:{resource}"), headers=_headers(SETUP_AUTHOR, **key))
        assert r.status_code == 201, r.text
    for resource, spec in (
        (MS, _body("ms")),
        ("/api/v1/recurring-journals", _body("rj")),
        ("/api/v1/journal-rules", _body("jr")),  # Stage 16b
    ):
        key = {"Idempotency-Key": f"setup-{uuid.uuid4()}"}
        created = client.post(resource, json=spec, headers=_headers(SETUP_AUTHOR, **key))
        assert created.status_code == 201, created.text
    key = {"Idempotency-Key": f"setup-{uuid.uuid4()}"}
    run = client.post("/api/v1/smoke/runs", json={"rows": 10}, headers=_headers(SETUP_AUTHOR, **key))
    assert run.status_code == 202
    world = {"run_id": run.json()["run_id"], **_journal_world(client, engine)}
    assign(engine, "matrix-admin", "platform_admin", "GLOBAL")  # Stage 11a: a review of US01's access
    with engine.begin() as tx:  # Stage 13a: and a group's grant in it
        tx.execute(
            text(
                "INSERT INTO group_role_assignments (assignment_id, group_name, role, scope, granted_by) "
                "VALUES (gen_random_uuid(), 'Matrix Reviewed', 'auditor', 'US01', 'matrix')"
            )
        )
    key = {"Idempotency-Key": f"setup-{uuid.uuid4()}"}
    opened = client.post(AR, json={"scopes": ["US01"], "due_on": "2026-12-31"}, headers=_headers("matrix-admin", **key))
    assert opened.status_code == 201, opened.text
    item = next(i for i in opened.json()["items"] if i["user_id"] == PREPARER)  # not a matrix user: no self-review
    (group_item,) = opened.json()["group_items"]
    command_id = uuid.uuid4()  # Stage 15b-2: a command on the world's match, waiting for a second person
    with engine.begin() as tx:
        tx.execute(
            text(
                "INSERT INTO matching_commands (command_id, match_set_id, entity_id, kind, items, item_ids, "
                "needs_approval, status, requested_by) VALUES (:id, :ms, 'US01', 'hold', CAST(:items AS jsonb), "
                "CAST(:ids AS text[]), true, 'awaiting_approval', 'matrix-maker')"
            ),
            {"id": command_id, "ms": MS_ID, "items": '[{"item_id": "i-matrix-a", "item_version": 1}]',
             "ids": ["i-matrix-a"]},
        )  # fmt: skip
        tx.execute(
            text(
                "INSERT INTO matching_tables (table_name, columns, registered_by) VALUES ('matrix.ext.lines', "
                """CAST('[{"name": "line_id", "type": "bigint", "nullable": false}]' AS jsonb), 'matrix-admin')"""
            )
        )  # Stage 15e-2: a table registered from the workspace
        upload_id = uuid.uuid4()  # Stage 15e-1: an upload of the world's upload source, landed, one row rejected
        tx.execute(
            text(
                "INSERT INTO matching_uploads (upload_id, source_id, source_version, entity_id, file_name, "
                "file_sha256, file_bytes, rows_accepted, rows_rejected, status, run_id, uploaded_by, settled_at) "
                "VALUES (:id, :source, 1, 'US01', 'matrix.csv', repeat('a', 64), 60, 1, 1, 'ingested', "
                "gen_random_uuid(), 'matrix-maker', clock_timestamp())"
            ),
            {"id": upload_id, "source": UPLOAD_SOURCE.source_id},
        )
        tx.execute(
            text(
                "INSERT INTO matching_upload_rejects (upload_id, row_number, reason) VALUES (:id, 3, 'Amount is empty')"
            ),
            {"id": upload_id},
        )
        rule_run = uuid.uuid4()  # Stage 16b-2: a finished run of the world's rule
        tx.execute(
            text(
                "INSERT INTO journal_rule_runs (run_id, entity_id, rule_id, rule_version, period, trigger, "
                "requested_by, status, started_at, sources_read, journals_made, skipped, finished_at) VALUES (:id, "
                "'US01', :rule, 1, '2026-08', 'person', 'matrix-maker', 'succeeded', clock_timestamp(), 0, 0, 0, "
                "clock_timestamp())"
            ),
            {"id": rule_run, "rule": MATRIX_RULE.rule_id},
        )
        exception_id = uuid.uuid4()  # Stage 15b-3: an exception the world's run found
        tx.execute(
            text(
                "INSERT INTO matching_exceptions (exception_id, match_set_id, entity_id, item_id, item_version, role, "
                "currency, amount_minor, transaction_date, found_run_id, last_run_id, status) VALUES (:id, :ms, "
                "'US01', 'i-matrix-b', 1, 'b', 'USD', 1250, '2026-09-30', :run, :run, 'open')"
            ),
            {"id": exception_id, "ms": MS_ID, "run": world["matching_run_id"]},
        )
    return {
        **world,
        "review_id": opened.json()["review_id"],
        "review_item": item["assignment_id"],
        "review_group_item": group_item["assignment_id"],
        "command_id": str(command_id),
        "exception_id": str(exception_id),
        "upload_id": str(upload_id),
        "table_name": "matrix.ext.lines",
        "rule_id": MATRIX_RULE.rule_id,
        "journal_rule_run_id": str(rule_run),
    }


def _run_and_result_ids(world: dict[str, str], path: str) -> dict[str, str]:
    """The world's run of the path's kind, and for a match set's results the world's match."""
    runs = {R: "posting_run_id", JR: "journaling_run_id", MR: "matching_run_id", SR: "supporting_run_id",
            PD: "erasure_id", JRN: "journal_rule_run_id"}  # fmt: skip
    found: dict[str, str] = {}
    for prefix, key in runs.items():  # in this order: a later prefix wins, as it always did
        if path.startswith(prefix):
            found["run_id"] = world[key]
    if path.startswith(MSR):  # Stage 15b: the world's match, not a reconciliation's item
        found |= {"match_set_id": MS_ID, "group_id": RESULT_GROUP, "item_id": RESULT_ITEMS[0]}
    return found


def _call(
    client: TestClient, engine: Engine, world: dict[str, str], user: str, entry: tuple[Any, ...], *, token: bool = False
) -> Any:
    method, path, _, body = entry
    headers = _headers(user, **{"Idempotency-Key": f"m-{uuid.uuid4()}"})
    if token:  # Stage 13a: user authorization's token, so the caller's groups are read
        headers["X-Forwarded-Access-Token"] = f"tok-{user.replace('@', '-at-')}"
    resource = path.split("/")[3]
    kind, config_id = GLOBAL_RESOURCES.get(resource) or ENTITY_RESOURCES.get(resource, ("match_set", MS_ID))
    values = {**world, "config_id": config_id, "version": "1"}
    if "{assignment_id}" in path and "/group-items/" in path:
        values["assignment_id"] = world["review_group_item"]
    elif "{assignment_id}" in path and path.startswith("/api/v1/group-role-assignments"):
        values["assignment_id"] = _fresh_group_assignment(engine)
    elif "{assignment_id}" in path:
        values["assignment_id"] = world["review_item"] if path.startswith(AR) else _fresh_assignment(engine)
    if "{version}" in path and method != "GET":
        headers["If-Match"] = _etag(engine, kind, config_id)
    values |= _run_and_result_ids(world, path)
    if "{view_id}" in path:  # Stage 15d: one of the caller's own views, at its first version
        values["view_id"] = _fresh_view(engine, user)
        headers["If-Match"] = '"1"'
    url = path.format(**values)
    if path.startswith(MSR):  # Stage 15b-3: comments are read on an item, the world's; 15d: members of its group
        on = {"/comments": f"&item_id={RESULT_ITEMS[0]}", "/members": f"&group_id={RESULT_GROUP}"}
        url += "?entity_id=US01" + next((q for end, q in on.items() if path.endswith(end)), "")
    if path.startswith(("/api/v1/gl/", "/api/v1/erp/")) or path in QUERY:
        url += "?" + QUERY.get(path, "entity_id=US01")
    if body == "csv":
        headers["Content-Type"] = "text/csv"
        response = client.post(url + "?entity_id=US01", content=CSV.encode(), headers=headers)
    elif body == "erp-csv":  # Stage 8a: a valid extract, so an allowed caller gets a 201
        headers["Content-Type"] = "text/csv"
        response = client.post(url, content=b"account,balance\n1110,1.00\n4010,-1.00\n", headers=headers)
    elif body == "upload":  # Stage 15e-1: a file the world's upload source reads
        headers["Content-Type"] = "text/csv"
        file = b"Reference,Booked on,Amount\nR-1,2026-09-30,12.50\n"
        response = client.post(f"{url}&data_source_id={UPLOAD_SOURCE.source_id}", content=file, headers=headers)
    elif body == "member":
        response = client.post(url, json={"journal_id": world["journal_id"]}, headers=headers)
    elif body == "write-back":  # the draft journal: past authorization it is refused as not posted (409)
        entries = [{"journal_id": world["journal_id"], "document_id": "ERP-MATRIX"}]
        response = client.post(url, json={"entries": entries}, headers=headers)
    else:
        response = client.request(method, url, json=_body(body), headers=headers)
    if method == "GET" and path in (MS, "/api/v1/recurring-journals", "/api/v1/journal-rules"):  # filtered: listed
        listed = [i["config_id"] for i in response.json()["items"]]
        return 200 if config_id in listed else 403
    if method == "GET" and path in LISTED:
        if response.status_code != 200:
            return response.status_code
        return 200 if values[LISTED[path]] in [i[LISTED[path]] for i in response.json()["items"]] else 403
    return response.status_code


def test_the_matrix_covers_every_operation() -> None:
    covered = {(m, p) for m, p, _, _ in MATRIX}
    served = {(m, p) for m, p, op in operations() if op.get("x-close-access") != "public"}
    assert covered == served


def test_authorization_matrix(client: TestClient, engine: Engine, world: dict[str, str]) -> None:
    unexpected: list[str] = []
    checks = 0
    for role in ROLES:
        for scope in SCOPES:
            user = f"{role}@{scope}"
            assign(engine, user, role, scope)
            for entry in MATRIX:
                status = _call(client, engine, world, user, entry)
                checks += 1
                expect_allow = entry[2](role, scope)
                assert status < 500, (user, entry[:2], status)
                allowed = status not in {401, 403, 404}
                if allowed != expect_allow:
                    kind = "unexpected allow" if allowed else "unexpected deny"
                    unexpected.append(f"{kind}: {user} {entry[0]} {entry[1]} -> {status}")
    assert checks == len(ROLES) * len(SCOPES) * len(MATRIX)
    assert unexpected == [], "\n".join(unexpected)


class _GroupOfOne:
    """Stage 13a: the identity endpoint as the group variant plays it: each matrix user is the one member of a group
    named after them, which holds their role."""

    def identity(self, token: str) -> Identity:
        user = token.removeprefix("tok-").replace("-at-", "@")
        return Identity(f"{user}@example.com", frozenset({f"g:{user}"}))


def test_authorization_matrix_through_groups(
    engine: Engine, ctx: AppContext, settings: Settings, world: dict[str, str]
) -> None:
    """The same matrix with every role held through a group, not granted to the person (Stage 13a): the same
    allows, the same denials. The context is the fixtures' own, with the identity endpoint added."""
    ctx = build_context(
        settings, engine=engine, compute=ctx.compute, query=ctx.query, rates=ctx.rates, calendars=ctx.calendars,
        history=ctx.history, vault=ctx.vault, tables=ctx.tables, groups=_GroupOfOne(),
    )  # fmt: skip
    unexpected: list[str] = []
    with TestClient(create_app(context=ctx)) as client:
        for role in ROLES:
            for scope in SCOPES:
                user = f"{role}@{scope}"
                with engine.begin() as tx:
                    tx.execute(
                        text(
                            "INSERT INTO group_role_assignments (assignment_id, group_name, role, scope, granted_by) "
                            "VALUES (gen_random_uuid(), :g, :r, :s, 'matrix')"
                        ),
                        {"g": f"g:{user}", "r": role, "s": scope},
                    )
                for entry in MATRIX:
                    status = _call(client, engine, world, user, entry, token=True)
                    assert status < 500, (user, entry[:2], status)
                    allowed = status not in {401, 403, 404}
                    if allowed != entry[2](role, scope):
                        kind = "unexpected allow" if allowed else "unexpected deny"
                        unexpected.append(f"{kind}: {user} {entry[0]} {entry[1]} -> {status}")
    assert unexpected == [], "\n".join(unexpected)
