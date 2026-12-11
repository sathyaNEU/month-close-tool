// Names for the generated API types (schema.gen.ts) the screens use.
import type { components } from "./schema.gen";

type Schemas = components["schemas"];
export type WhoAmI = Schemas["WhoAmI"];
export type Person = Schemas["Person"];
export type Journal = Schemas["Journal"];
export type JournalSummary = Schemas["JournalSummary"];
export type JournalList = Schemas["JournalList"];
export type JournalLine = Schemas["JournalLine"];
export type JournalStatus = JournalSummary["status"];
export type JournalAction = Journal["allowed_actions"][number];
export type JournalDraft = Schemas["JournalDraft"];
export type JournalLineIn = Schemas["JournalLineIn"];
export type HistoryEntry = Schemas["HistoryEntry"];
export type Attachment = Schemas["Attachment"];
export type JournalSetup = Schemas["JournalSetup"];
export type JournalTemplate = Schemas["JournalTemplate"];
export type Column = Schemas["Column"];
export type Account = Schemas["Account"];
export type Dimension = Schemas["Dimension"];
export type Period = Schemas["Period"];
export type Notification = Schemas["Notification"];
// Stage 9b: the close and the ledger.
export type Checklist = Schemas["Checklist"];
export type CloseTask = Schemas["CloseTask"];
export type CloseTaskDetail = Schemas["CloseTaskDetail"];
export type TaskEvent = Schemas["TaskEvent"];
export type Flux = Schemas["Flux"];
export type FluxLine = Schemas["FluxLine"];
export type Balances = Schemas["Balances"];
export type AccountBalance = Schemas["AccountBalance"];
export type RollForward = Schemas["RollForward"];
export type LedgerLines = Schemas["LedgerLines"];
export type LedgerLine = Schemas["LedgerLine"];
// Stage 9b: imports.
export type JournalImport = Schemas["JournalImport"];
export type JournalImportRecord = Schemas["JournalImportRecord"];
export type ImportIssue = Schemas["ImportIssue"];
// Stage 9b: batches.
export type Batch = Schemas["Batch"];
export type BatchSummary = Schemas["BatchSummary"];
export type BatchList = Schemas["BatchList"];
export type BatchAction = Batch["allowed_actions"][number];
export type BatchStatus = BatchSummary["status"];
// Stage 9b: tie-outs.
export type ErpExtract = Schemas["ErpExtract"];
export type ErpTieOut = Schemas["ErpTieOut"];
export type ErpTieOutLine = Schemas["ErpTieOutLine"];
export type PostingTieOut = Schemas["PostingTieOut"];
export type PostingTieOutLine = Schemas["PostingTieOutLine"];
// Stage 9b: recurring journals.
export type RecurringSchedule = Schemas["RecurringSchedule"];
export type RecurringItem = Schemas["RecurringItem"];
// Stage 16b: journal rules' runs, and an entity's active rules.
export type JournalRuleRun = Schemas["JournalRuleRun"];
export type JournalRuleRunList = Schemas["JournalRuleRunList"];
export type JournalRuleSummary = Schemas["JournalRuleSummary"];
export type ActiveJournalRule = Schemas["ActiveJournalRule"];
export type JournalRule = Schemas["JournalRule"];
// Stage 9c: governance and administration.
export type ConfigVersion = Schemas["ConfigVersion"];
export type ConfigVersionSummary = Schemas["ConfigVersionSummary"];
export type ConfigAction = ConfigVersion["allowed_actions"][number];
export type ConfigStatus = ConfigVersion["status"];
export type RoleInfo = Schemas["RoleInfo"];
export type UserRoles = Schemas["UserRoles"];
export type Assignment = Schemas["Assignment"];
export type AccessReview = Schemas["AccessReview"]; // Stage 11a
export type AccessReviewGroupItem = Schemas["AccessReviewGroupItem"]; // Stage 13a
export type GroupAssignment = Schemas["GroupAssignment"]; // Stage 13a
export type WorkspaceDirectory = Schemas["WorkspaceDirectory"]; // Stage 13c
export type AccessReviewSummary = Schemas["AccessReviewSummary"];
export type AccessReviewItem = Schemas["AccessReviewItem"];
export type Revealed = Schemas["Revealed"]; // Stage 11d
export type Found = Schemas["Found"];
export type RevealedValue = Schemas["RevealedValue"];
export type PiiErasure = Schemas["PiiErasure"];
export type Delegation = Schemas["Delegation"];
export type AuditEvent = Schemas["AuditEvent"];
export type AuditEventList = Schemas["AuditEventList"];
export type ChainVerification = Schemas["ChainVerification"];
export type JournalingRun = Schemas["JournalingRun"];
export type PostingRun = Schemas["PostingRun"];
// Stage 8c: account reconciliations.
export type Reconciliation = Schemas["Reconciliation"];
export type ReconciliationRow = Schemas["ReconciliationRow"];
export type ReconciliationPage = Schemas["ReconciliationPage"];
export type ReconciliationSummary = Schemas["ReconciliationSummary"];
export type ReconciliationDetail = Schemas["ReconciliationDetail"];
export type ReconMatchingItem = Schemas["ReconMatchingItem"]; // Stage 15e-3: a match set's items open at the period end
export type ReconMatchingItemPage = Schemas["ReconMatchingItemPage"];
export type MatchingSection = "open" | "cleared";
export type MatchingToReconciliation = Schemas["MatchingToReconciliation"]; // Stage 15e-3: picked items handed on
export type MatchingItemLink = Schemas["MatchingItemLink"];
export type MatchingItemLinks = Schemas["MatchingItemLinks"];
export type ToReconciliationBody = Schemas["ToReconciliationBody"];
export type ToJournalBody = Schemas["ToJournalBody"];
export type ReconItem = Schemas["ReconItem"];
export type ReconEvent = Schemas["ReconEvent"];
export type ReconAction = Reconciliation["allowed_actions"][number];
export type ReconStatus = Reconciliation["status"];
export type ReconRisk = Reconciliation["risk"];
export type GeneratedReconciliations = Schemas["GeneratedReconciliations"];
export type RefreshedReconciliations = Schemas["RefreshedReconciliations"];
export type ItemAdded = Schemas["ItemAdded"];
export type ReconSchedule = Schemas["ReconSchedule"]; // Stage 17b: a prepaid or accrual reconciliation's schedule
export type ReconDay = Schemas["ReconDay"]; // Stage 17d-3: a daily reconciliation's business day
export type ReconScheduleLine = Schemas["ReconScheduleLine"];
export type LineAdded = Schemas["LineAdded"];
export type ReconTemplate = Reconciliation["template"];
export type ReconActionPlan = Schemas["ReconActionPlan"]; // Stage 17c-1: a required adjustment's action plan
export type ReconActionPlanRow = Schemas["ReconActionPlanRow"];
export type ReconActionPlanPage = Schemas["ReconActionPlanPage"];
export type PlanSet = Schemas["PlanSet"];
// Stage 8c-2: supporting balances.
export type SupportingRun = Schemas["SupportingRun"];
export type SupportingRunList = Schemas["SupportingRunList"];
export type JournalCount = Schemas["JournalCount"]; // Stage 12a: Home's tiles
/** A page of a list (Stage 12a): send ``next_cursor`` back as ``cursor`` for the next one; null on the last. */
export interface Page<T> {
  items: T[];
  next_cursor?: string | null;
}
export type SupportingRunDetail = Schemas["SupportingRunDetail"];
// Stage 15: transaction matching.
export type MatchingRun = Schemas["MatchingRun"];
export type MatchingRunList = Schemas["MatchingRunList"];
export type MatchingCatalog = Schemas["MatchingCatalog"];
export type CatalogTable = Schemas["CatalogTable"];
// Stage 16e: what the journaling builders offer and pick from
export type JournalingCatalog = Schemas["JournalingCatalog"];
export type JournalingTable = Schemas["JournalingTable"];
export type JournalingField = Schemas["JournalingField"];
export type JournalingSetup = Schemas["JournalingSetup"];
export type SetupEventType = Schemas["SetupEventType"];
export type SetupMapping = Schemas["SetupMapping"];
export type SetupDefinition = Schemas["SetupDefinition"];
export type ChartOfAccounts = Schemas["ChartOfAccounts"];
// Stage 15b: a match set's results
export type MatchingItem = Schemas["MatchingItem"];
export type MatchingItemPage = Schemas["MatchingItemPage"];
export type MatchingTotal = Schemas["MatchingTotal"];
export type MatchingGroup = Schemas["MatchingGroup"];
export type MatchingGroupPage = Schemas["MatchingGroupPage"];
export type MatchingGroupDetail = Schemas["MatchingGroupDetail"];
export type MatchingMember = Schemas["MatchingMember"];
export type MatchingMove = Schemas["MatchingMove"];
export type MatchingItemHistory = Schemas["MatchingItemHistory"];
export type MatchingCommand = Schemas["MatchingCommand"]; // Stage 15b-2: people's commands on the results
export type MatchingCommandList = Schemas["MatchingCommandList"];
export type MatchingCommandKind = MatchingCommand["kind"];
export type MatchingCommandStatus = MatchingCommand["status"];
export type CommandBody = Schemas["CommandBody"];
export type MatchingComment = Schemas["MatchingComment"]; // Stage 15b-3: comments and exceptions
export type MatchingCommentList = Schemas["MatchingCommentList"];
export type MatchingException = Schemas["MatchingException"];
export type MatchingExceptionList = Schemas["MatchingExceptionList"];
export type MatchingExceptionStatus = MatchingException["status"];
export type MatchingView = Schemas["MatchingView"]; // Stage 15d: the workspace's views, and commands in bulk
export type MatchingViewList = Schemas["MatchingViewList"];
export type ViewSpec = Schemas["ViewSpec"];
export type SideView = Schemas["SideView"];
export type MemberRef = Schemas["MemberRef"];
export type MatchingMembers = Schemas["MatchingMembers"];
export type BatchedCommand = Schemas["BatchedCommand"];
export type MatchingCommandBatch = Schemas["MatchingCommandBatch"];
export type MatchingTableSummary = Schemas["MatchingTableSummary"]; // Stage 15e-2: tables already in Databricks
export type ConfigurationBundle = Schemas["ConfigurationBundle"]; // Stage 16a: configuration moved between installs
export type ConfigurationImport = Schemas["ConfigurationImport"];
export type ConfigurationImported = Schemas["ConfigurationImported"];
export type MatchingTable = Schemas["MatchingTable"];
export type MatchingTableColumn = Schemas["MatchingTableColumn"];
export type MatchingTableList = Schemas["MatchingTableList"];
export type MatchingTableRemoved = Schemas["MatchingTableRemoved"];
export type MatchSetWaiting = Schemas["MatchSetWaiting"];
export type MatchingUpload = Schemas["MatchingUpload"]; // Stage 15e-1: files for an upload data source
export type MatchingUploadList = Schemas["MatchingUploadList"];
export type MatchingUploadStatus = MatchingUpload["status"];
export type MatchSetCard = Schemas["MatchSetCard"];
export type MatchSetLibrary = Schemas["MatchSetLibrary"];
// Stage 16c: the ERP's answers for a journal, and file extracts for an ERP without a connector.
export type ErpPosting = Schemas["ErpPosting"];
export type ErpPostingList = Schemas["ErpPostingList"];
export type JournalExtract = Schemas["JournalExtract"];
export type JournalExtractDetail = Schemas["JournalExtractDetail"];
export type JournalExtractList = Schemas["JournalExtractList"];
export type JournalExtractWaiting = Schemas["JournalExtractWaiting"];
export type ExtractTotals = Schemas["ExtractTotals"];
// Stage 16d-1: comments and links on a journal.
export type JournalComment = Schemas["JournalComment"];
export type JournalCommentList = Schemas["JournalCommentList"];
export type JournalLink = Schemas["JournalLink"];
export type JournalLinkList = Schemas["JournalLinkList"];
