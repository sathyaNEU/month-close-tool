"""What the UI's routes answer (Stage 9a): described for the OpenAPI document, never applied.

The routes build their JSON by hand, so what they send stays exactly as before. These models only describe it, so the
UI's types can be generated from the OpenAPI document (``frontend/src/api``). ``tests/test_api_models.py`` checks each
described route's real answers against its model, with unknown fields refused, so a description can't drift from
what is sent.

**Money.** Every integer field named ``*_minor`` is an amount in minor units. The UI reads those fields exactly, from
the JSON text into a ``BigInt``, because a browser's ``JSON.parse`` rounds integers past 2**53 - 1.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from close_contracts.config.journal_workflow import Entity, JournalTemplate
from close_contracts.config.journaling import ChartOfAccounts, DimensionSet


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


class Person(_Described):
    user_id: str
    email: str
    display_name: str


class PersonList(_Described):
    items: list[Person]


# ---------------------------------------------------------------------------------------------- journals


JournalStatus = Literal["draft", "pending_approval", "approved", "posting", "posted", "erp_confirmed", "cancelled"]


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
    source: str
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
    etag: str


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
    allowed_actions: list[JournalAction]


class JournalList(_Described):
    items: list[JournalSummary]
    next_cursor: str | None  # pass it back as ``cursor`` for the next page; None on the last page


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


JournalSetup.model_rebuild()


def described(model: type[BaseModel], *, status: int = 200) -> dict[int | str, dict[str, Any]]:
    """A route's ``responses=``: the body it answers with, for the OpenAPI document only."""
    return {status: {"model": model}}
