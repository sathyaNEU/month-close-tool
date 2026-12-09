// The API calls the UI makes (Stage 9a), typed from the OpenAPI document.
import { request, type Answer } from "./client";
import type {
  Attachment,
  HistoryEntry,
  Journal,
  JournalDraft,
  JournalList,
  JournalSetup,
  Notification,
  Period,
  Person,
  WhoAmI,
} from "./types";

export interface JournalQuery {
  entity_id?: string | undefined;
  status?: string | undefined;
  period?: string | undefined;
  mine?: boolean | undefined;
  awaiting?: "me" | undefined;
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

export const attachmentUrl = (journalId: string, attachmentId: string): string =>
  `${J}/${journalId}/attachments/${attachmentId}`;

/** A period's close checklist, as much of it as the home page reads (Stage 8b's route answers more). */
export interface Checklist {
  entity_id: string;
  period: string;
  tasks: ChecklistTask[];
}

export interface ChecklistTask {
  task_id: string;
  name: string;
  status: string;
  preparer: string | null;
  reviewer: string | null;
  due_on: string | null;
}
