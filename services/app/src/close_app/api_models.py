"""What the UI's routes answer (Stage 9a): described for the OpenAPI document, never applied.

The routes build their JSON by hand, so what they send stays exactly as before. These models only describe it, so the
UI's types can be generated from the OpenAPI document (``frontend/src/api``). ``tests/test_api_models.py`` checks each
described route's real answers against its model, with unknown fields refused, so a description can't drift from
what is sent.

**Money.** Every integer field named ``*_minor`` is an amount in minor units. The UI reads those fields exactly, from
the JSON text into a ``BigInt``, because a browser's ``JSON.parse`` rounds integers past 2**53 - 1.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from close_contracts.config.journal_rules import JournalRule
from close_contracts.config.journal_workflow import Entity, JournalTemplate
from close_contracts.config.journaling import ChartOfAccounts, DimensionSet
from close_contracts.config.match_set import WorkspaceField


class _Described(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------------------------- who is calling


class WhoAmI(_Described):
    user_id: str
    email: str
    display_name: str
    entities: list[str]  # the entities whose data the caller may see
    roles: list[tuple[str, str]]  # (role, scope)
    permissions: dict[str, list[str]]  # scope -> the actions held there (the server still checks every request)
    request_id: str | None
    groups: list[str] = []  # Stage 13a: the groups the caller holds roles through
    groups_known: bool = False  # whether those were read (with user authorization's token)
    via_groups: list[tuple[str, str, str]] = []  # (role, scope, group) for each role held through a group
    own_roles: list[tuple[str, str]] = []  # (role, scope) granted to the caller directly


class Person(_Described):
    user_id: str
    email: str
    display_name: str


class PersonList(_Described):
    items: list[Person]


# ---------------------------------------------------------------------------------------------- journals


JournalStatus = Literal[
    "draft", "pending_approval", "approved", "posting", "posted", "erp_confirmed", "erp_rejected", "cancelled"
]  # fmt: skip


class JournalSummary(_Described):
    """A journal as lists show it."""

    journal_id: str
    entity_id: str
    number: int
    template_id: str
    template_version: int
    period: str
    accounting_date: str
    currency: str
    description: str
    header: dict[str, Any]
    status: JournalStatus
    source: Literal["manual", "import", "recurring", "reversal", "matching", "rule"]  # 15e-3 matching, 16b rule
    auto_reverse: bool
    revision: int
    content_hash: str
    total_debit_minor: int
    total_credit_minor: int
    line_count: int
    batch_id: str | None
    import_id: str | None
    recurring_id: str | None
    recurring_period: str | None
    reverses_journal_id: str | None
    created_by: str
    created_at: str
    submission: int
    submitted_by: str | None
    submitted_at: str | None
    matrix_id: str | None
    matrix_version: int | None
    routing: dict[str, Any] | None
    risk_score: int | None
    risk_version: int | None
    risk_factors: dict[str, Any] | None
    required_levels: int | None
    current_level: int | None
    level_since: str | None
    approved_at: str | None
    bypass_reason: str | None
    cancelled_by: str | None
    cancelled_at: str | None
    posting_run_id: str | None
    posted_at: str | None
    posted_version: int | None
    erp_document_id: str | None
    erp_confirmed_at: str | None
    erp_confirmed_by: str | None
    functional_currency: str
    functional_debit_minor: int | None
    functional_credit_minor: int | None
    ledger_line_count: int | None
    conversion_hash: str | None
    row_version: int
    rule_id: str | None  # Stage 16b: the journal rule that made it, and its version
    rule_version: int | None
    original_period: str | None  # a prior-period adjustment: the period it belongs to, booked in a later one
    erp_document_url: str | None  # Stage 16c: the ERP's link to its document
    erp_message: str | None  # the ERP's message when it rejected the journal
    erp_rejected_at: str | None
    erp_check_reason: str | None  # why the ERP's check last refused it: a posting run leaves it approved
    erp_checked_at: str | None
    erp_skip: bool  # never sent to the ERP: the reversal of a journal the ERP rejected
    etag: str


class ErpPosting(_Described):
    """One of the ERP's answers for a journal (Stage 16c): to a check before posting, a post after the GL took it, or a
    reversal; accepted, refused, rejected, or failed when the ERP couldn't be asked."""

    posting_id: str
    journal_id: str
    revision: int
    call: Literal["check", "post", "reverse"]
    adapter: str
    outcome: Literal["accepted", "refused", "rejected", "failed"]
    code: str | None
    message: str | None
    document_id: str | None
    url: str | None
    requested_by: str
    at: str


class ErpPostingList(_Described):
    items: list[ErpPosting]  # oldest first: the journal's last 200


class JournalComment(_Described):
    """A comment on a journal (Stage 16d-1): by anyone who may read it, kept as written, never changed or removed."""

    comment_id: str
    journal_id: str
    author: str
    body: str
    created_at: str


class JournalCommentList(_Described):
    items: list[JournalComment]  # oldest first: the first 500
    total: int  # how many the journal has


class JournalLink(_Described):
    """A link on a journal (Stage 16d-1): an https address and its label, added by the preparer while it is a draft.
    A removed link is kept, marked removed."""

    link_id: str
    journal_id: str
    url: str
    label: str
    added_by: str
    added_at: str
    removed_by: str | None
    removed_at: str | None


class JournalLinkList(_Described):
    items: list[JournalLink]  # removed ones too, the first 200; 20 live at most


class ExtractTotals(_Described):
    journals: int
    debit_minor: int
    credit_minor: int


class ExtractFile(_Described):
    sha256: str
    rows: int
    bytes: int


class JournalExtract(_Described):
    """A file extract of an entity's posted journals of a period, for an ERP without a connector (Stage 16c-2): the
    record its files are made again from on download, and its manifest's counts, totals and files (layout 1:
    ``journals.csv``, ``journal_lines.csv`` and ``journals.jsonl``)."""

    extract_id: str
    entity_id: str
    period: str
    layout_version: int
    journal_count: int
    line_count: int  # ledger lines, FX rounding lines included
    totals: dict[str, ExtractTotals]  # by the journals' currency
    functional_totals: dict[str, ExtractTotals]  # by the entity's functional currency
    files: dict[str, ExtractFile]
    manifest_sha256: str
    created_by: str
    created_at: str


class ExtractedJournal(_Described):
    journal_id: str
    number: int
    revision: int
    content_hash: str


class JournalExtractDetail(JournalExtract):
    journals: list[ExtractedJournal]  # the journals it holds, in number order


class JournalExtractList(_Described):
    items: list[JournalExtract]  # newest first
    next_cursor: str | None = None


class JournalExtractWaiting(_Described):
    """What the next extract of a period would take: the posted journals the ERP hasn't answered for and no extract
    holds, and their ledger lines. ``connector``: the entity's journals go to the ERP through its connector, so it has
    no extracts."""

    entity_id: str
    period: str
    journals: int
    lines: int
    connector: bool


class JournalLine(_Described):
    line_no: int
    account: str
    side: Literal["DR", "CR"]
    amount_minor: int
    dimensions: dict[str, str]
    description: str | None
    values: dict[str, Any]


class Approval(_Described):
    level: int
    approver: str
    on_behalf_of: str | None
    content_hash: str
    approved_at: str
    batch_id: str | None


JournalAction = Literal["edit", "attach", "submit", "cancel", "recall", "approve", "reject", "reverse"]


