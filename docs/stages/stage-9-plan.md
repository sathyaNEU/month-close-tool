# Stage 9 plan: the enterprise UI

The roadmap's Stage 9 is the React and TypeScript frontend. Since 2026-12-07 it serves a different product: an app any company installs from Databricks Marketplace into its own workspace, for 10,000+ users, so the UI is what customers judge it by. It is built and tested entirely on the local stack: no Databricks compute until 10d packages it.

On 2026-12-09 the owner approved the packages below, Node.js LTS and Carbon, and signed off 10a ([stage-10a-signoff.md](stage-10a-signoff.md)). Building started with 9a.

## Decisions

1. **One app, one origin.** The UI is a single-page app built to static files and served by the FastAPI app at `/`, beside the API at `/api/v1`.
   - In a Databricks App, the Apps proxy signs every user in before a request reaches the app (ADR-0021), so the browser never holds a token and there is no login page to build.
   - Locally, Vite's dev server serves the UI and passes `/api` to the local stack, where the dev login stands in for the proxy.
   - One artifact to install, and no cross-origin requests to configure.
2. **The stack** (needs your approval):
   - React with TypeScript in strict mode, built with Vite.
   - **IBM Carbon** (`@carbon/react`) as the design system. It was made for dense enterprise data screens, meets WCAG AA, has a data table, a UI shell and form patterns, and is themeable, so a customer can carry its own brand. Apache-2.0.
   - **TanStack Query** for server state. Every write goes through it with the API's ETag, If-Match and Idempotency-Key contract, and a 503 with Retry-After is retried.
   - **TanStack Table and TanStack Virtual** for large grids: virtualized rows and the API's cursors, never "load everything".
   - React Router for pages, each one loaded on demand.
   - Types generated from the app's OpenAPI document (`openapi-typescript`), with a drift check like the JSON Schema snapshots', so the UI can't call the API wrongly without failing the build.
   - Alternatives considered:
     - Microsoft Fluent UI v9 works too, but looks like Microsoft 365.
     - MUI looks like Material and is less dense.
     - AG Grid sells its enterprise grid features commercially.
