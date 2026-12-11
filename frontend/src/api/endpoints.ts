// The API calls the UI makes (Stage 9a), typed from the OpenAPI document.
import { request, type Answer } from "./client";
import type {
  AccessReview,
  AccessReviewSummary,
  Assignment,
  Attachment,
  AuditEventList,
  Balances,
  BatchedCommand,
  Batch,
  BatchList,
  BatchStatus,
  ChainVerification,
  Checklist,
  CloseTask,
  CloseTaskDetail,
  CommandBody,
  ConfigVersion,
  ConfigVersionSummary,
  ConfigurationBundle,
  ConfigurationImport,
  Delegation,
  ErpExtract,
  ErpPostingList,
  ErpTieOut,
  Flux,
  Found,
  GeneratedReconciliations,
  GroupAssignment,
  HistoryEntry,
  ItemAdded,
  LineAdded,
  PlanSet,
  ReconActionPlanPage,
  Journal,
  JournalComment,
  JournalCommentList,
  JournalCount,
  JournalDraft,
  JournalExtract,
  JournalExtractDetail,
  JournalExtractList,
  JournalExtractWaiting,
  JournalImport,
  JournalImportRecord,
  JournalLink,
  JournalLinkList,
  JournalList,
  JournalRuleRun,
  JournalRuleRunList,
  JournalRuleSummary,
  JournalSetup,
  JournalingRun,
  LedgerLines,
  MatchSetLibrary,
  MatchingCatalog,
  JournalingCatalog,
  JournalingSetup,
  MatchingCommand,
  MatchingCommandBatch,
  MatchingCommandList,
  MatchingComment,
  MatchingCommentList,
  MatchingException,
  MatchingExceptionList,
  MatchingGroupDetail,
  MatchingGroupPage,
  MatchingItemHistory,
  MatchingItemPage,
  MatchingMembers,
  MatchingRun,
  MatchingRunList,
  MatchingItemLinks,
  MatchingSection,
  MatchingTable,
  MatchingTableList,
  MatchingTableRemoved,
  MatchingTableSummary,
  MatchingToReconciliation,
  MatchingUpload,
  MatchingUploadList,
  MatchingView,
  MatchingViewList,
  Notification,
  Page,
  Period,
  Person,
  PiiErasure,
  PostingRun,
  PostingTieOut,
  Reconciliation,
  ReconciliationDetail,
  ReconMatchingItemPage,
  ReconciliationPage,
  ReconciliationSummary,
  RecurringSchedule,
  RefreshedReconciliations,
  Revealed,
  RoleInfo,
  RollForward,
  SupportingRun,
  SupportingRunList,
  ToJournalBody,
  ToReconciliationBody,
  UserRoles,
  ViewSpec,
  WhoAmI,
  WorkspaceDirectory,
} from "./types";

export interface JournalQuery {
  entity_id?: string | undefined;
  status?: string | undefined;
  period?: string | undefined;
  mine?: boolean | undefined;
  awaiting?: "me" | undefined;
  source?: "manual" | "import" | "recurring" | "reversal" | "matching" | "rule" | undefined;
  import_id?: string | undefined;
  rule_id?: string | undefined; // Stage 16b-3: the journals a journal rule made
  batch_id?: string | undefined;
  unbatched?: boolean | undefined;
  limit?: number | undefined;
  cursor?: string | undefined;
}

export type Verb = "submit" | "approve" | "reject" | "recall" | "cancel";

const J = "/api/v1/journals";
const RC = "/api/v1/reconciliations"; // Stage 8c

async function data<T>(answer: Promise<Answer<T>>): Promise<T> {
  return (await answer).data;
}

/** Which of a match set's items to list (Stage 15b): every condition given must hold; amounts in minor units. */
export interface MatchingItemQuery {
  entity_id: string;
  status?: readonly string[];
  role?: string;
  currency?: string;
  from_date?: string;
  to_date?: string;
  min_amount?: number;
  max_amount?: number;
  reference?: string;
  sort?: "transaction_date" | "amount_minor" | "updated_at";
  descending?: boolean;
  page_size?: number;
  cursor?: string;
}

export interface MatchingGroupQuery {
  entity_id: string;
  status?: readonly string[];
  page_size?: number;
  cursor?: string;
}

/** Which commands to list (Stage 15b-2): in the caller's entities, newest first. */
export interface MatchingCommandQuery {
  entity_id?: string;
  match_set_id?: string;
  status?: readonly string[];
  mine?: boolean;
  limit?: number;
  cursor?: string;
}

export type CommandVerb = "approve" | "decline" | "cancel";

/** Which exceptions to list (Stage 15b-3): in the caller's entities, the oldest item first. */
export interface MatchingExceptionQuery {
  entity_id?: string;
  match_set_id?: string;
  status?: readonly string[];
  owner?: string; // a person, or "me"
  unassigned?: boolean;
  limit?: number;
  cursor?: string;
}

export type ExceptionVerb = "assign" | "investigate" | "resolve" | "reopen";

/** A comment's target: an item or a group of the results. */
export type CommentOn = { item_id: string } | { group_id: string };

/** A view of the matching workspace (Stage 15d): its name, whether it is shared, and what it keeps. */
export interface ViewChange {
  name: string;
  shared: boolean;
  spec: ViewSpec;
}

export interface NewView extends ViewChange {
  entity_id: string;
}

