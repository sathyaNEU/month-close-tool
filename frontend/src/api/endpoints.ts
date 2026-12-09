// The API calls the UI makes (Stage 9a), typed from the OpenAPI document.
import { request, type Answer } from "./client";
import type {
  Attachment,
  Balances,
  Batch,
  BatchList,
  BatchStatus,
  Checklist,
  ErpExtract,
  ErpTieOut,
  CloseTask,
  CloseTaskDetail,
  Flux,
  HistoryEntry,
  Journal,
  JournalDraft,
  JournalImport,
  JournalImportRecord,
  JournalList,
  JournalSetup,
  LedgerLines,
  Notification,
  Period,
  Person,
  PostingTieOut,
  RecurringSchedule,
  RollForward,
  WhoAmI,
} from "./types";

export interface JournalQuery {
  entity_id?: string | undefined;
  status?: string | undefined;
  period?: string | undefined;
  mine?: boolean | undefined;
  awaiting?: "me" | undefined;
  source?: "manual" | "import" | "recurring" | "reversal" | undefined;
  import_id?: string | undefined;
  batch_id?: string | undefined;
  unbatched?: boolean | undefined;
  limit?: number | undefined;
  cursor?: string | undefined;
}

export type Verb = "submit" | "approve" | "reject" | "recall" | "cancel";

const J = "/api/v1/journals";

async function data<T>(answer: Promise<Answer<T>>): Promise<T> {
  return (await answer).data;
}

export const api = {
  whoami: (signal?: AbortSignal) => data(request<WhoAmI>("/api/v1/whoami", { signal })),
  people: (ids: string[], signal?: AbortSignal) =>
    data(request<{ items: Person[] }>("/api/v1/people", { query: { ids: ids.join(",") }, signal })),
  periods: (entityId?: string, signal?: AbortSignal) =>
    data(request<{ items: Period[] }>("/api/v1/periods", { query: { entity_id: entityId }, signal })),
  notifications: (signal?: AbortSignal) =>
    data(request<{ items: Notification[] }>("/api/v1/notifications", { signal })),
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

export const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

/** How an import file is sent: a workbook by its name, anything else as CSV (a browser's own guess at a file's type
 * differs by system: Windows calls a CSV file an Excel one). */
export const importContentType = (fileName: string): string =>
  fileName.toLowerCase().endsWith(".xlsx") ? XLSX : "text/csv";

/** Import a file of journals: all of them are created, or none (a 422 problem with the issues by line). */
export const importJournals = (entityId: string, file: Blob, fileName: string, key: string) =>
  data(
    request<JournalImport>("/api/v1/journal-imports", {
      method: "POST",
      query: { entity_id: entityId },
      file: { data: file, contentType: importContentType(fileName) },
      idempotencyKey: key,
    }),
  );

export const attachmentUrl = (journalId: string, attachmentId: string): string =>
  `${J}/${journalId}/attachments/${attachmentId}`;

export type PeriodVerb = "soft-close" | "close" | "lock" | "reopen";
export type TaskVerb = "prepare" | "check" | "review" | "send-back" | "reopen" | "reassign";
