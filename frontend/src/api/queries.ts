// Server state for the screens (Stage 9a): TanStack Query hooks over the API calls.
//
// The client already retries what is safe to retry, so queries don't retry again. After a change, the journal's
// cache entry takes the answer and the lists that show it refresh.

import { QueryClient, useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { t } from "../i18n/i18n";
import { groupCommands, type GroupKind } from "../matching/workspace";
import { newId } from "./ids";
import { ApiError } from "./problem";

import {
  api,
  batchApi,
  erpApi,
  governanceApi,
  importJournals,
  uploadToDataSource,
  type BatchVerb,
  type ConfigVerb,
  type JournalQuery,
  type CommentOn,
  type CommandVerb,
  type ExceptionVerb,
  type MatchingCommandQuery,
  type MatchingExceptionQuery,
  type MatchingGroupQuery,
  type MatchingItemQuery,
  type NewReconItem,
  type ActionPlanQuery,
  type ChecklistAnswer,
  type DayExplanation,
  type NewActionPlan,
  type NewScheduleLine,
  type NewView,
  type PeriodVerb,
  type ReconciliationQuery,
  type ReconVerb,
  type TaskVerb,
  type Verb,
  type ViewChange,
} from "./endpoints";
import type {
  Batch,
  BatchStatus,
  BatchedCommand,
  CommandBody,
  ConfigVersion,
  Journal,
  JournalDraft,
  MatchingSection,
  MatchingTableSummary,
  MatchingView,
  Person,
  ToJournalBody,
  ToReconciliationBody,
} from "./types";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 30_000, refetchOnWindowFocus: true },
    mutations: { retry: false },
  },
});

export const keys = {
  whoami: ["whoami"] as const,
  journals: (query: JournalQuery) => ["journals", query] as const,
  journal: (id: string) => ["journal", id] as const,
  history: (id: string) => ["journal", id, "history"] as const,
  attachments: (id: string) => ["journal", id, "attachments"] as const,
  setup: (entityId: string) => ["setup", entityId] as const,
  periods: ["periods"] as const,
  notifications: ["notifications"] as const,
  person: (id: string) => ["person", id] as const,
  checklist: (entityId: string, period: string) => ["checklist", entityId, period] as const,
};

export const useWhoAmI = () =>
  useQuery({ queryKey: keys.whoami, queryFn: ({ signal }) => api.whoami(signal), staleTime: 5 * 60_000 });

export const useJournals = (query: JournalQuery, enabled = true) =>
  useQuery({
    queryKey: keys.journals(query),
    queryFn: ({ signal }) => api.journals(query, signal),
    enabled,
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
  });

export const useJournal = (id: string) =>
  useQuery({ queryKey: keys.journal(id), queryFn: ({ signal }) => api.journal(id, signal) });

export const useHistory = (id: string) =>
  useQuery({ queryKey: keys.history(id), queryFn: ({ signal }) => api.history(id, signal) });

export const useAttachments = (id: string) =>
  useQuery({ queryKey: keys.attachments(id), queryFn: ({ signal }) => api.attachments(id, signal) });

export const useSetup = (entityId: string | undefined) =>
  useQuery({
    queryKey: keys.setup(entityId ?? ""),
    queryFn: ({ signal }) => api.setup(entityId ?? "", signal),
    enabled: entityId !== undefined && entityId !== "",
    staleTime: 10 * 60_000,
  });

/** Stage 12a: an entity's periods when one is chosen, every readable entity's otherwise (their newest 500). */
export const usePeriods = (entityId?: string, cursor?: string) =>
  useQuery({
    queryKey: [...keys.periods, entityId ?? "", cursor ?? ""],
    queryFn: ({ signal }) => api.periods(entityId, cursor, signal),
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
  });

/** Stage 12a: how many journals a list's filters select; Home's tiles count without loading the journals. */
export const useJournalCount = (query: Parameters<typeof api.journalCount>[0]) =>
  useQuery({ queryKey: ["journal-count", query], queryFn: ({ signal }) => api.journalCount(query, signal) });

export const useNotifications = () =>
  useQuery({ queryKey: keys.notifications, queryFn: ({ signal }) => api.notifications(signal) });

export const useChecklist = (entityId: string | undefined, period: string | undefined) =>
  useQuery({
    queryKey: keys.checklist(entityId ?? "", period ?? ""),
    queryFn: ({ signal }) => api.checklist(entityId ?? "", period ?? "", signal),
    enabled: Boolean(entityId) && Boolean(period),
  });

// ---------------------------------------------------------------------------------------------- people

const waiting = new Map<string, ((person: Person | null) => void)[]>();
let flushing: ReturnType<typeof setTimeout> | undefined;
const BATCH = 200;

async function flush(): Promise<void> {
  flushing = undefined;
  const ids = [...waiting.keys()].slice(0, BATCH);
  const callbacks = ids.map((id) => [id, waiting.get(id) ?? []] as const);
  for (const id of ids) waiting.delete(id);
  if (waiting.size > 0) flushing = setTimeout(() => void flush(), 0);
  let found = new Map<string, Person>();
  try {
    found = new Map((await api.people(ids)).items.map((p) => [p.user_id, p]));
  } catch {
    // names are a courtesy: a page still shows the ids
  }
  for (const [id, resolvers] of callbacks) for (const resolve of resolvers) resolve(found.get(id) ?? null);
}

/** One person, looked up with every other name asked for in the same moment: one request per page, not per row. */
function loadPerson(id: string): Promise<Person | null> {
  return new Promise((resolve) => {
    waiting.set(id, [...(waiting.get(id) ?? []), resolve]);
    flushing ??= setTimeout(() => void flush(), 10);
  });
}

export const usePerson = (id: string | null | undefined) =>
  useQuery({
    queryKey: keys.person(id ?? ""),
    queryFn: () => loadPerson(id ?? ""),
    enabled: Boolean(id) && !id?.startsWith("system:"),
    staleTime: 30 * 60_000,
  });

// ---------------------------------------------------------------------------------------------- changes

function useJournalChanged(): (journal: Journal) => void {
  const client = useQueryClient();
  return (journal) => {
    client.setQueryData(keys.journal(journal.journal_id), journal);
    void client.invalidateQueries({ queryKey: ["journals"] });
    void client.invalidateQueries({ queryKey: keys.history(journal.journal_id) });
  };
}

export function useMove(journal: Journal) {
  const changed = useJournalChanged();
  return useMutation({
    mutationFn: ({ verb, reason }: { verb: Verb; reason?: string }) =>
      api.move(journal.journal_id, verb, journal.etag, newId(), reason),
    onSuccess: changed,
  });
}