export const api = {
  whoami: (signal?: AbortSignal) => data(request<WhoAmI>("/api/v1/whoami", { signal })),
  people: (ids: string[], signal?: AbortSignal) =>
    data(request<{ items: Person[] }>("/api/v1/people", { query: { ids: ids.join(",") }, signal })),
  periods: (entityId?: string, cursor?: string, signal?: AbortSignal) =>
    data(request<Page<Period>>("/api/v1/periods", { query: { entity_id: entityId, cursor }, signal })),
  notifications: (signal?: AbortSignal) =>
    data(request<Page<Notification>>("/api/v1/notifications", { signal })),
  // Stage 12a: how many journals a list's filters select, without loading them.
  journalCount: (query: Pick<JournalQuery, "entity_id" | "status" | "period" | "mine" | "awaiting">, signal?: AbortSignal) =>
    data(request<JournalCount>("/api/v1/journal-counts", { query: { ...query }, signal })),
  journals: (query: JournalQuery, signal?: AbortSignal) =>
    data(request<JournalList>(J, { query: { ...query }, signal })),
  journal: (id: string, signal?: AbortSignal) => data(request<Journal>(`${J}/${id}`, { signal })),
  history: (id: string, signal?: AbortSignal) =>
    data(request<{ items: HistoryEntry[] }>(`${J}/${id}/history`, { signal })),
  attachments: (id: string, signal?: AbortSignal) =>
    data(request<{ items: Attachment[] }>(`${J}/${id}/attachments`, { signal })),
  setup: (entityId: string, signal?: AbortSignal) =>
    data(request<JournalSetup>("/api/v1/journal-setup", { query: { entity_id: entityId }, signal })),
  checklist: (entityId: string, period: string, signal?: AbortSignal) =>
    data(request<Checklist>("/api/v1/close/checklists", { query: { entity_id: entityId, period }, signal })),
  period: (entityId: string, period: string, signal?: AbortSignal) =>
    request<Period>(`/api/v1/periods/${entityId}/${period}`, { signal }),
  movePeriod: (entityId: string, period: string, verb: PeriodVerb, etag: string, key: string, reason?: string) =>
    data(
      request<Period>(`/api/v1/periods/${entityId}/${period}:${verb}`, {
        method: "POST",
        ifMatch: etag,
        idempotencyKey: key,
        ...(reason === undefined ? {} : { body: { reason } }),
      }),
    ),
  openPeriod: (entityId: string, period: string, key: string) =>
    data(request<Period>("/api/v1/periods", { method: "POST", body: { entity_id: entityId, period }, idempotencyKey: key })),
  generateChecklist: (entityId: string, period: string, key: string) =>
    data(
      request<Checklist>("/api/v1/close/checklists", {
        method: "POST",
        body: { entity_id: entityId, period },
        idempotencyKey: key,
      }),
    ),
  task: (entityId: string, period: string, taskId: string, signal?: AbortSignal) =>
    data(request<CloseTaskDetail>(`/api/v1/close/tasks/${entityId}/${period}/${taskId}`, { signal })),
  moveTask: (entityId: string, period: string, taskId: string, verb: TaskVerb, key: string, body?: object) =>
    data(
      request<CloseTask>(`/api/v1/close/tasks/${entityId}/${period}/${taskId}:${verb}`, {
        method: "POST",
        idempotencyKey: key,
        ...(body === undefined ? {} : { body }),
      }),
    ),
  // Stage 8c: account reconciliations.
  reconciliations: (query: ReconciliationQuery, signal?: AbortSignal) =>
    data(request<ReconciliationPage>(RC, { query: { ...query }, signal })),
  reconciliationSummary: (entityId: string, period: string, signal?: AbortSignal) =>
    data(request<ReconciliationSummary>(`${RC}/summary`, { query: { entity_id: entityId, period }, signal })),
  reconciliation: (entityId: string, period: string, profileId: string, signal?: AbortSignal) =>
    data(request<ReconciliationDetail>(`${RC}/${entityId}/${period}/${profileId}`, { signal })),
  // Stage 15e-3: the items of a match set a reconciliation's supporting balance counted, at the version it read.
  reconciliationMatchingItems: (
    key: { entityId: string; period: string; profileId: string },
    section: MatchingSection,
    cursor?: string,
    signal?: AbortSignal,
  ) =>
    data(
      request<ReconMatchingItemPage>(`${RC}/${key.entityId}/${key.period}/${key.profileId}/matching-items`, {
        query: { section, cursor },
        signal,
      }),
    ),
  generateReconciliations: (entityId: string, period: string, key: string) =>
    data(
      request<GeneratedReconciliations>(RC, { method: "POST", body: { entity_id: entityId, period }, idempotencyKey: key }),
    ),
  refreshReconciliations: (entityId: string, period: string, key: string) =>
    data(
      request<RefreshedReconciliations>(`${RC}:refresh`, {
        method: "POST",
        body: { entity_id: entityId, period },
        idempotencyKey: key,
      }),
    ),
  moveReconciliation: (entityId: string, period: string, profileId: string, verb: ReconVerb, key: string, body?: object) =>
    data(
      request<Reconciliation>(`${RC}/${entityId}/${period}/${profileId}:${verb}`, {
        method: "POST",
        idempotencyKey: key,
        ...(body === undefined ? {} : { body }),
      }),
    ),
  addReconItem: (entityId: string, period: string, profileId: string, item: NewReconItem, key: string) =>
    data(
      request<ItemAdded>(`${RC}/${entityId}/${period}/${profileId}/items`, {
        method: "POST",
        body: item,
        idempotencyKey: key,
      }),
    ),
  moveReconItem: (entityId: string, period: string, profileId: string, itemId: string, verb: "remove" | "link",
    key: string, body?: object) =>
    data(
      request<Reconciliation>(`${RC}/${entityId}/${period}/${profileId}/items/${itemId}:${verb}`, {
        method: "POST",
        idempotencyKey: key,
        ...(body === undefined ? {} : { body }),
      }),
    ),
  // Stage 17b: a prepaid or accrual reconciliation's schedule
  addScheduleLine: (entityId: string, period: string, profileId: string, line: NewScheduleLine, key: string) =>
    data(
      request<LineAdded>(`${RC}/${entityId}/${period}/${profileId}/schedule`, {
        method: "POST",
        body: line,
        idempotencyKey: key,
      }),
    ),
  moveScheduleLine: (entityId: string, period: string, profileId: string, lineId: string, verb: "remove" | "settle",
    key: string, body?: object) =>
    data(
      request<Reconciliation>(`${RC}/${entityId}/${period}/${profileId}/schedule/${lineId}:${verb}`, {
        method: "POST",
        idempotencyKey: key,
        ...(body === undefined ? {} : { body }),
      }),
    ),
  // Stage 17c-2: a reconciliation's checklist answered
  answerChecklist: (entityId: string, period: string, profileId: string, answers: ChecklistAnswer[], key: string) =>
    data(
      request<Reconciliation>(`${RC}/${entityId}/${period}/${profileId}:answer`, {
        method: "POST",
        body: { answers },
        idempotencyKey: key,
      }),
    ),
  // Stage 17d-3: a daily reconciliation's day explained by its preparer
  explainDay: (entityId: string, period: string, profileId: string, day: string, body: DayExplanation, key: string) =>
    data(
      request<Reconciliation>(`${RC}/${entityId}/${period}/${profileId}/days/${day}:explain`, {
        method: "POST",
        body,
        idempotencyKey: key,
      }),
    ),
  // Stage 17c-1: required adjustments' action plans
  setActionPlan: (entityId: string, period: string, profileId: string, itemId: string, plan: NewActionPlan,
    key: string) =>
    data(
      request<PlanSet>(`${RC}/${entityId}/${period}/${profileId}/items/${itemId}/plan`, {
        method: "POST",
        body: plan,
        idempotencyKey: key,
      }),
    ),
  completeActionPlan: (entityId: string, period: string, profileId: string, planId: string, note: string, key: string) =>
    data(
      request<Reconciliation>(`${RC}/${entityId}/${period}/${profileId}/plans/${planId}:done`, {
        method: "POST",
        body: { note },
        idempotencyKey: key,
      }),
    ),
  actionPlans: (query: ActionPlanQuery, signal?: AbortSignal) =>
    data(request<ReconActionPlanPage>(`${RC}/action-plans`, { query: { ...query }, signal })),
  // Stage 15: matching runs, of one match set or of every one, and what the builders offer.
  matchingRuns: (query: { entity_id: string; match_set_id?: string; cursor?: string }, signal?: AbortSignal) =>
    data(request<MatchingRunList>("/api/v1/matching/runs", { query, signal })),
  matchingRun: (runId: string, signal?: AbortSignal) =>
    data(request<MatchingRun>(`/api/v1/matching/runs/${encodeURIComponent(runId)}`, { signal })),
  startMatchingRun: (matchSetId: string, entityId: string, key: string) =>
    data(
      request<MatchingRun>("/api/v1/matching/runs", {
        method: "POST",
        body: { match_set_id: matchSetId, entity_id: entityId },
        idempotencyKey: key,
      }),
    ),
  matchingCatalog: (signal?: AbortSignal) => data(request<MatchingCatalog>("/api/v1/matching/catalog", { signal })),
  // Stage 16e: what the journaling builders offer, and the live definitions, chart and dimensions they pick from.
  journalingCatalog: (signal?: AbortSignal) => data(request<JournalingCatalog>("/api/v1/journaling/catalog", { signal })),
  journalingSetup: (signal?: AbortSignal) => data(request<JournalingSetup>("/api/v1/journaling/setup", { signal })),
  // Stage 15e-3: picked items handed on to a reconciliation or a draft journal, and what an item was handed on to.
  matchingToReconciliation: (matchSetId: string, body: ToReconciliationBody, key: string) =>
    data(
      request<MatchingToReconciliation>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/to-reconciliation`, {
        method: "POST",
        body,
        idempotencyKey: key,
      }),
    ),
  matchingToJournal: (matchSetId: string, body: ToJournalBody, key: string) =>
    data(
      request<Journal>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/to-journal`, {
        method: "POST",
        body,
        idempotencyKey: key,
      }),
    ),
  matchingItemLinks: (matchSetId: string, itemId: string, entityId: string, signal?: AbortSignal) =>
    data(
      request<MatchingItemLinks>(
        `/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/items/${encodeURIComponent(itemId)}/links`,
        { query: { entity_id: entityId }, signal },
      ),
    ),
  // Stage 15e-2: tables already in Databricks, registered so data sources may read them.
  matchingTables: (signal?: AbortSignal) => data(request<MatchingTableList>("/api/v1/matching/tables", { signal })),
  matchingTable: (tableName: string, signal?: AbortSignal) =>
    data(request<MatchingTable>(`/api/v1/matching/tables/${encodeURIComponent(tableName)}`, { signal })),
  registerMatchingTable: (tableName: string, key: string) =>
    data(
      request<MatchingTable>("/api/v1/matching/tables", {
        method: "POST",
        body: { table_name: tableName },
        idempotencyKey: key,
      }),
    ),
  refreshMatchingTable: (table: MatchingTableSummary, key: string) =>
    data(
      request<MatchingTable>(`/api/v1/matching/tables/${encodeURIComponent(table.table_name)}:refresh`, {
        method: "POST",
        idempotencyKey: key,
        ifMatch: table.etag,
      }),
    ),
  removeMatchingTable: (table: MatchingTableSummary, key: string) =>
    data(
      request<MatchingTableRemoved>(`/api/v1/matching/tables/${encodeURIComponent(table.table_name)}:remove`, {
        method: "POST",
        idempotencyKey: key,
        ifMatch: table.etag,
      }),
    ),
  // Stage 15e-1: the files uploaded to an upload data source, the newest first.
  matchingUploads: (query: { entity_id: string; data_source_id: string; cursor?: string }, signal?: AbortSignal) =>
    data(request<MatchingUploadList>("/api/v1/matching/uploads", { query, signal })),
  matchSets: (signal?: AbortSignal) => data(request<MatchSetLibrary>("/api/v1/matching/sets", { signal })),
  // Stage 15b: a match set's results in an entity.
  matchingItems: (matchSetId: string, query: MatchingItemQuery, signal?: AbortSignal) =>
    data(request<MatchingItemPage>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/items`, { query: { ...query }, signal })),
  matchingGroups: (matchSetId: string, query: MatchingGroupQuery, signal?: AbortSignal) =>
    data(request<MatchingGroupPage>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/groups`, { query: { ...query }, signal })),
  matchingGroup: (matchSetId: string, groupId: string, entityId: string, signal?: AbortSignal) =>
    data(
      request<MatchingGroupDetail>(
        `/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/groups/${encodeURIComponent(groupId)}`,
        { query: { entity_id: entityId }, signal },
      ),
    ),
  matchingItemHistory: (matchSetId: string, itemId: string, entityId: string, signal?: AbortSignal) =>
    data(
      request<MatchingItemHistory>(
        `/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/items/${encodeURIComponent(itemId)}/history`,
        { query: { entity_id: entityId }, signal },
      ),
    ),
  // Stage 15b-2: people's commands on a match set's results, and a second person's decision.
  matchingCommands: (query: MatchingCommandQuery, signal?: AbortSignal) =>
    data(request<MatchingCommandList>("/api/v1/matching/commands", { query: { ...query }, signal })),
  createMatchingCommand: (matchSetId: string, body: CommandBody, key: string) =>
    data(
      request<MatchingCommand>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/commands`, {
        method: "POST",
        body,
        idempotencyKey: key,
      }),
    ),
  decideMatchingCommand: (commandId: string, verb: CommandVerb, comment: string, key: string) =>
    data(
      request<MatchingCommand>(`/api/v1/matching/commands/${encodeURIComponent(commandId)}:${verb}`, {
        method: "POST",
        ...(verb === "cancel" ? {} : { body: { comment } }),
        idempotencyKey: key,
      }),
    ),
  // Stage 15b-3: comments on items and groups, and exceptions.
  matchingComments: (matchSetId: string, entityId: string, on: CommentOn, signal?: AbortSignal) =>
    data(
      request<MatchingCommentList>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/comments`, {
        query: { entity_id: entityId, ...on },
        signal,
      }),
    ),
  addMatchingComment: (matchSetId: string, entityId: string, on: CommentOn, body: string, key: string) =>
    data(
      request<MatchingComment>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/comments`, {
        method: "POST",
        body: { entity_id: entityId, ...on, body },
        idempotencyKey: key,
      }),
    ),
  matchingExceptions: (query: MatchingExceptionQuery, signal?: AbortSignal) =>
    data(request<MatchingExceptionList>("/api/v1/matching/exceptions", { query: { ...query }, signal })),
  moveMatchingException: (exceptionId: string, verb: ExceptionVerb, body: Record<string, string> | null, key: string) =>
    data(
      request<MatchingException>(`/api/v1/matching/exceptions/${encodeURIComponent(exceptionId)}:${verb}`, {
        method: "POST",
        ...(body === null ? {} : { body }),
        idempotencyKey: key,
      }),
    ),
  // Stage 15d: commands in bulk, the members of the groups they act on, and the workspace's saved views.
  matchingMembers: (matchSetId: string, entityId: string, groupIds: readonly string[], signal?: AbortSignal) =>
    data(
      request<MatchingMembers>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/members`, {
        query: { entity_id: entityId, group_id: groupIds },
        signal,
      }),
    ),
  createMatchingCommands: (matchSetId: string, entityId: string, commands: BatchedCommand[], key: string) =>
    data(
      request<MatchingCommandBatch>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/commands:batch`, {
        method: "POST",
        body: { entity_id: entityId, commands },
        idempotencyKey: key,
      }),
    ),
  matchingViews: (matchSetId: string, entityId: string, signal?: AbortSignal) =>
    data(
      request<MatchingViewList>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/views`, {
        query: { entity_id: entityId },
        signal,
      }),
    ),
  saveMatchingView: (matchSetId: string, view: NewView, key: string) =>
    data(
      request<MatchingView>(`/api/v1/matching/sets/${encodeURIComponent(matchSetId)}/views`, {
        method: "POST",
        body: view,
        idempotencyKey: key,
      }),
    ),
  changeMatchingView: (view: MatchingView, change: ViewChange) =>
    data(
      request<MatchingView>(`/api/v1/matching/views/${encodeURIComponent(view.view_id)}`, {
        method: "PUT",
        body: change,
        ifMatch: view.etag,
      }),
    ),
  removeMatchingView: (view: MatchingView, key: string) =>
    data(
      request<{ view_id: string; removed: boolean }>(`/api/v1/matching/views/${encodeURIComponent(view.view_id)}:remove`, {
        method: "POST",
        idempotencyKey: key,
        ifMatch: view.etag,
      }),
    ),
  // Stage 8c-2: supporting-balances runs.
  supportingRuns: (entityId: string, cursor?: string, signal?: AbortSignal) =>
    data(request<SupportingRunList>("/api/v1/supporting/runs", { query: { entity_id: entityId, cursor }, signal })),
  startSupportingRun: (entityId: string, key: string) =>
    data(
      request<SupportingRun>("/api/v1/supporting/runs", {
        method: "POST",
        body: { entity_id: entityId },
        idempotencyKey: key,
      }),
    ),
  flux: (entityId: string, period: string, signal?: AbortSignal) =>
    data(request<Flux>("/api/v1/flux", { query: { entity_id: entityId, period }, signal })),
  explainFlux: (entityId: string, period: string, account: string, explanation: string, key: string) =>
    request<unknown>("/api/v1/flux/explanations", {
      method: "POST",
      body: { entity_id: entityId, period, account, explanation },
      idempotencyKey: key,
    }),
  reviewFlux: (entityId: string, period: string, key: string) =>
    request<unknown>("/api/v1/flux/reviews", { method: "POST", body: { entity_id: entityId, period }, idempotencyKey: key }),
  balances: (entityId: string, period: string, signal?: AbortSignal) =>
    data(request<Balances>("/api/v1/gl/balances", { query: { entity_id: entityId, period }, signal })),
  rollForward: (entityId: string, from: string, to: string, signal?: AbortSignal) =>
    data(request<RollForward>("/api/v1/gl/roll-forward", { query: { entity_id: entityId, from, to }, signal })),
  ledgerLines: (query: { entity_id: string; period?: string; account?: string; cursor?: string }, signal?: AbortSignal) =>
    data(request<LedgerLines>("/api/v1/gl/lines", { query: { ...query, page_size: 100 }, signal })),

  erpTieOut: (entityId: string, period: string, signal?: AbortSignal) =>
    data(request<ErpTieOut>("/api/v1/gl/erp-tie-out", { query: { entity_id: entityId, period }, signal })),
  erpExtracts: (entityId: string, period: string, signal?: AbortSignal) =>
    data(request<{ items: ErpExtract[] }>("/api/v1/erp/trial-balances", { query: { entity_id: entityId, period }, signal })),
  postingTieOut: (entityId: string, signal?: AbortSignal) =>
    data(request<PostingTieOut>("/api/v1/posting/tie-out", { query: { entity_id: entityId }, signal })),
  recurringSchedule: (entityId: string, signal?: AbortSignal) =>
    data(request<RecurringSchedule>("/api/v1/recurring-schedule", { query: { entity_id: entityId }, signal })),
  // Stage 16b: an entity's active journal rules, a rule's runs, one run, and a run queued for a period.
  journalRuleSummary: (entityId: string, signal?: AbortSignal) =>
    data(request<JournalRuleSummary>("/api/v1/journal-rule-summary", { query: { entity_id: entityId }, signal })),
  journalRuleRuns: (ruleId: string, query: { entity_id: string; cursor?: string }, signal?: AbortSignal) =>
    data(request<JournalRuleRunList>(`/api/v1/journal-rules/${encodeURIComponent(ruleId)}/runs`, { query, signal })),
  journalRuleRun: (runId: string, signal?: AbortSignal) =>
    data(request<JournalRuleRun>(`/api/v1/journal-rule-runs/${encodeURIComponent(runId)}`, { signal })),
  queueJournalRuleRun: (ruleId: string, body: { entity_id: string; period: string }, key: string) =>
    data(
      request<JournalRuleRun>(`/api/v1/journal-rules/${encodeURIComponent(ruleId)}/runs`, {
        method: "POST",
        body,
        idempotencyKey: key,
      }),
    ),
  journalImport: (id: string, signal?: AbortSignal) =>
    data(request<JournalImportRecord>(`/api/v1/journal-imports/${id}`, { signal })),

  createJournal: (draft: JournalDraft, idempotencyKey: string) =>
    data(request<Journal>(J, { method: "POST", body: draft, idempotencyKey })),
  editJournal: (id: string, etag: string, draft: JournalDraft) =>
    data(request<Journal>(`${J}/${id}`, { method: "PUT", body: draft, ifMatch: etag })),
  move: (id: string, verb: Verb, etag: string, idempotencyKey: string, reason?: string) =>
    data(
      request<Journal>(`${J}/${id}:${verb}`, {
        method: "POST",
        ifMatch: etag,
        idempotencyKey,
        ...(reason === undefined ? {} : { body: { reason } }),
      }),
    ),
  reverse: (id: string, idempotencyKey: string) =>
    data(request<Journal>(`${J}/${id}:reverse`, { method: "POST", idempotencyKey })),
  attach: (id: string, file: { file_name: string; content_type: string; content_base64: string }, key: string) =>
    data(request<Attachment>(`${J}/${id}/attachments`, { method: "POST", body: file, idempotencyKey: key })),
  removeAttachment: (id: string, attachmentId: string, key: string) =>
    data(request<Attachment>(`${J}/${id}/attachments/${attachmentId}:remove`, { method: "POST", idempotencyKey: key })),
  // Stage 16d-1: comments from anyone who may read it; links its preparer adds to a draft
  comments: (id: string, signal?: AbortSignal) => data(request<JournalCommentList>(`${J}/${id}/comments`, { signal })),
  comment: (id: string, body: string, key: string) =>
    data(request<JournalComment>(`${J}/${id}/comments`, { method: "POST", body: { body }, idempotencyKey: key })),
  links: (id: string, signal?: AbortSignal) => data(request<JournalLinkList>(`${J}/${id}/links`, { signal })),
  addLink: (id: string, link: { url: string; label: string }, key: string) =>
    data(request<JournalLink>(`${J}/${id}/links`, { method: "POST", body: link, idempotencyKey: key })),
  removeLink: (id: string, linkId: string, key: string) =>
    data(request<JournalLink>(`${J}/${id}/links/${linkId}:remove`, { method: "POST", idempotencyKey: key })),
};