class Journal(JournalSummary):
    """One journal with its lines, the current submission's approvals, its frozen conversion, if any, and what the
    caller may do to it now (``workflow.allowed_actions``; the steps still check every rule)."""

    lines: list[JournalLine]
    approvals: list[Approval]
    conversion: dict[str, Any] | None
    extract_id: str | None  # Stage 16c-2: the file extract that holds it, once posted
    allowed_actions: list[JournalAction]


class JournalList(_Described):
    items: list[JournalSummary]
    next_cursor: str | None  # pass it back as ``cursor`` for the next page; None on the last page


class JournalCount(_Described):
    """How many journals a list's filters select (Stage 12a): Home's tiles count without loading the journals."""

    count: int
    capped: bool  # True when there are at least ``count`` (COUNT_CAP), and more may follow


class HistoryEntry(_Described):
    history_id: int
    journal_id: str | None
    batch_id: str | None
    action: str
    from_status: str | None
    to_status: str | None
    submission: int
    level: int | None
    actor: str  # a user id, or ``system:journal-workflow`` for automatic steps
    on_behalf_of: str | None
    reason: str | None
    at: str


class History(_Described):
    items: list[HistoryEntry]


class Attachment(_Described):
    attachment_id: str
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by: str
    uploaded_at: str
    removed_by: str | None
    removed_at: str | None


class AttachmentList(_Described):
    items: list[Attachment]


class ImportIssue(_Described):
    """One problem with an imported file. ``path`` says where: ``/rows/<line>/<column>`` or ``/rows/<line>``, with
    the file's own line number (the header is line 1), or ``/`` for the whole file."""

    code: str
    path: str
    message: str


class ImportedJournal(_Described):
    journal_id: str
    number: int
    status: Literal["draft", "pending_approval", "approved"]  # Stage 16c-3: an import may submit what it creates
    etag: str


class JournalImport(_Described):
    """An import that created its journals (201). One that didn't answers 422, a problem document with these fields
    (``journals`` empty) and its ``issues``: all or nothing."""

    import_id: str
    status: Literal["created"]
    sha256: str
    rows: int
    journals: list[ImportedJournal]


BatchStatus = Literal["draft", "pending_approval", "approved", "cancelled"]
BatchAction = Literal["add", "submit", "cancel", "recall", "approve", "reject"]


class BatchSummary(_Described):
    """A batch as lists show it (Stage 9b)."""

    batch_id: str
    entity_id: str
    description: str
    status: BatchStatus
    created_by: str
    created_at: str
    submission: int
    submitted_by: str | None
    submitted_at: str | None
    required_levels: int | None
    current_level: int | None
    level_since: str | None
    approved_at: str | None
    cancelled_by: str | None
    cancelled_at: str | None
    row_version: int
    journal_count: int


class Batch(BatchSummary):
    """One batch with its journals, its ETag, and what the caller may do to it now (the moves still check)."""

    etag: str
    journals: list[JournalSummary]
    allowed_actions: list[BatchAction]


class BatchList(_Described):
    items: list[BatchSummary]
    next_cursor: str | None


class JournalImportRecord(_Described):
    """An import as recorded, whether it created its journals or not."""

    import_id: str
    entity_id: str
    sha256: str
    row_count: int
    journal_count: int
    status: Literal["created", "rejected"]
    issues: list[ImportIssue]
    imported_by: str
    imported_at: str


class JournalSetup(_Described):
    """What a journal editor needs for one entity, from the active configuration."""

    entity: Entity
    templates: list[TemplateVersion]
    chart: ChartOfAccounts
    dimensions: DimensionSet | None
    currency_exponents: dict[str, int]  # minor units per currency code


class TemplateVersion(_Described):
    version: int
    template: JournalTemplate


# ---------------------------------------------------------------------------------------------- periods and notices


class Period(_Described):
    entity_id: str
    period: str
    starts_on: str
    ends_on: str
    status: Literal["open", "soft_closed", "closed", "locked"]
    opened_by: str
    opened_at: str
    soft_closed_by: str | None
    soft_closed_at: str | None
    closed_by: str | None
    closed_at: str | None
    locked_by: str | None
    locked_at: str | None
    reopened_by: str | None
    reopened_at: str | None
    reopen_reason: str | None
    row_version: int
    etag: str


class PeriodList(_Described):
    items: list[Period]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


class Notification(_Described):
    notification_id: str
    user_id: str
    kind: str
    entity_id: str
    journal_id: str | None
    batch_id: str | None
    message: str
    created_at: str
    read_at: str | None
    task_ref: str | None


class NotificationList(_Described):
    items: list[Notification]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


# ---------------------------------------------------------------------------------------------- the close (Stage 9b)


class CloseTask(_Described):
    task_id: str
    position: int
    name: str
    instructions: str
    due_day: int
    due_on: str
    depends_on: list[str]
    preparer: str | None
    reviewer: str | None
    check_name: str | None
    status: Literal["open", "prepared", "done"]
    prepared_by: str | None
    prepared_at: str | None
    note: str | None
    reviewed_by: str | None
    reviewed_at: str | None
    checked_at: str | None
    evidence: dict[str, Any] | None
    row_version: int
    kind: Literal["automatic", "manual"]


class CheckedTask(CloseTask):
    """An automatic task after its check: whether the check passed (its evidence says why)."""

    passed: bool


class TaskEvent(_Described):
    action: Literal["generate", "prepare", "check", "review", "reject", "reopen", "reassign"]
    actor: str
    at: str
    note: str | None
    detail: dict[str, Any] | None


class CloseTaskDetail(CloseTask):
    history: list[TaskEvent]


class Checklist(_Described):
    entity_id: str
    period: str
    checklist_id: str
    checklist_version: int
    calendar_code: str | None
    calendar_version: int | None
    escalate_after_days: int | None
    generated_by: str
    generated_at: str
    tasks: list[CloseTask]
    done: int
    complete: bool


class FluxExplanation(_Described):
    explanation_id: str
    explanation: str
    explained_by: str
    explained_at: str
    current: bool  # whether it still explains the amounts the server computes now


class FluxLine(_Described):
    account: str
    account_type: str | None
    measure: Literal["closing", "activity"]
    current_minor: int
    comparison_minor: int
    change_minor: int
    percent: str | None  # the change against the comparison, two decimals; None when the comparison is zero
    needs_explanation: bool
    explanation: FluxExplanation | None


class FluxReview(_Described):
    review_id: str
    reviewed_by: str
    reviewed_at: str
    flux_hash: str
    current: bool  # whether it signed off the lines as they are now


class FluxRules(_Described):
    rules_id: str
    version: int


class Flux(_Described):
    entity_id: str
    period: str
    comparison_period: str
    currency: str
    rules: FluxRules
    lines: list[FluxLine]
    needing_explanation: int
    explained: int
    unexplained: list[str]
    explainers: list[str]
    flux_hash: str
    review: FluxReview | None


# ---------------------------------------------------------------------------------------------- reconciliations


ReconStatus = Literal["open", "prepared", "reviewed", "certified"]
ReconAction = Literal["refresh", "edit", "prepare", "review", "approve", "send_back", "reopen", "reassign"]


class ReconMatchingSupport(_Described):
    """Stage 15e-3: the match set whose side's items open at the period's end are the supporting balance."""

    match_set_id: str
    side: Literal["a", "b", "c"]
    negate: bool  # the account carries the items' opposite sign