export function useReverse(journal: Journal) {
  const changed = useJournalChanged();
  return useMutation({
    mutationFn: () => api.reverse(journal.journal_id, newId()),
    onSuccess: changed,
  });
}

/** Save a draft: a new one (with the key its form keeps until it succeeds) or an edit (with the ETag it was read at). */
export function useSaveDraft() {
  const changed = useJournalChanged();
  return useMutation({
    mutationFn: (save: { draft: JournalDraft } & ({ key: string } | { id: string; etag: string })) =>
      "id" in save ? api.editJournal(save.id, save.etag, save.draft) : api.createJournal(save.draft, save.key),
    onSuccess: changed,
  });
}

export const useJournalImport = (id: string) =>
  useQuery({
    queryKey: ["journal-import", id],
    queryFn: ({ signal }) => api.journalImport(id, signal),
    staleTime: Infinity, // an import's record never changes
  });

/** Import a file. Its key is made when the file is chosen, so sending the same choice again can't import it twice.
 * Stage 16c-3: with ``submit``, every journal it creates is submitted too, or none is created. */
export function useImportJournals(entityId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, key, submit = false }: { file: File; key: string; submit?: boolean }) =>
      importJournals(entityId, file, file.name, key, submit),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["journals"] }),
  });
}

// ---------------------------------------------------------------------------------------------- comments, links (16d)

export const useJournalComments = (journalId: string) =>
  useQuery({
    queryKey: ["journal", journalId, "comments"] as const,
    queryFn: ({ signal }) => api.comments(journalId, signal),
  });

/** Comment on a journal. The key lasts until the comment is written, so a second click can't write it twice. */
export function useAddComment(journalId: string) {
  const client = useQueryClient();
  const [key, setKey] = useState(newId);
  return useMutation({
    mutationFn: (body: string) => api.comment(journalId, body, key),
    onSuccess: () => {
      setKey(newId());
      void client.invalidateQueries({ queryKey: ["journal", journalId, "comments"] });
    },
  });
}

export const useJournalLinks = (journalId: string) =>
  useQuery({
    queryKey: ["journal", journalId, "links"] as const,
    queryFn: ({ signal }) => api.links(journalId, signal),
  });

export function useLinkChanges(journalId: string) {
  const client = useQueryClient();
  const refresh = () => void client.invalidateQueries({ queryKey: ["journal", journalId, "links"] });
  const add = useMutation({
    mutationFn: (link: { url: string; label: string }) => api.addLink(journalId, link, newId()),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (linkId: string) => api.removeLink(journalId, linkId, newId()),
    onSuccess: refresh,
  });
  return { add, remove };
}

// ---------------------------------------------------------------------------------------------- the ERP (16c)

/** A journal's answers from the ERP, oldest first: each check, post and reversal. */
export const useErpAnswers = (journalId: string, enabled: boolean) =>
  useQuery({
    queryKey: ["journal", journalId, "erp-answers"] as const,
    queryFn: ({ signal }) => erpApi.answers(journalId, signal),
    enabled,
  });

/** Copy a journal into a new draft. The key lasts as long as the page, so a second click answers the same draft. */
export function useCopy(journal: Journal) {
  const changed = useJournalChanged();
  const [key] = useState(newId);
  return useMutation({ mutationFn: () => erpApi.copy(journal.journal_id, key), onSuccess: changed });
}

/** Correct a journal the ERP rejected: reverse it in the GL (unless it already is), then copy it into a new draft to
 * correct and submit. Each step keeps its key, so trying again after one failed repeats neither. */
export function useCorrect(journal: Journal) {
  const client = useQueryClient();
  const changed = useJournalChanged();
  const [steps] = useState(() => ({ reverse: newId(), copy: newId() }));
  return useMutation({
    mutationFn: async () => {
      const reversal = journal.allowed_actions.includes("reverse")
        ? await api.reverse(journal.journal_id, steps.reverse)
        : null;
      return { reversal, copy: await erpApi.copy(journal.journal_id, steps.copy) };
    },
    onSuccess: ({ reversal, copy }) => {
      if (reversal !== null) changed(reversal);
      changed(copy);
      void client.invalidateQueries({ queryKey: keys.journal(journal.journal_id) });
    },
  });
}

/** What the next extract of an entity's period would take, and whether it has a connector instead. */
export const useExtractWaiting = (entityId: string, period: string) =>
  useQuery({
    queryKey: ["journal-extracts", "waiting", entityId, period] as const,
    queryFn: ({ signal }) => erpApi.waiting(entityId, period, signal),
  });

/** An entity's extracts, newest first, a page at a time. */
export const useExtracts = (entityId: string, cursor?: string) =>
  useQuery({
    queryKey: ["journal-extracts", "list", entityId, cursor ?? ""] as const,
    queryFn: ({ signal }) =>
      erpApi.extracts({ entity_id: entityId, ...(cursor === undefined ? {} : { cursor }) }, signal),
    placeholderData: (previous) => previous,
  });

/** Make an extract of a period. Its key lasts until one is made, so a second click can't make a second extract of
 * the same journals. */
export function useMakeExtract(entityId: string, period: string) {
  const client = useQueryClient();
  const [key, setKey] = useState(newId);
  const mutation = useMutation({
    mutationFn: () => erpApi.make(entityId, period, key),
    onSuccess: () => {
      setKey(newId());
      void client.invalidateQueries({ queryKey: ["journal-extracts"] });
      void client.invalidateQueries({ queryKey: ["journal"] });
    },
  });
  return mutation;
}

export function useAttachmentChanges(journalId: string) {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: keys.attachments(journalId) });
    void client.invalidateQueries({ queryKey: keys.journal(journalId) });
  };
  const attach = useMutation({
    mutationFn: (file: { file_name: string; content_type: string; content_base64: string }) =>
      api.attach(journalId, file, newId()),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (attachmentId: string) => api.removeAttachment(journalId, attachmentId, newId()),
    onSuccess: refresh,
  });
  return { attach, remove };
}

// ---------------------------------------------------------------------------------------------- the close (9b)

export const closeKeys = {
  period: (entityId: string, period: string) => ["period", entityId, period] as const,
  task: (entityId: string, period: string, taskId: string) => ["task", entityId, period, taskId] as const,
  flux: (entityId: string, period: string) => ["flux", entityId, period] as const,
  balances: (entityId: string, period: string) => ["balances", entityId, period] as const,
  rollForward: (entityId: string, from: string, to: string) => ["roll-forward", entityId, from, to] as const,
  lines: (entityId: string, period: string, account: string, cursor: string) =>
    ["ledger-lines", entityId, period, account, cursor] as const,
};

