// The UI's entry (Stage 9a): a browser without what the UI needs gets the update page; any other gets the app.
// Stage 14: Mantine's styles, then Closewise's (the frame, and the few classes of the UI's own). Stage 14d: Inter, served
// from the app itself (the content security policy's font-src 'self'), each script's subset loaded when a page needs it.
import "@fontsource-variable/inter";
import "@mantine/core/styles.css";
import "@mantine/notifications/styles.css";
import "./styles/app.css";
import "./styles/closewise.css";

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