class ReconMatchingRead(_Described):
    """What the latest refresh read of the match set: the version of ``match.items`` it pinned, the items open at the
    period's end (those still unmatched, and those matched by a match that cleared after it) and their totals in the
    reconciliation's currency, how many in other currencies it left out, and the match set's latest run then."""

    version: int
    read_at: str
    period_end: str
    open_items: int
    open_minor: int
    cleared_items: int
    cleared_minor: int
    other_currencies: dict[str, int]
    latest_run_id: str
    latest_run_at: str
    oldest_open_on: str | None = None  # Stage 17a: the oldest item still unmatched, in any currency


class ReconChecklistQuestion(_Described):
    question_id: str
    text: str


class ReconAnswer(_Described):
    """A checklist question's answer (Stage 17c-2), and who gave it when."""

    answer: Literal["yes", "no", "na"]
    comment: str
    by: str
    at: str


class Reconciliation(_Described):
    """A reconciliation (Stage 8c): a frozen copy of its profile, the balances last recorded and its sign-offs.
    ``unexplained_minor`` is the GL balance less the supporting balance less the listed items, once both balances
    are in; ``current`` says whether the GL balance was read after the ledger last changed."""

    entity_id: str
    period: str
    profile_id: str
    profiles_id: str
    profiles_version: int
    name: str
    account: str
    risk: Literal["low", "medium", "high"]
    frequency: Literal["monthly", "quarterly", "daily"]  # Stage 17d-3: daily, with a day per business day
    preparer: str
    reviewer: str
    approver: str | None
    supporting_source: Literal["entered", "stored_value", "seller_payables", "psp_balance", "match_set", "schedule"]
    template: Literal["standard", "bank", "prepaid", "accrual"]  # Stage 17b
    currency: str
    tolerance_minor: int
    tolerance_bps: int  # Stage 17a: of the GL balance; the larger of the two is allowed
    auto_rule: Literal["zero_balance", "no_activity", "within_tolerance_of_last", "matched"] | None
    stale_after_days: int | None  # the matched rule's: how old an item still open may be
    instructions: str
    status: ReconStatus
    gl_minor: int | None
    activity_minor: int | None
    gl_lines: int | None
    gl_read_at: str | None
    supporting_minor: int | None
    supporting_note: str | None
    supporting_run_id: str | None  # Stage 8c-2: the run a computed supporting balance came from
    prepared_by: str | None
    prepared_at: str | None
    reviewed_by: str | None
    reviewed_at: str | None
    approved_by: str | None
    approved_at: str | None
    certified_at: str | None
    auto_evidence: dict[str, Any] | None
    generated_by: str
    generated_at: str
    row_version: int
    items_minor: int
    item_count: int
    unexplained_minor: int | None
    allowance_minor: int  # Stage 17a: the difference allowed now, the larger of the amount and the percentage
    allowance_from: Literal["amount", "percentage"]
    within_tolerance: bool | None
    current: bool | None
    allowed_actions: list[ReconAction]
    matching_support: ReconMatchingSupport | None = None  # Stage 15e-3
    matching_read: ReconMatchingRead | None = None
    checklist: list[ReconChecklistQuestion]  # Stage 17c-2: its profile's questions, as generated
    checklist_answers: dict[str, ReconAnswer]  # by question id
    checklist_gaps: list[str]  # the questions not answered yet, or answered no without a comment
    statements: dict[str, str]  # what each sign-off affirms: prepare, review, approve
    statement_sha256: dict[str, str]  # each statement's SHA-256, which its sign-off sends as affirmed
    group_accounts: list[str]  # Stage 17d-1: more accounts reconciled with its own as one
    calendar_code: str | None  # Stage 17d-3: a daily one's, the calendar its days were made from
    calendar_version: int | None
    days_total: int  # its business days (none unless it is daily)
    days_open: int  # those neither certified by the rule nor explained: the month waits for them


class ReconDay(_Described):
    """A daily reconciliation's day (Stage 17d-3): its GL balance at the day's end and its supporting balance (a bank
    day's statement balance, entered when it is explained; a match set's items open at the day's end, read), and
    whether the matched rule certified it or its preparer explained it. ``reached``: the last read began after the
    day ended, so its balances are the day's."""

    day: str
    gl_minor: int | None
    gl_read_at: str | None
    supporting_minor: int | None
    supporting_note: str | None
    matching_read: dict[str, Any] | None
    status: Literal["open", "certified", "explained"]
    explanation: str | None
    explained_by: str | None
    explained_at: str | None
    certified_at: str | None
    evidence: dict[str, Any] | None  # the rule's, certified or not: why it did or didn't
    row_version: int
    difference_minor: int | None
    reached: bool


class ReconMatchingItem(_Described):
    """An item a reconciliation's supporting balance counted (Stage 15e-3), as the match set held it at the version the
    refresh read: still unmatched then, or matched by a match that cleared after the period's end."""

    match_set_id: str
    item_id: str
    role: str
    status: Literal["open", "suggested", "in_transit", "held", "matched"]  # at the read; matched: cleared since
    transaction_date: str
    value_date: str | None
    currency: str
    amount_minor: int
    reference: str | None
    reference_2: str | None
    description: str | None
    group_id: str | None
    cleared_on: str | None
    age_days: int  # from its transaction date to the period's end


class ReconMatchingItemPage(_Described):
    items: list[ReconMatchingItem]
    next_cursor: str | None
    version: int | None  # the version of match.items the refresh read; None before any read


class ReconciliationRow(Reconciliation):
    oldest_item_days: int | None  # the oldest listed item's age at the period's end
    open_plans: int  # Stage 17c-1: its required adjustments' open action plans
    overdue_plans: int  # and those past their due date


class ReconciliationPage(_Described):
    items: list[ReconciliationRow]
    next_cursor: str | None


class ProfilesRef(_Described):
    profiles_id: str
    version: int


class ReconciliationSummary(_Described):
    entity_id: str
    period: str
    total: int
    by_status: dict[str, int]
    by_risk: dict[str, int]
    not_current: int  # GL balances never read, or read before the ledger last changed
    not_generated: int  # due under the active profiles, not generated yet
    not_generated_ids: list[str]
    profiles: ProfilesRef | None  # the active reconciliation profiles


class ReconItem(_Described):
    item_id: str
    kind: Literal["timing", "adjustment", "list_component"]
    description: str
    reference: str
    amount_minor: int
    arose_on: str
    expected_clear_on: str | None
    journal_id: str | None
    carried_from: str | None  # the earlier period's item it was carried from
    created_by: str
    created_at: str
    removed_by: str | None
    removed_at: str | None
    age_days: int  # at the period's end
    age_bucket: Literal["0-30", "31-60", "61-90", "over-90"]
    removed: bool


class AgeTotal(_Described):
    count: int
    amount_minor: int


class ReconEvent(_Described):
    action: Literal[
        "generate",
        "refresh",
        "support",
        "add_item",
        "remove_item",
        "link_item",
        "prepare",
        "review",
        "approve",
        "auto_certify",
        "send_back",
        "reopen",
        "reassign",
        "add_line",  # Stage 17b
        "remove_line",
        "settle_line",
        "set_plan",  # Stage 17c-1
        "plan_done",
        "answer",  # Stage 17c-2
        "explain_day",  # Stage 17d-3
    ]
    actor: str  # a user id, or ``system:auto-certification``
    at: str
    note: str | None
    detail: dict[str, Any] | None


class PreviousReconciliation(_Described):
    period: str
    gl_minor: int | None
    supporting_minor: int | None
    certified_at: str | None
    status: ReconStatus