// ---------------------------------------------------------------------------------------------- batches (9b)

const B = "/api/v1/journal-batches";
export type BatchVerb = "submit" | "approve" | "reject" | "recall" | "cancel";

export const batchApi = {
  list: (query: { entity_id?: string; status?: BatchStatus; cursor?: string }, signal?: AbortSignal) =>
    data(request<BatchList>(B, { query: { ...query, limit: 50 }, signal })),
  get: (id: string, signal?: AbortSignal) => data(request<Batch>(`${B}/${id}`, { signal })),
  create: (entityId: string, description: string, key: string) =>
    data(request<Batch>(B, { method: "POST", body: { entity_id: entityId, description }, idempotencyKey: key })),
  add: (batch: Batch, journalId: string, key: string) =>
    data(
      request<Batch>(`${B}/${batch.batch_id}/journals`, {
        method: "POST",
        body: { journal_id: journalId },
        ifMatch: batch.etag,
        idempotencyKey: key,
      }),
    ),
  remove: (batch: Batch, journalId: string, key: string) =>
    data(
      request<Batch>(`${B}/${batch.batch_id}/journals/${journalId}:remove`, {
        method: "POST",
        ifMatch: batch.etag,
        idempotencyKey: key,
      }),
    ),
  move: (batch: Batch, verb: BatchVerb, key: string, reason?: string) =>
    data(
      request<Batch>(`${B}/${batch.batch_id}:${verb}`, {
        method: "POST",
        ifMatch: batch.etag,
        idempotencyKey: key,
        ...(reason === undefined ? {} : { body: { reason } }),
      }),
    ),
};