export const usePeriod = (entityId: string | undefined, period: string | undefined) =>
  useQuery({
    queryKey: closeKeys.period(entityId ?? "", period ?? ""),
    queryFn: ({ signal }) => api.period(entityId ?? "", period ?? "", signal),
    enabled: Boolean(entityId) && Boolean(period),
  });

export function usePeriodMoves(entityId: string, period: string) {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: keys.periods });
    void client.invalidateQueries({ queryKey: closeKeys.period(entityId, period) });
    void client.invalidateQueries({ queryKey: keys.checklist(entityId, period) });
  };
  const move = useMutation({
    mutationFn: ({ verb, etag, reason }: { verb: PeriodVerb; etag: string; reason?: string }) =>
      api.movePeriod(entityId, period, verb, etag, newId(), reason),
    onSuccess: refresh,
  });
  const open = useMutation({
    mutationFn: (next: string) => api.openPeriod(entityId, next, newId()),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: keys.periods });
    },
  });
  return { move, open };
}

export function useChecklistChanges(entityId: string, period: string) {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: keys.checklist(entityId, period) });
    void client.invalidateQueries({ queryKey: ["task", entityId, period] });
  };
  const generate = useMutation({
    mutationFn: () => api.generateChecklist(entityId, period, newId()),
    onSuccess: refresh,
  });
  const move = useMutation({
    mutationFn: ({ taskId, verb, body }: { taskId: string; verb: TaskVerb; body?: object }) =>
      api.moveTask(entityId, period, taskId, verb, newId(), body),
    onSuccess: refresh,
  });
  return { generate, move };
}

export const useTask = (entityId: string, period: string, taskId: string | undefined) =>
  useQuery({
    queryKey: closeKeys.task(entityId, period, taskId ?? ""),
    queryFn: ({ signal }) => api.task(entityId, period, taskId ?? "", signal),
    enabled: Boolean(taskId),
  });

// ---------------------------------------------------------------------------------------------- reconciliations (8c)

export const reconKeys = {
  all: (entityId: string, period: string) => ["reconciliations", entityId, period] as const,
  page: (query: ReconciliationQuery) => ["reconciliations", query.entity_id, query.period, "page", query] as const,
  summary: (entityId: string, period: string) => ["reconciliations", entityId, period, "summary"] as const,
  one: (entityId: string, period: string, profileId: string) =>
    ["reconciliations", entityId, period, "one", profileId] as const,
};

export const useReconciliations = (query: ReconciliationQuery | undefined) =>
  useQuery({
    queryKey: reconKeys.page(query ?? { entity_id: "", period: "" }),
    queryFn: ({ signal }) => api.reconciliations(query ?? { entity_id: "", period: "" }, signal),
    enabled: query !== undefined,
  });

export const useReconciliationSummary = (entityId: string | undefined, period: string | undefined) =>
  useQuery({
    queryKey: reconKeys.summary(entityId ?? "", period ?? ""),
    queryFn: ({ signal }) => api.reconciliationSummary(entityId ?? "", period ?? "", signal),
    enabled: Boolean(entityId) && Boolean(period),
  });

export const useReconciliation = (entityId: string, period: string, profileId: string) =>
  useQuery({
    queryKey: reconKeys.one(entityId, period, profileId),
    queryFn: ({ signal }) => api.reconciliation(entityId, period, profileId, signal),
  });

/** Stage 17c-1: an entity's action plans by due date, a page at a time, the last page kept while the next loads. */
export const useActionPlans = (query: ActionPlanQuery | undefined) =>
  useQuery({
    queryKey: ["action-plans", query?.entity_id ?? "", query ?? null] as const,
    queryFn: ({ signal }) => api.actionPlans(query ?? { entity_id: "" }, signal),
    enabled: query !== undefined,
    placeholderData: (previous) => previous,
  });

/** The match set's items a reconciliation's supporting balance counted (Stage 15e-3), a page at a time; read again
 * with the reconciliation, whose refresh changes them. */
export const useReconciliationMatchingItems = (
  key: { entityId: string; period: string; profileId: string },
  section: MatchingSection,
  cursor: string | undefined,
  enabled: boolean,
) =>
  useQuery({
    queryKey: [...reconKeys.one(key.entityId, key.period, key.profileId), "matching", section, cursor ?? ""] as const,
    queryFn: ({ signal }) => api.reconciliationMatchingItems(key, section, cursor, signal),
    placeholderData: (previous) => previous,
    enabled,
  });

/** Every change to an entity's period's reconciliations refreshes them all: a move changes the counts and lists. */
export function useReconciliationChanges(entityId: string, period: string) {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: reconKeys.all(entityId, period) });
    void client.invalidateQueries({ queryKey: ["action-plans", entityId] }); // Stage 17c-1
  };
  const generate = useMutation({
    mutationFn: () => api.generateReconciliations(entityId, period, newId()),
    onSuccess: refresh,
  });
  const refreshAll = useMutation({
    mutationFn: () => api.refreshReconciliations(entityId, period, newId()),
    onSuccess: refresh,
  });
  const move = useMutation({
    mutationFn: ({ profileId, verb, body }: { profileId: string; verb: ReconVerb; body?: object }) =>
      api.moveReconciliation(entityId, period, profileId, verb, newId(), body),
    onSuccess: refresh,
  });
  const addItem = useMutation({
    mutationFn: ({ profileId, item }: { profileId: string; item: NewReconItem }) =>
      api.addReconItem(entityId, period, profileId, item, newId()),
    onSuccess: refresh,
  });
  const moveItem = useMutation({
    mutationFn: ({ profileId, itemId, verb, body }: {
      profileId: string;
      itemId: string;
      verb: "remove" | "link";
      body?: object;
    }) => api.moveReconItem(entityId, period, profileId, itemId, verb, newId(), body),
    onSuccess: refresh,
  });
  // Stage 17b: a prepaid or accrual reconciliation's schedule lines
  const addLine = useMutation({
    mutationFn: ({ profileId, line }: { profileId: string; line: NewScheduleLine }) =>
      api.addScheduleLine(entityId, period, profileId, line, newId()),
    onSuccess: refresh,
  });
  const moveLine = useMutation({
    mutationFn: ({ profileId, lineId, verb, body }: {
      profileId: string;
      lineId: string;
      verb: "remove" | "settle";
      body?: object;
    }) => api.moveScheduleLine(entityId, period, profileId, lineId, verb, newId(), body),
    onSuccess: refresh,
  });
  // Stage 17c-1: a required adjustment's action plan, set and marked done
  const setPlan = useMutation({
    mutationFn: ({ profileId, itemId, plan }: { profileId: string; itemId: string; plan: NewActionPlan }) =>
      api.setActionPlan(entityId, period, profileId, itemId, plan, newId()),
    onSuccess: refresh,
  });
  const completePlan = useMutation({
    mutationFn: ({ profileId, planId, note }: { profileId: string; planId: string; note: string }) =>
      api.completeActionPlan(entityId, period, profileId, planId, note, newId()),
    onSuccess: refresh,
  });
  // Stage 17c-2: its checklist answered
  const answer = useMutation({
    mutationFn: ({ profileId, answers }: { profileId: string; answers: ChecklistAnswer[] }) =>
      api.answerChecklist(entityId, period, profileId, answers, newId()),
    onSuccess: refresh,
  });
  // Stage 17d-3: a daily reconciliation's day explained
  const explainDay = useMutation({
    mutationFn: ({ profileId, day, body }: { profileId: string; day: string; body: DayExplanation }) =>
      api.explainDay(entityId, period, profileId, day, body, newId()),
    onSuccess: refresh,
  });
  return {
    generate,
    refreshAll,
    move,
    addItem,
    moveItem,
    addLine,
    moveLine,
    setPlan,
    completePlan,
    answer,
    explainDay,
  };
}