class ReconScheduleLine(_Described):
    """A line of a prepaid or accrual reconciliation's schedule (Stage 17b), with what it gives at the period's end.
    A prepaid line amortizes straight-line from ``starts`` over ``months``; an accrual was accrued in ``starts`` and is
    open until the month it settles."""

    line_id: str
    kind: Literal["prepaid", "accrual"]
    description: str
    reference: str
    amount_minor: int
    starts: str  # a prepaid line's first month amortized; the month an accrual was accrued
    months: int | None  # a prepaid line's term
    expected_by: str | None  # the month an accrual is expected to settle
    settled_in: str | None
    settled_by: str | None
    settled_at: str | None
    carried_from: str | None  # the earlier period's line it was carried from
    created_by: str
    created_at: str
    removed_by: str | None
    removed_at: str | None
    removed: bool
    ends: str | None  # the last month a prepaid line amortizes
    unamortized_minor: int | None  # a prepaid line's remainder at the period's end
    amortized_in_minor: int | None  # and what the period amortizes
    open: bool | None  # an accrual still open at the period's end
    overdue: bool  # an accrual open after the month it was expected to settle


class ReconSchedule(_Described):
    kind: Literal["prepaid", "accrual"]
    lines: list[ReconScheduleLine]  # removed ones too, marked
    live: int  # lines not removed
    balance_minor: int  # the supporting balance the live lines give: prepaid remainders, or open accruals negated
    amortized_in_minor: int | None  # the period's amortization, for a prepaid schedule
    open: int  # accruals open at the period's end
    overdue: int


class ReconActionPlan(_Described):
    """A required adjustment's action plan (Stage 17c-1): who books it, by when, and what they will do. It is open
    until it is done, withdrawn (another replaced it) or carried (its item carried to the next period, with a new
    plan naming it)."""

    plan_id: str
    item_id: str
    entity_id: str
    period: str
    profile_id: str
    owner: str
    due_on: str
    action: str
    status: Literal["open", "done", "withdrawn", "carried"]
    carried_from: str | None
    created_by: str
    created_at: str
    closed_by: str | None
    closed_at: str | None
    closed_note: str | None
    overdue: bool  # open past its due date


class ReconActionPlanRow(ReconActionPlan):
    name: str  # its reconciliation's
    account: str
    currency: str
    item_description: str
    item_minor: int


class ReconActionPlanPage(_Described):
    items: list[ReconActionPlanRow]
    next_cursor: str | None


class ReconciliationDetail(Reconciliation):
    previous: PreviousReconciliation | None  # the latest earlier certified one of the profile
    period_end: str
    items: list[ReconItem]  # removed ones too, marked
    ages: dict[str, AgeTotal]  # the listed items by age bucket
    schedule: ReconSchedule | None  # Stage 17b: a prepaid or accrual reconciliation's
    plans: list[ReconActionPlan]  # Stage 17c-1: its adjustments' action plans, closed ones too
    days: list[ReconDay]  # Stage 17d-3: a daily one's business days, the first first
    history: list[ReconEvent]


class ItemAdded(Reconciliation):
    item_id: str  # the new item


class LineAdded(Reconciliation):
    line_id: str  # Stage 17b: the new schedule line


class PlanSet(Reconciliation):
    plan_id: str  # Stage 17c-1: the new action plan


class GeneratedReconciliations(_Described):
    entity_id: str
    period: str
    profiles_id: str
    profiles_version: int
    generated: list[str]
    carried_items: int
    carried_lines: int  # Stage 17b: schedule lines carried from the previous certified reconciliations


class SupportingRun(_Described):
    """A run of the supporting-balances job for an entity (Stage 8c-2)."""

    run_id: str
    entity_id: str
    through: str
    requested_by: str
    requested_at: str
    status: Literal["running", "succeeded", "refused", "failed"]
    inputs_digest: str | None
    balances: int | None  # how many it stored
    reason: str | None
    settled_at: str | None
    row_version: int


class SupportingRunList(_Described):
    items: list[SupportingRun]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


class SupportingBalance(_Described):
    period: str
    source: Literal["stored_value", "seller_payables", "psp_balance"]
    currency: str
    balance_minor: int  # in the GL's sign: a debit positive
    components: dict[str, int]  # how it was reached (a roll-forward's opening, movements and closing, for example)


class SupportingRunDetail(SupportingRun):
    items: list[SupportingBalance]


class RefreshedReconciliations(_Described):
    entity_id: str
    period: str
    read_at: str
    refreshed: int
    outcomes: dict[str, int]  # kept (a later read was recorded), read, reset (the balance moved), auto_certified
    reset: list[str]
    auto_certified: list[str]


# ---------------------------------------------------------------------------------------------- the ledger (Stage 9b)


class AccountBalance(_Described):
    account: str
    opening_minor: int
    debits_minor: int
    credits_minor: int
    closing_minor: int
    lines: int


class Balances(_Described):
    entity_id: str
    period: str
    accounts: list[AccountBalance]
    debits_minor: int
    credits_minor: int
    balanced: bool


class RollForwardAccount(_Described):
    account: str
    opening_minor: int
    debits_minor: int
    credits_minor: int
    closing_minor: int


class RollForwardPeriod(_Described):
    period: str
    accounts: list[RollForwardAccount]


class RollForwardBreak(_Described):
    account: str
    period: str
    closing_minor: int
    next_opening_minor: int


class RollForward(_Described):
    entity_id: str
    periods: list[RollForwardPeriod]
    ties: bool
    breaks: list[RollForwardBreak]


class LedgerLine(_Described):
    journal_id: str
    number: int
    line_no: int
    period: str
    account: str
    side: Literal["DR", "CR"]
    amount_minor: int
    currency: str
    debit_minor: int | None
    credit_minor: int | None
    line_description: str | None
    journal_description: str | None
    source: str
    entity_id: str
    functional_amount_minor: int | None
    functional_currency: str | None
    line_kind: str | None


class LedgerLines(_Described):
    lines: list[LedgerLine]
    next_cursor: str | None
    version: int


# ---------------------------------------------------------------------------------------------- recurring journals (9b)


class RecurringMade(_Described):
    period: str
    journal_id: str
    number: int
    status: JournalStatus


class RecurringItem(_Described):
    """An active recurring journal: its schedule, one journal's amount, and what it made."""

    recurring_id: str
    description: str
    template_id: str
    frequency: Literal["monthly", "quarterly"]
    day: int
    first_period: str
    last_period: str | None
    preparer: str
    auto_approve: bool
    currency: str  # the journal's currency: the entity's functional currency when the definition names none
    amount_minor: int  # one journal's debits (as much as its credits)
    line_count: int
    next_due: str | None  # the next period due and not made whose day is still to come
    missed: list[str]  # periods due by now with no journal: skipped, and its preparer was told why
    journals: list[RecurringMade]  # the latest twelve


class RecurringSchedule(_Described):
    entity_id: str
    items: list[RecurringItem]


# ---------------------------------------------------------------------------------------------- tie-outs (Stage 9b)


class ErpExtract(_Described):
    """An ERP trial balance as uploaded, accepted or rejected. A rejected upload answers 422, a problem document
    with these fields (its status the HTTP status) and its ``issues``."""

    extract_id: str
    entity_id: str
    period: str
    version: int
    status: Literal["accepted", "rejected"]
    sha256: str
    currency: str
    line_count: int
    issues: list[ImportIssue]
    uploaded_by: str
    uploaded_at: str


class ErpExtractList(_Described):
    items: list[ErpExtract]


class ErpTieOutLine(_Described):
    account: str
    gl_closing_minor: int
    erp_balance_minor: int
    difference_minor: int  # the ERP's balance less the GL's closing balance
    status: Literal["ties", "differs", "gl_only", "erp_only"]