// ---------------------------------------------------------------------------------------------- governance (9c)

export type ConfigVerb = "submit" | "approve" | "reject" | "activate" | "retire";

export const governanceApi = {
  configs: (resource: string, signal?: AbortSignal) =>
    data(request<{ items: ConfigVersionSummary[] }>(`/api/v1/${resource}`, { signal })),
  versions: (resource: string, configId: string, signal?: AbortSignal) =>
    data(request<{ items: ConfigVersionSummary[] }>(`/api/v1/${resource}/${configId}/versions`, { signal })),
  version: (resource: string, configId: string, version: number, signal?: AbortSignal) =>
    data(request<ConfigVersion>(`/api/v1/${resource}/${configId}/versions/${String(version)}`, { signal })),
  /** A new configuration (configId undefined) or its next version: a draft. */
  draft: (resource: string, configId: string | undefined, body: { effective_from: string; spec: unknown }, key: string) =>
    data(
      request<ConfigVersion>(configId === undefined ? `/api/v1/${resource}` : `/api/v1/${resource}/${configId}/versions`, {
        method: "POST",
        body,
        idempotencyKey: key,
      }),
    ),
  edit: (resource: string, v: ConfigVersion, body: { effective_from: string; spec: unknown }) =>
    data(
      request<ConfigVersion>(`/api/v1/${resource}/${v.config_id}/versions/${String(v.version)}`, {
        method: "PUT",
        body,
        ifMatch: v.etag,
      }),
    ),
  move: (resource: string, v: ConfigVersion, verb: ConfigVerb, key: string, body?: object) =>
    data(
      request<ConfigVersion>(`/api/v1/${resource}/${v.config_id}/versions/${String(v.version)}:${verb}`, {
        method: "POST",
        ifMatch: v.etag,
        idempotencyKey: key,
        ...(body === undefined ? {} : { body }),
      }),
    ),
  /** Stage 16a: the active versions of the kinds named, as a bundle another install imports. */
  exportConfiguration: (kinds: readonly string[]) =>
    data(request<ConfigurationBundle>("/api/v1/configuration/export", { query: { kind: kinds } })),
  /** Stage 16a: a bundle's items made drafts here, or, as a dry run, what an import would make. */
  importConfiguration: (bundle: unknown, dryRun: boolean, key: string) =>
    data(
      request<ConfigurationImport>("/api/v1/configuration/import", {
        method: "POST",
        body: { bundle, dry_run: dryRun },
        idempotencyKey: key,
      }),
    ),
  roles: (signal?: AbortSignal) => data(request<{ items: RoleInfo[] }>("/api/v1/roles", { signal })),
  users: (query: { q?: string | undefined; cursor?: string | undefined }, signal?: AbortSignal) =>
    data(request<Page<UserRoles>>("/api/v1/users", { query: { ...query }, signal })),
  assignments: (
    query: { user_id?: string | undefined; q?: string | undefined; limit?: number; cursor?: string | undefined },
    signal?: AbortSignal,
  ) => data(request<Page<Assignment>>("/api/v1/role-assignments", { query: { ...query }, signal })),
  grant: (body: { user_id: string; role: string; scope: string }, key: string) =>
    data(request<Assignment>("/api/v1/role-assignments", { method: "POST", body, idempotencyKey: key })),
  revoke: (assignmentId: string, key: string) =>
    data(request<Assignment>(`/api/v1/role-assignments/${assignmentId}:revoke`, { method: "POST", idempotencyKey: key })),
  accessReviews: (signal?: AbortSignal) =>
    data(request<{ items: AccessReviewSummary[] }>("/api/v1/access-reviews", { signal })),
  accessReview: (reviewId: string, query: { undecided?: boolean | undefined; cursor?: string | undefined }, signal?: AbortSignal) =>
    data(request<AccessReview>(`/api/v1/access-reviews/${reviewId}`, { query: { ...query }, signal })),
  openReview: (body: { scopes: string[]; due_on: string }, key: string) =>
    data(request<AccessReview>("/api/v1/access-reviews", { method: "POST", body, idempotencyKey: key })),
  // Stage 13c: whether the app could read the workspace's users at its last try.
  workspaceDirectory: (signal?: AbortSignal) =>
    data(request<WorkspaceDirectory>("/api/v1/workspace-directory", { signal })),
  // Stage 13a: roles granted to groups, and their items in a review.
  groupAssignments: (query: { q?: string | undefined; cursor?: string | undefined }, signal?: AbortSignal) =>
    data(request<Page<GroupAssignment>>("/api/v1/group-role-assignments", { query: { ...query }, signal })),
  grantGroup: (body: { group: string; role: string; scope: string }, key: string) =>
    data(request<GroupAssignment>("/api/v1/group-role-assignments", { method: "POST", body, idempotencyKey: key })),
  revokeGroup: (assignmentId: string, key: string) =>
    data(
      request<GroupAssignment>(`/api/v1/group-role-assignments/${assignmentId}:revoke`, {
        method: "POST",
        idempotencyKey: key,
      }),
    ),
  decideGroupItem: (reviewId: string, assignmentId: string, body: { decision: string; reason?: string }, key: string) =>
    data(
      request<AccessReview>(`/api/v1/access-reviews/${reviewId}/group-items/${assignmentId}:decide`, {
        method: "POST",
        body,
        idempotencyKey: key,
      }),
    ),
  decideReview: (reviewId: string, assignmentId: string, body: { decision: string; reason?: string }, key: string) =>
    data(
      request<AccessReview>(`/api/v1/access-reviews/${reviewId}/items/${assignmentId}:decide`, {
        method: "POST",
        body,
        idempotencyKey: key,
      }),
    ),
  closeReview: (reviewId: string, key: string) =>
    data(request<AccessReview>(`/api/v1/access-reviews/${reviewId}:close`, { method: "POST", idempotencyKey: key })),
  // Stage 11d: personal data. A reveal or a search changes nothing and is never cached.
  reveal: (body: { scope: string; tokens: string[]; case: string }) =>
    data(request<Revealed>("/api/v1/personal-data/reveal", { method: "POST", body })),
  searchPersonal: (body: { scope: string; value: string; case: string }) =>
    data(request<Found>("/api/v1/personal-data/search", { method: "POST", body })),
  erasures: (cursor?: string, signal?: AbortSignal) =>
    data(request<Page<PiiErasure>>("/api/v1/personal-data/erasures", { query: { cursor }, signal })),
  erase: (body: { tokens: string[]; case: string }, key: string) =>
    data(request<PiiErasure>("/api/v1/personal-data/erasures", { method: "POST", body, idempotencyKey: key })),
  searchPeople: (q: string, signal?: AbortSignal) =>
    data(request<{ items: Person[] }>("/api/v1/people", { query: { q }, signal })),
  delegations: (cursor?: string, signal?: AbortSignal) =>
    data(request<Page<Delegation>>("/api/v1/delegations", { query: { cursor }, signal })),
  delegate: (body: { delegate: string; entity_ids: string[]; starts_on: string; ends_on: string }, key: string) =>
    data(request<Delegation>("/api/v1/delegations", { method: "POST", body, idempotencyKey: key })),
  undelegate: (delegationId: string, key: string) =>
    data(request<Delegation>(`/api/v1/delegations/${delegationId}:revoke`, { method: "POST", idempotencyKey: key })),
  auditEvents: (query: { before?: number; action?: string; actor?: string }, signal?: AbortSignal) =>
    data(request<AuditEventList>("/api/v1/audit-events", { query: { ...query, limit: 100 }, signal })),
  verifySlice: (after: number, prev: string | undefined, signal?: AbortSignal) =>
    data(
      request<ChainVerification>("/api/v1/audit-chain/verification", {
        query: { after, ...(prev === undefined ? {} : { prev }) },
        signal,
      }),
    ),
  journalingRuns: (entityId: string, cursor?: string, signal?: AbortSignal) =>
    data(request<Page<JournalingRun>>("/api/v1/journaling/runs", { query: { entity_id: entityId, cursor }, signal })),
  postingRuns: (entityId: string, cursor?: string, signal?: AbortSignal) =>
    data(request<Page<PostingRun>>("/api/v1/posting/runs", { query: { entity_id: entityId, cursor }, signal })),
  startJournaling: (entityId: string, key: string) =>
    data(request<JournalingRun>("/api/v1/journaling/runs", { method: "POST", body: { entity_id: entityId }, idempotencyKey: key })),
  startPosting: (entityId: string, key: string) =>
    data(request<PostingRun>("/api/v1/posting/runs", { method: "POST", body: { entity_id: entityId }, idempotencyKey: key })),
};

