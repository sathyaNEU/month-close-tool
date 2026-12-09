// The UI's entry (Stage 9a): a browser without what the UI needs gets the update page; any other gets the app.
import "./styles/index.scss";

import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";

import { queryClient } from "./api/queries";
import { createRouter } from "./app/routes";
import { AppTheme } from "./app/theme";
import { Unsupported } from "./pages/Unsupported";
import { missingFeatures } from "./support";

const root = document.getElementById("root");
if (root === null) throw new Error("the page has no #root element");
const missing = missingFeatures();
createRoot(root).render(
  <StrictMode>
    <AppTheme>
      {missing.length > 0 ? (
        <Unsupported missing={missing} />
      ) : (
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={createRouter()} />
        </QueryClientProvider>
      )}
    </AppTheme>
  </StrictMode>,
);