class ErpExtractRef(_Described):
    extract_id: str
    version: int
    sha256: str
    uploaded_at: str


class ErpTieOut(_Described):
    """Each account's closing balance in the Databricks GL against the latest accepted ERP extract."""

    entity_id: str
    period: str
    extract: ErpExtractRef
    items: list[ErpTieOutLine]
    differences: int
    ties: bool


class PostingSums(_Described):
    lines: int
    debit_minor: int  # functional minor units (Stage 9b: named so, so clients read them exactly; were debits, credits)
    credit_minor: int


class PostingTieOutLine(_Described):
    entity_id: str
    period: str
    postgres: PostingSums
    ledger: PostingSums
    ties: bool


class PostingTieOut(_Described):
    """Posted journals in Postgres against the lines in the Delta ledger, by entity and period."""

    items: list[PostingTieOutLine]
    ties: bool


# ---------------------------------------------------------------------------------------------- governance (Stage 9c)

ConfigAction = Literal["edit", "submit", "approve", "reject", "activate", "retire"]


class ConfigVersionSummary(_Described):
    """A configuration version as lists show it, with what the caller may do to it now (the transitions still
    check every rule)."""

    kind: str
    config_id: str
    version: int
    status: Literal["draft", "submitted", "approved", "active", "retired"]
    effective_from: str
    effective_to: str | None
    content_hash: str
    entity_ids: list[str]
    authors: list[str]
    created_by: str
    created_at: str
    submitted_by: str | None
    submitted_at: str | None
    approved_by: str | None
    approved_at: str | None
    activated_by: str | None
    activated_at: str | None
    retired_by: str | None
    retired_at: str | None
    row_version: int
    etag: str
    allowed_actions: list[ConfigAction]


class ConfigVersion(ConfigVersionSummary):
    """One version with its specification, whose shape is the kind's model in close_contracts."""

    spec: dict[str, Any]


class ConfigVersionList(_Described):
    items: list[ConfigVersionSummary]


class ConfigurationItem(_Described):
    """One active configuration version in a bundle (Stage 16a): its kind, id, version, effective date, content hash
    (over its specification as exported) and specification."""

    kind: str
    config_id: str
    version: int
    effective_from: str
    content_hash: str
    spec: dict[str, Any]


class ConfigurationBundle(_Described):
    """Configuration exported from one install, for another to import as drafts (Stage 16a), with the hash of its
    items."""

    format: str
    format_version: int
    exported_at: str
    exported_by: str
    items: list[ConfigurationItem]
    bundle_hash: str


class ConfigurationImported(_Described):
    """What an import made of one item: the draft it created, or the latest version here that it equals."""

    kind: str
    config_id: str
    outcome: Literal["created", "unchanged"]
    version: int
    status: str
    effective_from: str


class ConfigurationImport(_Described):
    """An import's answer, or a dry run's: what each item came to."""

    dry_run: bool
    bundle_hash: str
    items: list[ConfigurationImported]


class RoleInfo(_Described):
    role: str
    actions: list[str]


class RoleList(_Described):
    items: list[RoleInfo]


class UserRoles(_Described):
    user_id: str
    roles: list[tuple[str, str]]  # (role, scope)


class UserList(_Described):
    items: list[UserRoles]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


Leaver = Literal["dormant", "gone"]  # Stage 13c
GoneReason = Literal["inactive", "unknown"]


class Assignment(_Described):
    assignment_id: str
    user_id: str
    role: str
    scope: str
    granted_by: str
    granted_at: str
    # Stage 13c: whether the grantee has left (in lists; a grant or revocation's answer leaves them out)
    last_seen_on: str | None = None  # the day of their latest request
    leaver: Leaver | None = None  # dormant: no request for the setting's days; gone: the workspace says so
    gone_reason: GoneReason | None = None  # inactive, or not listed by the workspace at all


class RevokedAssignment(Assignment):
    revoked_by: str


class GroupAssignment(_Described):  # Stage 13a
    """A role granted to a group, in a scope: its members hold it while their groups are known to the app."""

    assignment_id: str
    group: str
    role: str
    scope: str
    granted_by: str
    granted_at: str
    members_known: int  # the members the app has read within the day (others hold it too once they sign in)


class GroupAssignmentList(_Described):
    items: list[GroupAssignment]
    next_cursor: str | None = None


class RevokedGroupAssignment(GroupAssignment):
    revoked_by: str


class AssignmentList(_Described):
    items: list[Assignment]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


class AccessReviewSummary(_Described):  # Stage 11a
    review_id: str
    scopes: list[str]
    due_on: str
    status: str
    opened_by: str
    opened_at: str
    closed_by: str | None
    closed_at: str | None
    item_count: int
    group_item_count: int = 0  # Stage 13a: grants to groups under review
    revoked: int | None
    row_version: int


class AccessReviewItem(_Described):
    review_id: str
    assignment_id: str
    user_id: str
    role: str
    scope: str
    granted_by: str
    granted_at: str
    decision: str | None
    reason: str | None
    decided_by: str | None
    decided_at: str | None
    row_version: int
    may_decide: bool
    last_seen_on: str | None = None  # Stage 13c, as on an Assignment
    leaver: Leaver | None = None
    gone_reason: GoneReason | None = None
    last_groups: list[str] = []  # the groups the app last read for the person, however long ago


class AccessReviewGroupItem(_Described):  # Stage 13a
    review_id: str
    assignment_id: str
    group: str
    role: str
    scope: str
    granted_by: str
    granted_at: str
    decision: str | None
    reason: str | None
    decided_by: str | None
    decided_at: str | None
    row_version: int
    members_known: int  # the group's members the app has read within the day
    may_decide: bool


class AccessReview(AccessReviewSummary):
    undecided: int
    items: list[AccessReviewItem]  # Stage 12a: a page of the items the caller sees, in scope, user and role order
    next_cursor: str | None = None
    group_items: list[AccessReviewGroupItem] = []  # Stage 13a: the grants to groups the caller sees, whole


class AccessReviewList(_Described):
    items: list[AccessReviewSummary]


class Delegation(_Described):
    delegation_id: str
    delegator: str
    delegate: str
    entity_ids: list[str]
    starts_on: str
    ends_on: str
    created_by: str
    created_at: str
    revoked_by: str | None
    revoked_at: str | None


class DelegationList(_Described):
    items: list[Delegation]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


class AuditEvent(_Described):
    seq: int
    recorded_at: str
    actor: str
    action: str
    outcome: str
    entity_ids: list[str]
    target: str | None
    request_id: str | None
    payload: dict[str, Any] | None


class AuditEventList(_Described):
    """A page of events. Oldest first by default (``next_after`` continues); with ``before``, newest first
    (``next_before`` continues)."""

    items: list[AuditEvent]
    next_after: int | None
    next_before: int | None


class ChainVerification(_Described):
    """One slice of the audit chain's verification: from ``after`` (with ``prev``, the hash there) up to ``checked_to``.
    ``done`` once the head is reached; ``ok`` false at the first event that breaks the chain, with where and why."""

    head_seq: int
    after: int
    checked_to: int
    prev: str  # the hash at checked_to, hex: the next slice's prev
    events: int  # checked in this slice
    done: bool
    ok: bool
    first_bad_seq: int | None
    reason: str | None