export const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

/** How an import file is sent: a workbook by its name, anything else as CSV (a browser's own guess at a file's type
 * differs by system: Windows calls a CSV file an Excel one). */
export const importContentType = (fileName: string): string =>
  fileName.toLowerCase().endsWith(".xlsx") ? XLSX : "text/csv";

/** Import a file of journals: all of them are created, or none (a 422 problem with the issues by line). */
export const importJournals = (entityId: string, file: Blob, fileName: string, key: string, submit = false) =>
  data(
    request<JournalImport>("/api/v1/journal-imports", {
      method: "POST",
      // Stage 16c-3: submit every journal it creates too, still all or nothing
      query: { entity_id: entityId, ...(submit ? { submit: true } : {}) },
      file: { data: file, contentType: importContentType(fileName) },
      idempotencyKey: key,
    }),
  );

// ---------------------------------------------------------------------------------------------- the ERP (16c)

const XT = "/api/v1/journal-extracts";

export const erpApi = {
  /** The ERP's answers for a journal: each check, post and reversal, oldest first (its newest 200). */
  answers: (journalId: string, signal?: AbortSignal) =>
    data(request<ErpPostingList>(`/api/v1/journals/${journalId}/erp-answers`, { signal })),
  /** A new draft with a journal's content, to correct one the ERP rejected. */
  copy: (journalId: string, key: string) =>
    data(request<Journal>(`/api/v1/journals/${journalId}:copy`, { method: "POST", idempotencyKey: key })),
  extracts: (query: { entity_id: string; period?: string; cursor?: string }, signal?: AbortSignal) =>
    data(request<JournalExtractList>(XT, { query: { ...query, limit: 50 }, signal })),
  extract: (extractId: string, signal?: AbortSignal) =>
    data(request<JournalExtractDetail>(`${XT}/${extractId}`, { signal })),
  waiting: (entityId: string, period: string, signal?: AbortSignal) =>
    data(request<JournalExtractWaiting>(`${XT}/waiting`, { query: { entity_id: entityId, period }, signal })),
  make: (entityId: string, period: string, key: string) =>
    data(
      request<JournalExtract>(XT, { method: "POST", body: { entity_id: entityId, period }, idempotencyKey: key }),
    ),
};