/** An entity's supporting-balances runs, refreshed while one is working (Stage 8c-2). */
export const useSupportingRuns = (entityId: string | undefined, cursor?: string) =>
  useQuery({
    queryKey: ["supporting-runs", entityId ?? "", cursor ?? ""] as const,
    queryFn: ({ signal }) => api.supportingRuns(entityId ?? "", cursor, signal),
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
    enabled: Boolean(entityId),
    refetchInterval: (query) => (query.state.data?.items.some((run) => run.status === "running") ? 3_000 : false),
  });

export function useStartSupportingRun(entityId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api.startSupportingRun(entityId, newId()),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["supporting-runs", entityId] });
    },
  });
}

/** An entity's matching runs, of one match set or of every one, refreshed while one is working (Stage 15). */
export const useMatchingRuns = (entityId: string | undefined, matchSetId?: string, cursor?: string) =>
  useQuery({
    queryKey: ["matching-runs", entityId ?? "", matchSetId ?? "", cursor ?? ""] as const,
    queryFn: ({ signal }) =>
      api.matchingRuns(
        {
          entity_id: entityId ?? "",
          ...(matchSetId === undefined ? {} : { match_set_id: matchSetId }),
          ...(cursor === undefined ? {} : { cursor }),
        },
        signal,
      ),
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
    enabled: Boolean(entityId),
    refetchInterval: (query) => (query.state.data?.items.some((run) => run.status === "running") ? 3_000 : false),
  });

export function useStartMatchingRun(entityId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (matchSetId: string) => api.startMatchingRun(matchSetId, entityId, newId()),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["matching-runs", entityId] });
    },
  });
}

const LANDING = new Set(["received", "ingesting"]);

/** The files uploaded to a data source in an entity (Stage 15e-1), refreshed while one is landing. */
export const useMatchingUploads = (entityId: string | undefined, sourceId: string, cursor?: string) =>
  useQuery({
    queryKey: ["matching-uploads", entityId ?? "", sourceId, cursor ?? ""] as const,
    queryFn: ({ signal }) =>
      api.matchingUploads(
        { entity_id: entityId ?? "", data_source_id: sourceId, ...(cursor === undefined ? {} : { cursor }) },
        signal,
      ),
    placeholderData: (previous) => previous,
    enabled: Boolean(entityId),
    refetchInterval: (query) => (query.state.data?.items.some((u) => LANDING.has(u.status)) ? 3_000 : false),
  });

/** Upload a file. Its key is made when the file is chosen, so sending the same choice again can't upload it twice. */
export function useUploadToDataSource(sourceId: string, entityId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, key }: { file: File; key: string }) => uploadToDataSource(sourceId, entityId, file, file.name, key),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["matching-uploads", entityId] });
      void client.invalidateQueries({ queryKey: ["matching-runs", entityId] });
    },
  });
}

const WORKING = new Set(["queued", "in_run"]);

/** Commands on matching results (Stage 15b-2), refreshed while a run is to apply one. */
export const useMatchingCommands = (query: MatchingCommandQuery | undefined) =>
  useQuery({
    queryKey: ["matching-commands", query ?? null] as const,
    queryFn: ({ signal }) => api.matchingCommands(query ?? {}, signal),
    enabled: query !== undefined,
    placeholderData: (previous) => previous,
    refetchInterval: (q) => (q.state.data?.items.some((c) => WORKING.has(c.status)) ? 3_000 : false),
  });

function useMatchingChanged() {
  const client = useQueryClient();
  return () => {
    for (const key of ["matching-commands", "matching-results", "matching-runs"]) {
      void client.invalidateQueries({ queryKey: [key] });
    }
  };
}

/** Hand picked items on (Stage 15e-3): to a reconciliation of the period, or to a draft journal. The key is made
 * with the dialog, so sending it again can't hand the items on twice; the reconciliations, journals and the items'
 * links read again. */
export function useHandOff(matchSetId: string) {
  const client = useQueryClient();
  const changed = () => {
    for (const key of ["reconciliations", "journals", "matching-links"]) {
      void client.invalidateQueries({ queryKey: [key] });
    }
  };
  return {
    toReconciliation: useMutation({
      mutationFn: ({ body, key }: { body: ToReconciliationBody; key: string }) =>
        api.matchingToReconciliation(matchSetId, body, key),
      onSuccess: changed,
    }),
    toJournal: useMutation({
      mutationFn: ({ body, key }: { body: ToJournalBody; key: string }) => api.matchingToJournal(matchSetId, body, key),
      onSuccess: changed,
    }),
  };
}

/** What an item was handed on to: reconciling items and journals. */
export const useMatchingItemLinks = (matchSetId: string, itemId: string, entityId: string | undefined) =>
  useQuery({
    queryKey: ["matching-links", matchSetId, itemId, entityId ?? ""] as const,
    queryFn: ({ signal }) => api.matchingItemLinks(matchSetId, itemId, entityId ?? "", signal),
    enabled: Boolean(entityId),
  });

/** Make a command on a match set's results. Its key is made once per command asked, so a retry can't make two. */
export function useMatchingCommand(matchSetId: string) {
  const changed = useMatchingChanged();
  return useMutation({
    mutationFn: ({ body, key }: { body: CommandBody; key: string }) => api.createMatchingCommand(matchSetId, body, key),
    onSuccess: changed,
  });
}

