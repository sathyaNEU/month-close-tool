// The UI's addresses (Stage 9a). Every page but the frame loads on demand, so the first load stays small.

import { createBrowserRouter, type RouteObject } from "react-router";

import { Loading } from "../components/common";
import { RouteError } from "../pages/RouteError";
import { Shell } from "./Shell";

export const routes: RouteObject[] = [
  {
    path: "/",
    element: <Shell />,
    errorElement: <RouteError />,
    hydrateFallbackElement: <Loading />,
    children: [
      {
        errorElement: <RouteError />,
        children: [
          { index: true, lazy: async () => ({ Component: (await import("../pages/Home")).Home }) },
          {
            path: "journals",
            lazy: async () => ({ Component: (await import("../pages/journals/JournalList")).JournalList }),
          },
          {
            path: "journals/new",
            lazy: async () => ({ Component: (await import("../pages/journals/JournalEditor")).NewJournal }),
          },
          {
            path: "journals/import",
            lazy: async () => ({ Component: (await import("../pages/journals/ImportPage")).ImportPage }),
          },
          {
            path: "journals/imports/:importId",
            lazy: async () => ({ Component: (await import("../pages/journals/ImportPage")).ImportRecordPage }),
          },
          {
            path: "journals/:id",
            lazy: async () => ({ Component: (await import("../pages/journals/JournalDetail")).JournalDetail }),
          },
          {
            path: "journals/:id/edit",
            lazy: async () => ({ Component: (await import("../pages/journals/JournalEditor")).EditJournal }),
          },
          {
            path: "recurring",
            lazy: async () => ({ Component: (await import("../pages/journals/RecurringPage")).RecurringPage }),
          },
          {
            path: "journaling", // Stage 16e-3: the journaling definitions
            lazy: async () => ({ Component: (await import("../pages/journaling/DefinitionsPage")).DefinitionsPage }),
          },
          {
            path: "journal-rules", // Stage 16b-3
            lazy: async () => ({ Component: (await import("../pages/journals/RulesPage")).RulesPage }),
          },
          {
            path: "journal-rules/:ruleId",
            lazy: async () => ({ Component: (await import("../pages/journals/RulesPage")).RulePage }),
          },
          {
            path: "batches",
            lazy: async () => ({ Component: (await import("../pages/batches/BatchesPage")).BatchesPage }),
          },
          {
            path: "batches/:batchId",
            lazy: async () => ({ Component: (await import("../pages/batches/BatchDetail")).BatchDetail }),
          },
          {
            path: "approvals",
            lazy: async () => ({ Component: (await import("../pages/approvals/Approvals")).Approvals }),
          },
          {
            path: "periods",
            lazy: async () => ({ Component: (await import("../pages/close/PeriodsPage")).PeriodsPage }),
          },
          {
            path: "close",
            lazy: async () => ({ Component: (await import("../pages/close/ChecklistPage")).ChecklistPage }),
          },
          { path: "flux", lazy: async () => ({ Component: (await import("../pages/close/FluxPage")).FluxPage }) },
          // Stage 15c: Transaction Matching
          {
            path: "matching",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchSetsPage")).MatchSetsPage }),
          },
          {
            path: "matching/sets",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchSetsPage")).MatchSetsPage }),
          },
          {
            path: "matching/sets/new",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchSetBuilder")).NewMatchSet }),
          },
          {
            path: "matching/sets/:configId",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchSetPage")).MatchSetPage }),
          },
          {
            path: "matching/sets/:configId/new",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchSetBuilder")).NextMatchSetVersion }),
          },
          {
            path: "matching/sets/:configId/edit",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchSetBuilder")).EditMatchSetVersion }),
          },
          {
            path: "matching/sets/:configId/workspace",
            lazy: async () => ({ Component: (await import("../pages/matching/WorkspacePage")).WorkspacePage }),
          },
          {
            path: "matching/sets/:configId/groups/:groupId",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchResultPages")).MatchGroupPage }),
          },
          {
            path: "matching/sets/:configId/items/:itemId",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchResultPages")).MatchItemPage }),
          },
          {
            path: "matching/data-sources",
            lazy: async () => ({ Component: (await import("../pages/matching/DataSourcesPage")).DataSourcesPage }),
          },
          {
            path: "matching/data-sources/new",
            lazy: async () => ({ Component: (await import("../pages/matching/DataSourceBuilder")).NewDataSource }),
          },
          {
            path: "matching/data-sources/:configId",
            lazy: async () => ({ Component: (await import("../pages/matching/DataSourcesPage")).DataSourcePage }),
          },
          {
            path: "matching/data-sources/:configId/new",
            lazy: async () => ({ Component: (await import("../pages/matching/DataSourceBuilder")).NextDataSourceVersion }),
          },
          {
            path: "matching/data-sources/:configId/edit",
            lazy: async () => ({ Component: (await import("../pages/matching/DataSourceBuilder")).EditDataSourceVersion }),
          },
          {
            path: "matching/tables", // Stage 15e-2
            lazy: async () => ({ Component: (await import("../pages/matching/TablesPage")).TablesPage }),
          },
          {
            path: "matching/runs",
            lazy: async () => ({ Component: (await import("../pages/matching/MatchingRunsPage")).MatchingRunsPage }),
          },
          {
            path: "matching/exceptions", // Stage 15b-3
            lazy: async () => ({ Component: (await import("../pages/matching/ExceptionsPage")).ExceptionsPage }),
          },
          {
            path: "reconciliations",
            lazy: async () => ({
              Component: (await import("../pages/close/ReconciliationsPage")).ReconciliationsPage,
            }),
          },
          {
            path: "action-plans", // Stage 17c-1: the entity's plans on required adjustments
            lazy: async () => ({ Component: (await import("../pages/close/ActionPlansPage")).ActionPlansPage }),
          },
          {
            path: "reconciliations/:entityId/:period/:profileId",
            lazy: async () => ({
              Component: (await import("../pages/close/ReconciliationPage")).ReconciliationPage,
            }),
          },
          { path: "ledger", lazy: async () => ({ Component: (await import("../pages/ledger/LedgerPage")).LedgerPage }) },
          {
            path: "tie-outs",
            lazy: async () => ({ Component: (await import("../pages/ledger/TieOutsPage")).TieOutsPage }),
          },
          {
            path: "extracts", // Stage 16c: file extracts for an ERP without a connector
            lazy: async () => ({ Component: (await import("../pages/ledger/ExtractsPage")).ExtractsPage }),
          },
          {
            path: "ledger/lines",
            lazy: async () => ({ Component: (await import("../pages/ledger/LedgerLinesPage")).LedgerLinesPage }),
          },
          {
            path: "runs",
            lazy: async () => ({ Component: (await import("../pages/admin/RunsPage")).RunsPage }),
          },
          {
            path: "delegations",
            lazy: async () => ({ Component: (await import("../pages/admin/DelegationsPage")).DelegationsPage }),
          },
          {
            path: "admin/configurations",
            lazy: async () => ({ Component: (await import("../pages/admin/ConfigurationsPage")).ConfigurationsPage }),
          },
          {
            path: "admin/configurations/move", // Stage 16a: export and import
            lazy: async () => ({
              Component: (await import("../pages/admin/ConfigurationTransferPage")).ConfigurationTransferPage,
            }),
          },
          {
            path: "admin/configurations/:resource/new",
            lazy: async () => ({ Component: (await import("../pages/admin/ConfigEditor")).NewConfiguration }),
          },
          {
            path: "admin/configurations/:resource/:configId",
            lazy: async () => ({ Component: (await import("../pages/admin/ConfigurationPage")).ConfigurationPage }),
          },
          {
            path: "admin/configurations/:resource/:configId/new",
            lazy: async () => ({ Component: (await import("../pages/admin/ConfigEditor")).NextConfigVersion }),
          },
          {
            path: "admin/configurations/:resource/:configId/edit",
            lazy: async () => ({ Component: (await import("../pages/admin/ConfigEditor")).EditConfigVersion }),
          },
          {
            path: "admin/access",
            lazy: async () => ({ Component: (await import("../pages/admin/AccessPage")).AccessPage }),
          },
          {
            path: "admin/access-reviews",
            lazy: async () => ({ Component: (await import("../pages/admin/AccessReviewsPage")).AccessReviewsPage }),
          },
          {
            path: "admin/personal-data",
            lazy: async () => ({ Component: (await import("../pages/admin/PersonalDataPage")).PersonalDataPage }),
          },
          {
            path: "admin/access-reviews/:reviewId",
            lazy: async () => ({ Component: (await import("../pages/admin/AccessReviewsPage")).AccessReviewPage }),
          },
          {
            path: "admin/audit",
            lazy: async () => ({ Component: (await import("../pages/admin/AuditPage")).AuditPage }),
          },
          { path: "*", lazy: async () => ({ Component: (await import("../pages/NotFound")).NotFound }) },
        ],
      },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