/** An extract's files and manifest as a ZIP the browser saves: a plain link, as the evidence pack's. */
export const extractDownloadUrl = (extractId: string): string =>
  `${XT}/${encodeURIComponent(extractId)}/download`;

/** Upload a file to an upload data source in an entity: each row is checked against the source's file layout, the
 * accepted ones land in the lake, and the match sets that read the source then run. No row accepted: a 422 problem
 * with the issues by line. */
export const uploadToDataSource = (sourceId: string, entityId: string, file: Blob, fileName: string, key: string) =>
  data(
    request<MatchingUpload>("/api/v1/matching/uploads", {
      method: "POST",
      query: { data_source_id: sourceId, entity_id: entityId, file_name: fileName },
      file: { data: file, contentType: importContentType(fileName) },
      idempotencyKey: key,
    }),
  );

/** An upload's rejected rows as CSV, each with its line in the file and why. */
export const uploadRejectsUrl = (uploadId: string): string =>
  `/api/v1/matching/uploads/${encodeURIComponent(uploadId)}/rejects.csv`;

export const attachmentUrl = (journalId: string, attachmentId: string): string =>
  `${J}/${journalId}/attachments/${attachmentId}`;

export type PeriodVerb = "soft-close" | "close" | "lock" | "reopen";
export type TaskVerb = "prepare" | "check" | "review" | "send-back" | "reopen" | "reassign";
export type ReconVerb = "refresh" | "support" | "prepare" | "review" | "approve" | "send-back" | "reopen" | "reassign";
export interface ReconciliationQuery {
  entity_id: string;
  period: string;
  status?: string;
  risk?: string;
  waiting?: "me";
  cursor?: string;
  limit?: number;
}
export interface NewReconItem {
  kind: "timing" | "adjustment" | "list_component";
  description: string;
  reference?: string;
  amount_minor: bigint;
  arose_on: string;
  expected_clear_on?: string;
  journal_id?: string;
}
/** Stage 17d-3: a day explained: why it stands as it does, and a bank day's statement balance. */
export interface DayExplanation {
  explanation: string;
  supporting_minor?: bigint;
}
/** Stage 17c-2: a checklist question's answer: yes, no or na (not applicable), with a comment, needed for no. */
export interface ChecklistAnswer {
  question_id: string;
  answer: "yes" | "no" | "na";
  comment: string;
}
/** Stage 17c-1: a required adjustment's action plan: who books it, by when, and what they will do. */
export interface NewActionPlan {
  owner: string;
  due_on: string;
  action: string;
}
export interface ActionPlanQuery {
  entity_id: string;
  state?: "open" | "overdue" | "done" | "all";
  mine?: boolean;
  cursor?: string;
  limit?: number;
}
/** Stage 17b: a schedule line. A prepaid line has a term in months from its first month (`starts`); an accrual was
 * accrued in `starts` and is expected to settle in `expected_by`. */
export interface NewScheduleLine {
  description: string;
  reference?: string;
  amount_minor: bigint;
  starts: string;
  months?: number;
  expected_by?: string;
}