/** Commands made together or not at all (Stage 15d): suggestions confirmed or rejected, matches unmatched. */
export function useBatchMatchingCommands(matchSetId: string, entityId: string) {
  const changed = useMatchingChanged();
  return useMutation({
    mutationFn: ({ commands, key }: { commands: BatchedCommand[]; key: string }) =>
      api.createMatchingCommands(matchSetId, entityId, commands, key),
    onSuccess: changed,
  });
}

/** Commands on picked groups, made together (Stage 15d): each names its group's items as the read path shows them
 * now, read just before; a group whose items weren't found stops the batch, which is then not sent. */
export function useBulkGroupCommands(matchSetId: string, entityId: string) {
  const changed = useMatchingChanged();
  return useMutation({
    mutationFn: async ({ kind, groupIds, reason, comment }: { kind: GroupKind; groupIds: string[]; reason: string; comment: string }) => {
      const members = await api.matchingMembers(matchSetId, entityId, groupIds);
      const made = groupCommands(kind, groupIds, members.items, reason, comment);
      if (made.missing.length > 0) {
        throw new ApiError({
          type: "urn:close:problem:conflict",
          title: t("matching.bulk.changed"),
          status: 409,
          detail: t("matching.bulk.missing", { count: made.missing.length }),
        });
      }
      return api.createMatchingCommands(matchSetId, entityId, made.commands, newId());
    },
    onSuccess: changed,
  });
}

/** The workspace's saved views of a match set in an entity: one's own and the shared ones (Stage 15d). */
export const useMatchingViews = (matchSetId: string, entityId: string | undefined) =>
  useQuery({
    queryKey: ["matching-views", matchSetId, entityId ?? null] as const,
    queryFn: ({ signal }) => api.matchingViews(matchSetId, entityId ?? "", signal),
    enabled: entityId !== undefined,
  });

export function useSaveMatchingView(matchSetId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ view, key }: { view: NewView; key: string }) => api.saveMatchingView(matchSetId, view, key),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["matching-views", matchSetId] }),
  });
}

export function useChangeMatchingView(matchSetId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ view, change }: { view: MatchingView; change: ViewChange }) => api.changeMatchingView(view, change),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["matching-views", matchSetId] }),
  });
}

export function useRemoveMatchingView(matchSetId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (view: MatchingView) => api.removeMatchingView(view, newId()),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["matching-views", matchSetId] }),
  });
}

/** A second person approves or declines a command; the person who asked cancels it. */
export function useDecideMatchingCommand() {
  const changed = useMatchingChanged();
  return useMutation({
    mutationFn: ({ commandId, verb, comment }: { commandId: string; verb: CommandVerb; comment: string }) =>
      api.decideMatchingCommand(commandId, verb, comment, newId()),
    onSuccess: changed,
  });
}

/** An item's or a group's comments (Stage 15b-3), the oldest first. */
export const useMatchingComments = (matchSetId: string, entityId: string | undefined, on: CommentOn) =>
  useQuery({
    queryKey: ["matching-comments", matchSetId, entityId ?? "", on] as const,
    queryFn: ({ signal }) => api.matchingComments(matchSetId, entityId ?? "", on, signal),
    enabled: Boolean(entityId),
  });

export function useAddMatchingComment(matchSetId: string, entityId: string, on: CommentOn) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ body, key }: { body: string; key: string }) => api.addMatchingComment(matchSetId, entityId, on, body, key),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["matching-comments", matchSetId] }),
  });
}

/** Exceptions: items left open past their match set's threshold (Stage 15b-3), the oldest first. */
export const useMatchingExceptions = (query: MatchingExceptionQuery | undefined) =>
  useQuery({
    queryKey: ["matching-exceptions", query ?? null] as const,
    queryFn: ({ signal }) => api.matchingExceptions(query ?? {}, signal),
    enabled: query !== undefined,
    placeholderData: (previous) => previous,
  });

export function useMoveMatchingException() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ exceptionId, verb, body }: { exceptionId: string; verb: ExceptionVerb; body: Record<string, string> | null }) =>
      api.moveMatchingException(exceptionId, verb, body, newId()),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["matching-exceptions"] }),
  });
}

/** The match set library (Stage 15c), refreshed while a run in it is working. */
export const useMatchSetLibrary = () =>
  useQuery({
    queryKey: ["matching-runs", "library"],
    queryFn: ({ signal }) => api.matchSets(signal),
    refetchInterval: (query) =>
      query.state.data?.items.some((card) => card.last_runs.some((run) => run.status === "running")) ? 3_000 : false,
  });

/** A page of a match set's items in an entity (Stage 15b), the first with the totals of all the filter finds. */
export const useMatchingItems = (matchSetId: string, query: MatchingItemQuery | undefined) =>
  useQuery({
    queryKey: ["matching-results", "items", matchSetId, query ?? null] as const,
    queryFn: ({ signal }) => api.matchingItems(matchSetId, query ?? { entity_id: "" }, signal),
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
    enabled: query !== undefined && query.entity_id !== "",
  });

/** A page of a match set's groups in an entity, the latest changed first (Stage 15b). */
export const useMatchingGroups = (matchSetId: string, query: MatchingGroupQuery | undefined) =>
  useQuery({
    queryKey: ["matching-results", "groups", matchSetId, query ?? null] as const,
    queryFn: ({ signal }) => api.matchingGroups(matchSetId, query ?? { entity_id: "" }, signal),
    placeholderData: (previous) => previous,
    enabled: query !== undefined && query.entity_id !== "",
  });

export const useMatchingGroup = (matchSetId: string, groupId: string, entityId: string | undefined) =>
  useQuery({
    queryKey: ["matching-results", "group", matchSetId, groupId, entityId ?? ""] as const,
    queryFn: ({ signal }) => api.matchingGroup(matchSetId, groupId, entityId ?? "", signal),
    enabled: Boolean(entityId),
  });

export const useMatchingItemHistory = (matchSetId: string, itemId: string, entityId: string | undefined) =>
  useQuery({
    queryKey: ["matching-results", "item", matchSetId, itemId, entityId ?? ""] as const,
    queryFn: ({ signal }) => api.matchingItemHistory(matchSetId, itemId, entityId ?? "", signal),
    enabled: Boolean(entityId),
  });

/** What the builders offer (Stage 15c): it changes only with a release. */
export const useMatchingCatalog = () =>
  useQuery({
    queryKey: ["matching-catalog"],
    queryFn: ({ signal }) => api.matchingCatalog(signal),
    staleTime: Number.POSITIVE_INFINITY,
  });

/** What the journaling builders offer (Stage 16e): it changes only with a release. */
export const useJournalingCatalog = () =>
  useQuery({
    queryKey: ["journaling-catalog"],
    queryFn: ({ signal }) => api.journalingCatalog(signal),
    staleTime: Number.POSITIVE_INFINITY,
  });