class JournalingRun(_Described):
    """A journaling run (Stage 8a): the stand-in journaled one entity's data under a pinned configuration."""

    run_id: str
    entity_id: str
    requested_by: str
    requested_at: str
    snapshot_hash: str
    configuration_hash: str
    pinned_inputs: str | None
    status: Literal["running", "reconciled", "refused", "failed"]
    inputs_digest: str | None
    events: int | None
    lines: int | None
    lines_written: int | None
    rollups: int | None
    rollups_written: int | None
    suspense_lines: int | None
    prior_period_adjustments: int | None
    commit_version: int | None
    reason: str | None
    result: dict[str, Any] | None
    reconciled_at: str | None
    row_version: int


class JournalingRunList(_Described):
    items: list[JournalingRun]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


class MatchingRun(_Described):
    """A matching run (Stage 15a): the stand-in ran one match set's active version for one entity, continuing from
    what earlier runs left. The counts are this run's: of the items in its pool, how many it matched, put in
    suggestions, classified in transit or left open. ``totals`` has the rest: the items held as they were, new,
    corrected and voided, the entity's items by status after the run, the groups made, kept, superseded and broken,
    each rule's counts, and the rows written."""

    run_id: str
    match_set_id: str
    match_set_version: int
    entity_id: str
    requested_by: str
    requested_at: str
    snapshot_hash: str
    configuration_hash: str
    status: Literal["running", "succeeded", "refused", "failed"]
    items: int | None
    matched: int | None
    suggested: int | None
    in_transit: int | None
    open: int | None
    digest: str | None  # what the run decided, by source identity (the reference matcher's digest)
    totals: dict[str, Any] | None
    reason: str | None
    result: dict[str, Any] | None
    settled_at: str | None
    row_version: int


class JournalRuleRun(_Described):
    """A run of a journal rule (Stage 16b, ADR-0041): queued by a journal preparer for a period, or by a matching run of
    the match set it reads, then run by the scheduler. ``sources_read`` counts what it read, booked sources included;
    ``journals_made`` the journals it made (some left drafts, listed in ``skips`` with why); ``skipped`` the sources it
    couldn't book, the first 200 of them in ``skips``. ``more_to_read`` says more wait for the next run."""

    run_id: str
    entity_id: str
    rule_id: str
    rule_version: int
    period: str
    trigger: Literal["person", "matching_run"]
    matching_run_id: str | None
    requested_by: str
    requested_at: str
    status: Literal["queued", "running", "succeeded", "failed"]
    started_at: str | None
    finished_at: str | None
    read_versions: dict[str, int]
    sources_read: int | None
    journals_made: int | None
    skipped: int | None
    skips: list[dict[str, str]]
    more_to_read: bool
    reason: str | None


class JournalRuleRunList(_Described):
    items: list[JournalRuleRun]
    next_cursor: str | None = None  # send it back as ``cursor`` for the next page; None on the last


class ActiveJournalRule(_Described):
    """An active journal rule in an entity (Stage 16b-3), as an administrator configured it, with its latest run there
    (none yet: null)."""

    version: int
    effective_from: str
    rule: JournalRule
    latest_run: JournalRuleRun | None


class JournalRuleSummary(_Described):
    """An entity's active journal rules (Stage 16b-3), for the people who prepare and read its journals."""

    entity_id: str
    items: list[ActiveJournalRule]


class MatchingRunList(_Described):
    items: list[MatchingRun]
    next_cursor: str | None = None  # send it back as ``cursor`` for the next page; None on the last


class MatchingItem(_Described):
    """An item of a match set as it stands (Stage 15b): its state after the latest run, and the fields of its current
    version. Dates are ISO dates; ``updated_at`` is when a run last changed it."""

    match_set_id: str
    item_id: str
    entity_id: str
    data_source_id: str
    role: str  # the side it is on: a, b or c
    item_version: int
    status: Literal["open", "matched", "suggested", "in_transit", "held", "voided"]  # held: set aside by a person
    group_id: str | None  # the live group that holds it
    suggestion_group_id: str | None  # the suggestion it is in, waiting for a person
    updated_run_id: str
    updated_at: str
    currency: str
    amount_minor: int
    transaction_date: str
    value_date: str | None
    reference: str | None
    reference_2: str | None
    reference_3: str | None
    description: str | None
    counterparty: str | None
    text_1: str | None
    text_2: str | None
    text_3: str | None
    text_4: str | None
    text_5: str | None
    text_6: str | None
    number_1: int | None
    number_2: int | None
    number_3: int | None
    number_4: int | None
    date_1: str | None
    date_2: str | None
    source_key: str | None  # the landing row's identity key values, as canonical JSON
    cleared_on: str | None = None  # Stage 15e-3: matched, the latest transaction date among its match's members


class MatchingTotal(_Described):
    currency: str
    items: int
    amount_minor: int


class MatchingItemPage(_Described):
    """A page of a match set's items (Stage 15b), and with the first page what the filter finds in all, by currency."""

    items: list[MatchingItem]
    totals: list[MatchingTotal] | None = None
    next_cursor: str | None = None  # send it back as ``cursor`` for the next page; None on the last
    version: int | None = None  # the Delta version read: every page of one listing reads the same


class MatchingGroup(_Described):
    """A group a matching run made (Stage 15b): automatic, suggested for a person, or by hand later; live (``active``,
    ``pending``, ``confirmed``) or ended, with the reason it ended."""

    match_set_id: str
    group_id: str
    entity_id: str
    rule_id: str | None
    match_type: str
    status: Literal["active", "pending", "confirmed", "rejected", "superseded", "unmatched", "broken"]
    currency: str  # XXX for a group across currencies
    difference_minor: int
    reason_code: str | None
    item_count: int
    created_run_id: str
    created_at: str
    updated_run_id: str
    updated_at: str
    command_id: str | None = None  # Stage 15b-2: the command of a person that made the group or last changed it


class MatchingGroupPage(_Described):
    items: list[MatchingGroup]
    next_cursor: str | None = None
    version: int | None = None


class MatchingMember(_Described):
    """A group's member as the group holds it (the version matched and its amount), and its item as it is now."""

    match_set_id: str
    group_id: str
    item_id: str
    entity_id: str
    item_version: int
    role: str
    amount_minor: int
    item: MatchingItem | None


class MatchingGroupDetail(_Described):
    group: MatchingGroup
    members: list[MatchingMember]


class MatchingMove(_Described):
    """One move of an item by a run: from and to which status, in which group, and why."""

    match_set_id: str
    item_id: str
    run_id: str
    seq: int
    entity_id: str
    from_status: str | None
    to_status: str
    group_id: str | None
    reason: str
    at: str
    command_id: str | None = None  # Stage 15b-2: the command of a person behind the move


class MatchingItemHistory(_Described):
    item: MatchingItem
    moves: list[MatchingMove]


class MatchingCommandItem(_Described):
    """An item as the person saw it: its id and the version they read."""

    item_id: str
    item_version: int


class MatchingCommand(_Described):
    """A person's command on a match set's results (Stage 15b-2): what it asks, why, whether a second person approves
    it first, and its outcome once a run applied or refused it. ``status`` moves from ``awaiting_approval`` (or
    straight from ``queued``) to ``in_run`` when a run takes it, then ``applied`` or ``refused``; or it ends
    ``declined`` or ``cancelled``. A match by hand records the currency and difference it leaves (``XXX`` and 0 across
    currencies)."""

    command_id: str
    match_set_id: str
    entity_id: str
    kind: Literal["confirm", "reject", "manual_match", "unmatch", "hold", "release"]
    group_id: str | None
    items: list[MatchingCommandItem]
    reason_code: str | None
    comment: str
    currency: str | None
    difference_minor: int | None
    needs_approval: bool
    status: Literal["awaiting_approval", "queued", "in_run", "applied", "refused", "declined", "cancelled"]
    requested_by: str
    requested_at: str
    decided_by: str | None
    decided_at: str | None
    decision_comment: str | None
    run_id: str | None  # the run that took it last
    outcome_reason: str | None  # why the run refused it
    outcome_group_id: str | None  # the group it acted on, or the group a match by hand made
    settled_at: str | None
    row_version: int


