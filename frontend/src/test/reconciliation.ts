// Reconciliations for the UI's tests (Stage 17b): a detail as the server answers it, and schedule lines, each with
// only what a test changes given.

import type { ReconciliationDetail, ReconDay, ReconItem, ReconSchedule, ReconScheduleLine } from "../api/types";

export function recOf(fields: Partial<ReconciliationDetail> = {}): ReconciliationDetail {
  return {
    entity_id: "US01",
    period: "2026-09",
    profile_id: "prepaid",
    profiles_id: "sample_reconciliations",
    profiles_version: 1,
    name: "Prepaid services",
    account: "1130",
    risk: "medium",
    frequency: "monthly",
    preparer: "1001",
    reviewer: "1004",
    approver: null,
    supporting_source: "schedule",
    template: "prepaid",
    currency: "USD",
    tolerance_minor: 0n,
    tolerance_bps: 0,
    auto_rule: null,
    stale_after_days: null,
    instructions: "",
    status: "open",
    gl_minor: null,
    activity_minor: null,
    gl_lines: null,
    gl_read_at: null,
    supporting_minor: 0n,
    supporting_note: null,
    supporting_run_id: null,
    prepared_by: null,
    prepared_at: null,
    reviewed_by: null,
    reviewed_at: null,
    approved_by: null,
    approved_at: null,
    certified_at: null,
    auto_evidence: null,
    generated_by: "1004",
    generated_at: "2026-10-01T09:00:00Z",
    row_version: 1,
    items_minor: 0n,
    item_count: 0,
    unexplained_minor: null,
    allowance_minor: 0n,
    allowance_from: "amount",
    within_tolerance: null,
    current: null,
    allowed_actions: ["refresh", "edit"],
    previous: null,
    period_end: "2026-09-30",
    items: [],
    ages: {},
    schedule: null,
    plans: [],
    checklist: [],
    checklist_answers: {},
    checklist_gaps: [],
    statements: {},
    statement_sha256: {},
    group_accounts: [],
    calendar_code: null,
    calendar_version: null,
    days_total: 0,
    days_open: 0,
    days: [],
    history: [],
    ...fields,
  };
}

/** Stage 17d-3: a daily reconciliation's day, open and read after it ended unless the test says otherwise; its
 * evidence as the server's free-form object. */
export function dayOf(
  fields: Partial<Omit<ReconDay, "evidence">> & { evidence?: Record<string, unknown> | null } = {},
): ReconDay {
  const { evidence = null, ...rest } = fields;
  return {
    day: "2026-09-01",
    gl_minor: 50_500n,
    gl_read_at: "2026-10-02T09:00:00Z",
    supporting_minor: null,
    supporting_note: null,
    matching_read: null,
    status: "open",
    explanation: null,
    explained_by: null,
    explained_at: null,
    certified_at: null,
    row_version: 2,
    difference_minor: null,
    reached: true,
    ...rest,
    evidence: evidence as ReconDay["evidence"],
  };
}

export function lineOf(fields: Partial<ReconScheduleLine> = {}): ReconScheduleLine {
  return {
    line_id: "00000000-0000-0000-0000-000000000001",
    kind: "prepaid",
    description: "Insurance",
    reference: "",
    amount_minor: 120_000n,
    starts: "2026-07",
    months: 12,
    expected_by: null,
    settled_in: null,
    settled_by: null,
    settled_at: null,
    carried_from: null,
    created_by: "1001",
    created_at: "2026-09-30T10:00:00Z",
    removed_by: null,
    removed_at: null,
    removed: false,
    ends: "2027-06",
    unamortized_minor: 90_000n,
    amortized_in_minor: 10_000n,
    open: null,
    overdue: false,
    ...fields,
  };
}

export function scheduleOf(kind: ReconSchedule["kind"], lines: ReconScheduleLine[], fields: Partial<ReconSchedule> = {}) {
  const live = lines.filter((line) => !line.removed);
  const schedule: ReconSchedule = {
    kind,
    lines,
    live: live.length,
    balance_minor:
      kind === "prepaid"
        ? live.reduce((total, line) => total + (line.unamortized_minor ?? 0n), 0n)
        : -live.filter((line) => line.open === true).reduce((total, line) => total + line.amount_minor, 0n),
    amortized_in_minor: kind === "prepaid" ? live.reduce((total, line) => total + (line.amortized_in_minor ?? 0n), 0n) : null,
    open: live.filter((line) => line.open === true).length,
    overdue: live.filter((line) => line.overdue).length,
    ...fields,
  };
  return schedule;
}

export function itemOf(fields: Partial<ReconItem> = {}): ReconItem {
  return {
    item_id: "00000000-0000-0000-0000-0000000000a1",
    kind: "timing",
    description: "A deposit in transit",
    reference: "",
    amount_minor: 1_000n,
    arose_on: "2026-09-29",
    expected_clear_on: "2026-10-02",
    journal_id: null,
    carried_from: null,
    created_by: "1001",
    created_at: "2026-09-30T10:00:00Z",
    removed_by: null,
    removed_at: null,
    age_days: 1,
    age_bucket: "0-30",
    removed: false,
    ...fields,
  };
}