/** The live event types, mappings and definitions, the chart and the dimensions the builders pick from (Stage 16e).
 * A configuration's moves can change it, so each reads it again (``useConfigChanges``). */
export const useJournalingSetup = () =>
  useQuery({
    queryKey: ["configs", "journaling-setup"],
    queryFn: ({ signal }) => api.journalingSetup(signal),
  });

/** The tables registered from the workspace (Stage 15e-2), each with its column count. */
export const useMatchingTables = (enabled = true) =>
  useQuery({
    queryKey: ["matching-tables"] as const,
    queryFn: ({ signal }) => api.matchingTables(signal),
    enabled,
  });

/** One registered table with its columns, read when it is picked or opened. */
export const useMatchingTable = (tableName: string | undefined) =>
  useQuery({
    queryKey: ["matching-tables", tableName ?? ""] as const,
    queryFn: ({ signal }) => api.matchingTable(tableName ?? "", signal),
    enabled: Boolean(tableName),
  });

/** Read one registered table now (the builder, as a table is picked), through the same cache as useMatchingTable. */
export function useFetchMatchingTable() {
  const client = useQueryClient();
  return (tableName: string) =>
    client.query({
      queryKey: ["matching-tables", tableName] as const,
      queryFn: ({ signal }) => api.matchingTable(tableName, signal),
    });
}

/** Register a table; its key is made when the name is sent, so sending it again can't register it twice. */
export function useRegisterMatchingTable() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ tableName, key }: { tableName: string; key: string }) => api.registerMatchingTable(tableName, key),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["matching-tables"] }),
  });
}

/** Read a registered table's columns again; it needs the ETag the list gave. */
export function useRefreshMatchingTable() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (table: MatchingTableSummary) => api.refreshMatchingTable(table, newId()),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["matching-tables"] }),
  });
}

/** Remove a registered table that no data source still names; it needs the ETag the list gave. */
export function useRemoveMatchingTable() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (table: MatchingTableSummary) => api.removeMatchingTable(table, newId()),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["matching-tables"] }),
  });
}

export const useFlux = (entityId: string | undefined, period: string | undefined) =>
  useQuery({
    queryKey: closeKeys.flux(entityId ?? "", period ?? ""),
    queryFn: ({ signal }) => api.flux(entityId ?? "", period ?? "", signal),
    enabled: Boolean(entityId) && Boolean(period),
  });

export function useFluxChanges(entityId: string, period: string) {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: closeKeys.flux(entityId, period) });
  };
  const explain = useMutation({
    mutationFn: ({ account, explanation }: { account: string; explanation: string }) =>
      api.explainFlux(entityId, period, account, explanation, newId()),
    onSuccess: refresh,
  });
  const review = useMutation({ mutationFn: () => api.reviewFlux(entityId, period, newId()), onSuccess: refresh });
  return { explain, review };
}

export const useBalances = (entityId: string | undefined, period: string | undefined) =>
  useQuery({
    queryKey: closeKeys.balances(entityId ?? "", period ?? ""),
    queryFn: ({ signal }) => api.balances(entityId ?? "", period ?? "", signal),
    enabled: Boolean(entityId) && Boolean(period),
  });

export const useRollForward = (entityId: string | undefined, from: string | undefined, to: string | undefined) =>
  useQuery({
    queryKey: closeKeys.rollForward(entityId ?? "", from ?? "", to ?? ""),
    queryFn: ({ signal }) => api.rollForward(entityId ?? "", from ?? "", to ?? "", signal),
    enabled: Boolean(entityId) && Boolean(from) && Boolean(to),
  });

export const useLedgerLines = (entityId: string, period: string, account: string, cursor: string) =>
  useQuery({
    queryKey: closeKeys.lines(entityId, period, account, cursor),
    queryFn: ({ signal }) =>
      api.ledgerLines(
        { entity_id: entityId, period, account, ...(cursor === "" ? {} : { cursor }) },
        signal,
      ),
    placeholderData: (previous) => previous,
  });

// ---------------------------------------------------------------------------------------------- batches (9b)

export const batchKeys = {
  list: (query: object) => ["batches", query] as const,
  one: (id: string) => ["batch", id] as const,
};

export const useBatches = (query: { entity_id?: string; status?: BatchStatus; cursor?: string }, enabled = true) =>
  useQuery({
    queryKey: batchKeys.list(query),
    queryFn: ({ signal }) => batchApi.list(query, signal),
    enabled,
    placeholderData: (previous) => previous,
  });

export const useBatch = (id: string) =>
  useQuery({ queryKey: batchKeys.one(id), queryFn: ({ signal }) => batchApi.get(id, signal) });

/** A batch's changes: each answers with the batch, which replaces the cached one; its journals and the lists refresh. */
export function useBatchChanges(batch: Batch | undefined) {
  const client = useQueryClient();
  const changed = (next: Batch) => {
    client.setQueryData(batchKeys.one(next.batch_id), next);
    void client.invalidateQueries({ queryKey: ["batches"] });
    void client.invalidateQueries({ queryKey: ["journals"] });
    void client.invalidateQueries({ queryKey: ["journal"] }); // members, and journals a cancel or removal freed
  };
  const need = (): Batch => {
    if (batch === undefined) throw new Error("no batch yet");
    return batch;
  };
  const add = useMutation({
    mutationFn: (journalId: string) => batchApi.add(need(), journalId, newId()),
    onSuccess: changed,
  });
  const remove = useMutation({
    mutationFn: (journalId: string) => batchApi.remove(need(), journalId, newId()),
    onSuccess: changed,
  });
  const move = useMutation({
    mutationFn: ({ verb, reason }: { verb: BatchVerb; reason?: string }) => batchApi.move(need(), verb, newId(), reason),
    onSuccess: changed,
  });
  return { add, remove, move };
}

export function useCreateBatch() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ entityId, description, key }: { entityId: string; description: string; key: string }) =>
      batchApi.create(entityId, description, key),
    onSuccess: (batch) => {
      client.setQueryData(batchKeys.one(batch.batch_id), batch);
      void client.invalidateQueries({ queryKey: ["batches"] });
    },
  });
}

// ---------------------------------------------------------------------------------------------- tie-outs (9b)

export const useErpTieOut = (entityId: string, period: string) =>
  useQuery({
    queryKey: ["erp-tie-out", entityId, period],
    queryFn: ({ signal }) => api.erpTieOut(entityId, period, signal),
  });

export const useErpExtracts = (entityId: string, period: string) =>
  useQuery({
    queryKey: ["erp-extracts", entityId, period],
    queryFn: ({ signal }) => api.erpExtracts(entityId, period, signal),
  });