class MatchingCommandList(_Described):
    items: list[MatchingCommand]
    next_cursor: str | None = None  # send it back as ``cursor`` for the next page; None on the last


class MatchingComment(_Described):
    """A comment on an item or a group of a match set's results (Stage 15b-3), as written: never edited."""

    comment_id: str
    match_set_id: str
    entity_id: str
    item_id: str | None
    group_id: str | None
    body: str
    author: str
    created_at: str


class MatchingCommentList(_Described):
    items: list[MatchingComment]  # the oldest first, at most 500


class MatchingException(_Described):
    """An item a match set left open past its threshold (Stage 15b-3), as the runs found it, with its owner, status
    and resolution. ``last_run_id`` is the latest run that still found it open."""

    exception_id: str
    match_set_id: str
    entity_id: str
    item_id: str
    item_version: int
    role: str
    currency: str
    amount_minor: int
    transaction_date: str
    reference: str | None  # the item's reference, as people know it
    found_run_id: str
    found_at: str
    last_run_id: str
    status: Literal["open", "investigating", "resolved"]
    owner: str | None
    assigned_by: str | None
    assigned_at: str | None
    resolution: str | None
    resolved_by: str | None
    resolved_at: str | None
    row_version: int


class MatchingExceptionList(_Described):
    items: list[MatchingException]
    next_cursor: str | None = None  # send it back as ``cursor`` for the next page; None on the last


class MatchSetWaiting(_Described):
    """What waits for people in a match set in one entity (Stage 15d): its open exceptions, and the commands waiting
    for a second person. The suggestions waiting are the latest run's ``suggested``."""

    entity_id: str
    open_exceptions: int
    awaiting_approval: int


class MatchSetCard(_Described):
    """A match set in the library (Stage 15c): the version that runs (or, before one is active, the latest), the
    latest version's number and status, and the latest run in each entity where the caller reads matching."""

    match_set_id: str
    name: str
    kind: str
    entity_ids: list[str]
    sources: list[str]  # "role: data source", for example "a: stripe_payouts"
    pass_rules: int
    automatic_rules: int
    timing_rules: int
    active_version: int | None
    latest_version: int
    latest_status: Literal["draft", "submitted", "approved", "active", "retired"]
    last_runs: list[MatchingRun]
    waiting: list[MatchSetWaiting]  # Stage 15d: in each entity where something waits for people


class MatchSetLibrary(_Described):
    items: list[MatchSetCard]


class CatalogColumn(_Described):
    name: str
    type: str  # the rule language's type: string, bigint, decimal, date, timestamp, boolean
    nullable: bool


class CatalogTable(_Described):
    table: str  # a landing table's key, for example landing.orders
    columns: list[CatalogColumn]
    identity_hint: list[str]  # the columns that identify a row in the platform's own data source for it, if any


class CatalogField(_Described):
    name: str  # a canonical item field a data source maps to
    type: str
    required: bool


class CatalogSignature(_Described):
    params: list[str]
    returns: str
    variadic: bool  # the last parameter repeats
    literal: list[int]  # the argument positions that must be literals


class CatalogFunction(_Described):
    name: str
    signatures: list[CatalogSignature]


class CatalogRuleKind(_Described):
    kind: str
    stand_in: bool  # whether the matching stand-in runs it (the Spark matcher will run them all)


class MatchingCatalog(_Described):
    """What the matching builders offer (Stage 15c), from the contracts: what a data source can read and map to, the
    rule language's functions, and the choices of every part of a match set."""

    landing_tables: list[CatalogTable]
    item_fields: list[CatalogField]
    functions: list[CatalogFunction]
    roles: list[str]
    rule_kinds: list[CatalogRuleKind]
    outcomes: list[str]
    ambiguity: list[str]
    conditions: list[str]
    text_ops: list[str]
    text_algorithms: list[str]
    date_units: list[str]
    amount_modes: list[str]
    sign_modes: list[str]
    currency_modes: list[str]
    schedule_modes: list[str]
    sign_conventions: list[str]
    date_formats: list[str]
    timestamp_formats: list[str]
    calendar_pattern: str


class JournalingTable(_Described):
    table: str  # a landing table's key, for example landing.orders
    columns: list[CatalogColumn]
    identity_key: list[str]  # the columns a lookup into the table names, all of them; none: it can't be looked up


class JournalingField(_Described):
    name: str
    type: str  # the rule language's type
    required: bool  # every source of an event type maps it


class JournalingLimits(_Described):
    sources: int  # an event type's
    lookups: int  # a source's
    amounts: int
    attributes: int
    identities: int
    event_types: int  # a definition's
    lines_min: int
    lines_max: int
    keys: int  # a mapping's keys, and the key expressions of a line's account
    rows: int  # a mapping's
    description: int  # an event type's or a mapping's
    name: int  # a definition's


class JournalingPatterns(_Described):
    config_id: str
    event_code: str
    name: str  # an amount, attribute, alias, line or dimension
    account: str


class JournalingCatalog(_Described):
    """What the journaling builders offer (Stage 16e), from the contracts: what an event type can read and declare,
    what a definition's expressions read besides an event's fields, the rule language's functions, the limits and
    forms, and the period statuses that take automated entries."""

    landing_tables: list[JournalingTable]
    event_fields: list[JournalingField]
    amount_type: str  # amounts are whole minor units
    attribute_type: str
    rule_fields: list[JournalingField]  # the event's code and the policy switches
    functions: list[CatalogFunction]
    sides: list[str]
    limits: JournalingLimits
    patterns: JournalingPatterns
    automated_statuses: list[str]
    stopped_statuses: list[str]  # a month in one of these books its events in the first open period after it


class SetupEventSource(_Described):
    source_id: str
    landing_table: str
    accounting_date: dict[str, Any]  # the expression that dates its events: their period is its month


class SetupEventType(_Described):
    type_id: str
    version: int
    status: Literal["draft", "submitted", "approved", "active"]  # live
    event_type: str  # the code definitions name
    description: str
    fields: list[JournalingField]
    sources: list[SetupEventSource]


class SetupMapping(_Described):
    mapping_id: str
    version: int
    status: Literal["draft", "submitted", "approved", "active"]  # live
    description: str
    keys: list[str]  # what each key value means
    rows: int
    default_account: str | None


class SetupDefinition(_Described):
    definition_id: str
    version: int
    status: Literal["draft", "submitted", "approved", "active"]  # live
    name: str
    event_types: list[str]
    lines: int
    mappings: list[str]  # the mappings its lines' accounts are looked up in
    accounts: list[str]  # the accounts its lines name


class JournalingSetup(_Described):
    """What the journaling builders pick from (Stage 16e): the latest live version of each event type, mapping and
    definition, and the chart and dimension set, as the server's save checks see them. Up to 1,000 of each kind, by
    id; the totals say how many there are."""

    event_types: list[SetupEventType]
    event_types_total: int
    mappings: list[SetupMapping]
    mappings_total: int
    definitions: list[SetupDefinition]
    definitions_total: int
    chart: ChartOfAccounts | None
    dimensions: DimensionSet | None