3. **Accessibility: WCAG 2.2 AA.** The roadmap said 2.1; 2.2 is current, and it's what procurement asks for in an accessibility conformance report.
   - Keyboard first, with visible focus, screen-reader names and announced live updates (a posting run's progress, say).
   - Every page is checked with axe in the browser tests, and any serious or critical finding fails the gate.
4. **Locales.** Numbers, money and dates go through the browser's `Intl`, which needs no package; money stays in integer minor units until it is displayed. Every string sits in a message catalog from the first page, so translations can come later without touching the screens.
   - **Money is read exactly.** The API sends amounts as JSON integers in minor units, and a browser's `JSON.parse` rounds any integer above 2**53 - 1 without a word. One journal stays under that (it is a 422 otherwise), but a balance summed over a year can pass it for a large ledger in a currency with small units: 2**53 - 1 minor units of IDR is about USD 5.5 billion. So the UI's API client reads amount fields from their source text into `BigInt`, and formats them with `Intl.NumberFormat`, which takes `BigInt`. A test sends 2**60 and gets every digit back.
     - `JSON.parse`'s source-text reviver does this without a package, and every browser we support (decision 8) has it: Chrome and Edge since 114, Firefox since 135, and Safari on macOS and iOS since 18.4, from March 2025 (caniuse and the web-features data, checked on 2026-12-08).
     - A browser without it gets the update page, never rounded amounts, so no parser of our own is needed.
5. **Security.**
   - A content security policy with no inline scripts.
   - Same origin only.
   - No CDN: everything is bundled, because a customer's workspace may block egress.
   - Nothing kept in the browser but UI preferences.
6. **Performance budgets** (gated):
   - the shell's JavaScript at most 250 KB gzipped, with each page split off;
   - lists virtualized and cursor-paged;
   - an interaction answered within 200 ms at the 75th percentile on the local stack.
7. **Packaging.**
   - `frontend/` has its own lockfile.
   - `make ui` builds it, and `tools/build_dist.py` puts the built files into both app artifacts, so the Databricks App needs no Node.js when it deploys.
   - Node.js LTS joins the toolchain (`tools/versions.lock`, `make check-versions`), and CI gets a UI job.
8. **Supported browsers:** the current and previous major versions of Chrome, Edge, Firefox and Safari on macOS and iOS, and the current Firefox ESR, which is what enterprise browser policies usually allow.
   - A browser without something the UI needs, such as the source-text reviver, gets a page asking for an update instead of a UI that could mislead. A test checks that page.

## Three parts, each with its own gate

- **9a: the shell and journals.**
  - The frame: header, navigation by role, and an entity and period switcher. Who you are, from `/whoami`. Problem details shown as people need them (what to fix, not a status code). The API client.
  - Home: my tasks, my approvals, and where each period stands.
  - Journals: a list with filters and cursor paging; the detail with lines, history, approvals and attachments; a template-driven editor with the lines in a grid; submit, approve, reject and recall.
  - The approvals inbox.
- **9b: the close.**
  - Periods: soft close, close, lock and reopen, with reasons.
  - The close checklist as a board: tasks, assignees, due dates, prepare, review, send back, reopen, and checks with their evidence.
  - The flux review with its explanations.
  - The ledger: balances, the roll-forward, and drill-down to journal lines.
  - ERP uploads and the tie-out; batches; imports with their issues; recurring journals.
- **9c: governance and administration.**
  - Configurations, maker-checker: drafts with their validation issues, the difference between versions, and approve, activate and retire.
  - Roles and assignments; delegations.
  - The audit log, with its verification.
  - Journaling and posting runs.
- **Later, with the Spark rule compiler:** the roadmap's match workbench, exceptions and rule builder with simulation. They need matching results the engine doesn't produce yet (rule 9).

## Gate 9a (outline)

- **Static checks:** `tsc --noEmit`, ESLint (with the accessibility rules), and the OpenAPI types drift check.
- **Tests:** component tests (Vitest and Testing Library).
- **The browser suite:** Playwright on a fresh local stack, following the same flows as the Python end-to-end suite, with axe on every page. It runs in Chromium, and its smoke flows also run in Firefox and WebKit.
- **The bundle budget.**
- **The app serves the built UI,** and the artifact holds it.
- **Regression:** every 10a step.

## Decided on 2026-12-09

1. **The packages** (rule 3), approved. Versions are pinned in `frontend/package-lock.json` when the work starts, and `npm audit` and trivy run on them in the gate.

   | Used for | Packages, with the latest version on npm on 2026-12-08 | Licence |
   |---|---|---|
   | The app (shipped) | `react` 19.3.1, `react-dom` 19.3.1, `react-router` 8.5.3 | MIT |
   | | `@carbon/react` 1.122.1 (with its styles and icons) | Apache-2.0 |
   | | `@tanstack/react-query` 5.108.6, `@tanstack/react-table` 9.3.1, `@tanstack/react-virtual` 3.14.32 | MIT |
   | Building | `typescript` 7.0.2 | Apache-2.0 |
   | | `vite` 8.4.1, `@vitejs/plugin-react` 6.3.1, `sass` 1.108.2 (Carbon's styles) | MIT |
   | | `openapi-typescript` 7.13.0 | MIT |
   | Checking | `eslint` 10.16.0, `typescript-eslint` 8.75.0, `eslint-plugin-react-hooks` 7.1.1, `eslint-plugin-jsx-a11y` 6.10.2 | MIT |
   | Testing | `vitest` 5.1.2, `jsdom` 31.0.1, `@testing-library/react` 16.3.3, `@testing-library/user-event` 14.6.14, `@testing-library/jest-dom` 8.0.0 | MIT |
   | | `@playwright/test` 1.65.2 | Apache-2.0 |
   | | `@axe-core/playwright` 4.14.1 | MPL-2.0 (tests only, never shipped) |

   They bring a few hundred transitive npm packages, as any React toolchain does. Only the first block ships to customers.
2. **Node.js 26** in the toolchain, the active LTS line since 2026-10-28 and supported until 2029-04-30, for building and testing the UI. The deployed app doesn't run it.
3. **Carbon,** as recommended.