export const usePostingTieOut = (entityId: string) =>
  useQuery({
    queryKey: ["posting-tie-out", entityId],
    queryFn: ({ signal }) => api.postingTieOut(entityId, signal),
  });

export const useRecurringSchedule = (entityId: string) =>
  useQuery({
    queryKey: ["recurring-schedule", entityId],
    queryFn: ({ signal }) => api.recurringSchedule(entityId, signal),
  });

// ---------------------------------------------------------------------------------------------- governance (9c)

const WAITING_RUN = new Set(["queued", "running"]);

/** An entity's active journal rules with each one's latest run (Stage 16b-3), refreshed while a run waits or runs. */
export const useJournalRuleSummary = (entityId: string | undefined) =>
  useQuery({
    queryKey: ["journal-rules", "summary", entityId ?? ""] as const,
    queryFn: ({ signal }) => api.journalRuleSummary(entityId ?? "", signal),
    enabled: Boolean(entityId),
    refetchInterval: (query) =>
      query.state.data?.items.some((i) => i.latest_run !== null && WAITING_RUN.has(i.latest_run.status)) ? 3_000 : false,
  });

/** A rule's runs in an entity, a page at a time, newest first, refreshed while one waits or runs. */
export const useJournalRuleRuns = (ruleId: string, entityId: string | undefined, cursor?: string) =>
  useQuery({
    queryKey: ["journal-rules", "runs", ruleId, entityId ?? "", cursor ?? ""] as const,
    queryFn: ({ signal }) =>
      api.journalRuleRuns(ruleId, { entity_id: entityId ?? "", ...(cursor === undefined ? {} : { cursor }) }, signal),
    placeholderData: (previous) => previous,
    enabled: Boolean(entityId),
    refetchInterval: (query) => (query.state.data?.items.some((run) => WAITING_RUN.has(run.status)) ? 3_000 : false),
  });

/** Queue a run of a rule for a period. One key per choice: sending it again answers the run already waiting. */
export function useQueueRuleRun(ruleId: string, entityId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (choice: { period: string; key: string }) =>
      api.queueJournalRuleRun(ruleId, { entity_id: entityId, period: choice.period }, choice.key),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["journal-rules"] });
    },
  });
}

export const useConfigs = (resource: string) =>
  useQuery({ queryKey: ["configs", resource], queryFn: ({ signal }) => governanceApi.configs(resource, signal) });

export const useConfigVersions = (resource: string, configId: string) =>
  useQuery({
    queryKey: ["configs", resource, configId],
    queryFn: ({ signal }) => governanceApi.versions(resource, configId, signal),
  });

export const useConfigVersion = (resource: string, configId: string, version: number | undefined) =>
  useQuery({
    queryKey: ["configs", resource, configId, version],
    queryFn: ({ signal }) => governanceApi.version(resource, configId, version ?? 0, signal),
    enabled: version !== undefined && version > 0,
  });

export interface ProfileChoice {
  profile_id: string;
  name: string;
  entities: string[]; // none: every entity of the entity set
}

/** The reconciliation profiles a journal rule may read (Stage 16b-3): each profile set's latest version's, as its
 * builder offers them; activating the rule checks them against the active configuration. */
export function useProfileChoices(): ProfileChoice[] {
  const sets = useConfigs("reconciliation-profiles");
  const latest = sets.data?.items ?? [];
  const versions = useQueries({
    queries: latest.map((v) => ({
      queryKey: ["configs", "reconciliation-profiles", v.config_id, v.version],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        governanceApi.version("reconciliation-profiles", v.config_id, v.version, signal),
    })),
  });
  return versions.flatMap((q) => {
    const profiles: unknown = q.data?.spec.profiles;
    if (!Array.isArray(profiles)) return [];
    return profiles.flatMap((raw: unknown): ProfileChoice[] => {
      if (typeof raw !== "object" || raw === null) return [];
      const p = raw as Record<string, unknown>;
      if (typeof p.profile_id !== "string") return [];
      const entities = Array.isArray(p.entities) ? p.entities.filter((e): e is string => typeof e === "string") : [];
      return [{ profile_id: p.profile_id, name: typeof p.name === "string" ? p.name : p.profile_id, entities }];
    });
  });
}

/** A version's moves: each answers with the version, which replaces the cached one; the lists refresh. */
export function useConfigChanges(resource: string) {
  const client = useQueryClient();
  const changed = (v: ConfigVersion) => {
    client.setQueryData(["configs", resource, v.config_id, v.version], v);
    void client.invalidateQueries({ queryKey: ["configs", resource] });
    void client.invalidateQueries({ queryKey: ["configs", "journaling-setup"] }); // Stage 16e: the live definitions
  };
  const move = useMutation({
    mutationFn: ({ version, verb, body }: { version: ConfigVersion; verb: ConfigVerb; body?: object }) =>
      governanceApi.move(resource, version, verb, newId(), body),
    onSuccess: changed,
  });
  const save = useMutation({
    mutationFn: (save: { body: { effective_from: string; spec: unknown } } & ({ editing: ConfigVersion } | { configId: string | undefined; key: string })) =>
      "editing" in save
        ? governanceApi.edit(resource, save.editing, save.body)
        : governanceApi.draft(resource, save.configId, save.body, save.key),
    onSuccess: changed,
  });
  return { move, save };
}

export const useRoles = () =>
  useQuery({ queryKey: ["roles"], queryFn: ({ signal }) => governanceApi.roles(signal), staleTime: 60 * 60_000 });

export const useUsers = (q?: string, cursor?: string) =>
  useQuery({
    queryKey: ["users", q ?? "", cursor ?? ""],
    queryFn: ({ signal }) => governanceApi.users({ q, cursor }, signal),
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
  });

/** Stage 12a: assignments a page at a time, found on the server by a part of a person's id or name, a role or a scope. */
export const useAssignments = (query: { user_id?: string; q?: string; cursor?: string } = {}) =>
  useQuery({
    queryKey: ["assignments", query.user_id ?? "", query.q ?? "", query.cursor ?? ""],
    queryFn: ({ signal }) => governanceApi.assignments(query, signal),
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
  });

export function useAccessChanges() {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["users"] });
    void client.invalidateQueries({ queryKey: ["assignments"] });
  };
  const grant = useMutation({
    mutationFn: (body: { user_id: string; role: string; scope: string }) => governanceApi.grant(body, newId()),
    onSuccess: refresh,
  });
  const revoke = useMutation({
    mutationFn: (assignmentId: string) => governanceApi.revoke(assignmentId, newId()),
    onSuccess: refresh,
  });
  return { grant, revoke };
}