class PostingSkip(_Described):
    """A journal a posting run left out, and why: its requester prepared it or a journal in its batch, the run was
    full, or (Stage 16c) the ERP's check refused it or another journal in its batch."""

    journal_id: str
    number: int
    reason: str


class PostingRun(_Described):
    """A posting run (Stage 7b): an entity's approved journals written to the Delta ledger, whole batches only."""

    run_id: str
    entity_id: str
    requested_by: str
    requested_at: str
    journal_count: int
    skipped: list[PostingSkip]  # journals left out, each with why
    status: Literal["posting", "reconciled", "failed"]
    written: int | None
    already_present: int | None
    commit_version: int | None
    result: dict[str, Any] | None
    reconciled_at: str | None
    row_version: int


class PostingRunList(_Described):
    items: list[PostingRun]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


# ---------------------------------------------------------------------------------------------- personal data (11d)


class RevealedValue(_Described):
    """A token and its clear value, as the vault keeps it in one scope."""

    token: str
    source_column: str  # the landing column it was first seen in there, as schema.table.column
    value: str


class Revealed(_Described):
    """A reveal: the values of the tokens seen in the scope, and the tokens asked for that weren't."""

    scope: str
    items: list[RevealedValue]
    missing: list[str]  # unknown in this scope, or erased


class Found(_Described):
    """A search: the tokens in the scope whose values contain the text searched for."""

    scope: str
    items: list[RevealedValue]
    limited: bool  # true when more may match than were returned


class PiiErasure(_Described):
    """An erasure: people's tokens deleted from the vault by a run of the pii_erase job."""

    run_id: str
    requested_by: str
    requested_at: str
    case_ref: str
    tokens: list[str]
    status: Literal["running", "erased", "failed"]
    deleted_rows: int | None
    failure: str | None
    settled_at: str | None
    row_version: int


class PiiErasureList(_Described):
    items: list[PiiErasure]
    next_cursor: str | None = None  # Stage 12a: send it back as ``cursor`` for the next page; None on the last


JournalSetup.model_rebuild()


def described(model: type[BaseModel], *, status: int = 200) -> dict[int | str, dict[str, Any]]:
    """A route's ``responses=``: the body it answers with, for the OpenAPI document only."""
    return {status: {"model": model}}


class WorkspaceDirectory(_Described):  # Stage 13c
    """Whether the app could read the workspace's users at its last try: without that, only dormant people are
    found, not those the workspace says are gone."""

    readable: bool | None  # None: not tried yet
    users: int | None  # how many it read
    refused: int | None  # how many it refused to mark gone at once, as more likely a misread than people leaving
    checked_at: str | None


# ---------------------------------------------------------------------------------------------- Stage 15d

ItemStatus = Literal["open", "matched", "suggested", "in_transit", "held", "voided"]
ItemSort = Literal["transaction_date", "amount_minor", "updated_at"]


def _open_and_held() -> list[ItemStatus]:
    return ["open", "held"]


class SideView(_Described):
    """One side's grid in a view: which of its items it lists, in what order, and the columns it shows (none: the
    match set's)."""

    role: Literal["a", "b", "c"]
    statuses: list[ItemStatus] = Field(default_factory=_open_and_held, max_length=6)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    from_date: date | None = None
    to_date: date | None = None
    min_amount: int | None = Field(default=None, ge=-(2**62), le=2**62)
    max_amount: int | None = Field(default=None, ge=-(2**62), le=2**62)
    reference: str | None = Field(default=None, min_length=1, max_length=200)
    sort: ItemSort = "transaction_date"
    descending: bool = False
    columns: list[WorkspaceField] = Field(default_factory=list, max_length=22)

    @model_validator(mode="after")
    def _once(self) -> Self:
        if len(set(self.statuses)) != len(self.statuses) or len(set(self.columns)) != len(self.columns):
            raise ValueError(f"side {self.role} names a status or a column twice")
        return self


class ViewSpec(_Described):
    """What a view keeps: each side's grid."""

    sides: list[SideView] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def _sides(self) -> Self:
        roles = [s.role for s in self.sides]
        if len(set(roles)) != len(roles):
            raise ValueError("a view names each side once")
        return self


class MatchingView(_Described):
    """A saved view of the matching workspace (Stage 15d): each side's filters, sort and columns, whose it is, and
    whether everyone who reads the match set's results in the entity sees it. ``etag`` goes in ``If-Match`` to change
    or remove it."""

    view_id: str
    match_set_id: str
    entity_id: str
    owner: str
    name: str
    shared: bool
    spec: ViewSpec
    created_at: str
    updated_at: str
    row_version: int
    etag: str


class MatchingViewList(_Described):
    items: list[MatchingView]


class MatchingViewRemoved(_Described):
    view_id: str
    removed: bool


class MatchingCommandBatch(_Described):
    """The commands a batch made, in its order (Stage 15d)."""

    items: list[MatchingCommand]


class MemberRef(_Described):
    """An item of a group, with its version now: what a command on the group names (Stage 15d)."""

    group_id: str
    item_id: str
    role: str
    item_version: int


class MatchingMembers(_Described):
    items: list[MemberRef]


class MatchingUpload(_Described):
    """A file uploaded to an upload data source in an entity (Stage 15e-1): what was accepted and rejected, and its
    ingest: ``received`` (waiting for another upload of the source and entity), ``ingesting``, then ``ingested``,
    ``refused`` or ``failed``."""

    upload_id: str
    source_id: str
    source_version: int
    entity_id: str
    file_name: str
    file_sha256: str
    file_bytes: int
    rows_accepted: int
    rows_rejected: int
    status: Literal["received", "ingesting", "ingested", "refused", "failed"]
    run_id: str | None
    reason: str | None
    uploaded_by: str
    uploaded_at: str
    settled_at: str | None
    row_version: int


class MatchingUploadList(_Described):
    items: list[MatchingUpload]
    next_cursor: str | None


class MatchingToReconciliation(_Described):
    """Picked items made one reconciling item (Stage 15e-3): the reconciliation as it now is, and the item."""

    reconciliation: Reconciliation
    recon_item_id: str
    items: int
    amount_minor: int


class MatchingItemLink(_Described):
    """What an item was handed on to (Stage 15e-3): a reconciling item or a journal, and whether it still holds it (a
    reconciling item still listed, a journal not cancelled)."""

    kind: Literal["reconciliation", "journal"]
    entity_id: str
    period: str | None  # a reconciling item's reconciliation
    profile_id: str | None
    ref: str  # the reconciling item's id, or the journal's
    detail: str  # the reconciling item's kind, or the journal's status
    live: bool
    created_by: str
    created_at: str


class MatchingItemLinks(_Described):
    items: list[MatchingItemLink]


class MatchingTableColumn(_Described):
    name: str
    type: str  # as the workspace names it, for example decimal(18,2)
    nullable: bool
    dsl_type: str | None  # the rule language's type; None where the rules can't read it (floating point, arrays)


class MatchingTableSummary(_Described):
    """A table already in Databricks, registered so data sources may read it (Stage 15e-2), as the list shows it: its
    name and how many columns it has."""

    table_name: str  # catalog.schema.table
    column_count: int
    registered_by: str
    registered_at: str
    refreshed_by: str | None
    refreshed_at: str | None
    row_version: int
    etag: str


class MatchingTable(MatchingTableSummary):
    """A registered table with its columns, as the workspace gave them when it was registered or last refreshed."""

    columns: list[MatchingTableColumn]


class MatchingTableList(_Described):
    items: list[MatchingTableSummary]


class MatchingTableRemoved(_Described):
    table_name: str
    removed: bool
