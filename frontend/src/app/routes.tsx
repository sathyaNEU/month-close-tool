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
            path: "journals/:id",
            lazy: async () => ({ Component: (await import("../pages/journals/JournalDetail")).JournalDetail }),
          },
          {
            path: "journals/:id/edit",
            lazy: async () => ({ Component: (await import("../pages/journals/JournalEditor")).EditJournal }),
          },
          {
            path: "approvals",
            lazy: async () => ({ Component: (await import("../pages/approvals/Approvals")).Approvals }),
          },
          { path: "*", lazy: async () => ({ Component: (await import("../pages/NotFound")).NotFound }) },
        ],
      },
    ],
  },
];

export const createRouter = () => createBrowserRouter(routes);