/** Stage 13a: roles granted to groups, found on the server by a part of a group's name, a role or a scope. */
/** Stage 13c: whether the app could read the workspace's users at its last try. */
export const useWorkspaceDirectory = () =>
  useQuery({ queryKey: ["workspace-directory"], queryFn: ({ signal }) => governanceApi.workspaceDirectory(signal) });

export const useGroupAssignments = (query: { q?: string; cursor?: string } = {}) =>
  useQuery({
    queryKey: ["group-assignments", query.q ?? "", query.cursor ?? ""],
    queryFn: ({ signal }) => governanceApi.groupAssignments(query, signal),
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
  });

export function useGroupChanges() {
  const client = useQueryClient();
  const refresh = () => void client.invalidateQueries({ queryKey: ["group-assignments"] });
  const grant = useMutation({
    mutationFn: (body: { group: string; role: string; scope: string }) => governanceApi.grantGroup(body, newId()),
    onSuccess: refresh,
  });
  const revoke = useMutation({
    mutationFn: (assignmentId: string) => governanceApi.revokeGroup(assignmentId, newId()),
    onSuccess: refresh,
  });
  return { grant, revoke };
}

export const useAccessReviews = () =>
  useQuery({ queryKey: ["access-reviews"], queryFn: ({ signal }) => governanceApi.accessReviews(signal) });

export const useAccessReview = (reviewId: string | undefined, query: { undecided?: boolean; cursor?: string } = {}) =>
  useQuery({
    queryKey: ["access-review", reviewId ?? "", query.undecided ?? false, query.cursor ?? ""],
    queryFn: ({ signal }) => governanceApi.accessReview(reviewId ?? "", query, signal),
    enabled: reviewId !== undefined,
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
  });

/** Stage 11a: open a review, decide its items, close it; each refreshes the reviews and who holds access. */
export function useAccessReviewChanges() {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ["access-reviews"] });
    void client.invalidateQueries({ queryKey: ["access-review"] });
    void client.invalidateQueries({ queryKey: ["assignments"] });
  };
  const open = useMutation({
    mutationFn: (body: { scopes: string[]; due_on: string }) => governanceApi.openReview(body, newId()),
    onSuccess: refresh,
  });
  const decide = useMutation({
    mutationFn: (v: { reviewId: string; assignmentId: string; decision: string; reason?: string }) =>
      governanceApi.decideReview(
        v.reviewId,
        v.assignmentId,
        { decision: v.decision, ...(v.reason === undefined ? {} : { reason: v.reason }) },
        newId(),
      ),
    onSuccess: refresh,
  });
  // Stage 13a: a group's grant under review
  const decideGroup = useMutation({
    mutationFn: (v: { reviewId: string; assignmentId: string; decision: string; reason?: string }) =>
      governanceApi.decideGroupItem(
        v.reviewId,
        v.assignmentId,
        { decision: v.decision, ...(v.reason === undefined ? {} : { reason: v.reason }) },
        newId(),
      ),
    onSuccess: refresh,
  });
  const close = useMutation({
    mutationFn: (reviewId: string) => governanceApi.closeReview(reviewId, newId()),
    onSuccess: refresh,
  });
  return { open, decide, decideGroup, close };
}

/** Stage 11d: reveal and search hold their answers only while the page shows them (gcTime 0): never in a cache. */
export function usePersonalData() {
  const reveal = useMutation({
    mutationFn: (body: { scope: string; tokens: string[]; case: string }) => governanceApi.reveal(body),
    gcTime: 0,
  });
  const search = useMutation({
    mutationFn: (body: { scope: string; value: string; case: string }) => governanceApi.searchPersonal(body),
    gcTime: 0,
  });
  return { reveal, search };
}

export const useErasures = (enabled: boolean, cursor?: string) =>
  useQuery({
    queryKey: ["erasures", cursor ?? ""],
    queryFn: ({ signal }) => governanceApi.erasures(cursor, signal),
    enabled,
    refetchInterval: (query) => (query.state.data?.items.some((e) => e.status === "running") ? 3000 : false),
  });

export function useErasureChanges() {
  const client = useQueryClient();
  const erase = useMutation({
    mutationFn: (body: { tokens: string[]; case: string }) => governanceApi.erase(body, newId()),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["erasures"] }),
  });
  return { erase };
}

export const usePeopleSearch = (q: string) =>
  useQuery({
    queryKey: ["people-search", q],
    queryFn: ({ signal }) => governanceApi.searchPeople(q, signal),
    enabled: q.trim().length >= 2,
    staleTime: 60_000,
    placeholderData: (previous) => previous,
  });

export const useDelegations = (cursor?: string) =>
  useQuery({
    queryKey: ["delegations", cursor ?? ""],
    queryFn: ({ signal }) => governanceApi.delegations(cursor, signal),
    placeholderData: (previous) => previous, // keep the last page on screen while the next one loads
  });

export function useDelegationChanges() {
  const client = useQueryClient();
  const refresh = () => void client.invalidateQueries({ queryKey: ["delegations"] });
  const delegate = useMutation({
    mutationFn: (body: { delegate: string; entity_ids: string[]; starts_on: string; ends_on: string }) =>
      governanceApi.delegate(body, newId()),
    onSuccess: refresh,
  });
  const revoke = useMutation({
    mutationFn: (delegationId: string) => governanceApi.undelegate(delegationId, newId()),
    onSuccess: refresh,
  });
  return { delegate, revoke };
}

export const useJournalingRuns = (entityId: string, cursor?: string) =>
  useQuery({
    queryKey: ["journaling-runs", entityId, cursor ?? ""],
    queryFn: ({ signal }) => governanceApi.journalingRuns(entityId, cursor, signal),
    refetchInterval: (query) => (query.state.data?.items.some((r) => r.status === "running") ? 5_000 : false),
  });

export const usePostingRuns = (entityId: string, cursor?: string) =>
  useQuery({
    queryKey: ["posting-runs", entityId, cursor ?? ""],
    queryFn: ({ signal }) => governanceApi.postingRuns(entityId, cursor, signal),
    refetchInterval: (query) => (query.state.data?.items.some((r) => r.status === "posting") ? 5_000 : false),
  });

export function useStartRun(entityId: string) {
  const client = useQueryClient();
  const journaling = useMutation({
    mutationFn: () => governanceApi.startJournaling(entityId, newId()),
    onSuccess: () => void client.invalidateQueries({ queryKey: ["journaling-runs", entityId] }),
  });
  const posting = useMutation({
    mutationFn: () => governanceApi.startPosting(entityId, newId()),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["posting-runs", entityId] });
      void client.invalidateQueries({ queryKey: ["journals"] });
    },
  });
  return { journaling, posting };
}
