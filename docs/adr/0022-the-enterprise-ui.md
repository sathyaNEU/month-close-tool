# ADR-0022: the enterprise UI

Status: proposed with Stage 9a, extended with Stages 9b and 9c. Date: 2026-12-09. Implements the first part of Stage 9 as planned in [stage-9-plan.md](../stages/stage-9-plan.md): the UI's frame, home page, journals, editor and approvals inbox, and what the API adds for them. The plan's decisions stand; this records how they were built and where the build differs.

## Context

The product is a Databricks App companies install into their own workspace, for 10,000+ users, so the UI is what customers judge it by. On 2026-12-09 the owner approved the plan's packages with Node.js LTS. Facts that shaped the build:

- **TypeScript 7.0 is the native compiler.** typescript-eslint (8.75) supports TypeScript below 6.1, and openapi-typescript (7.13) supports 5.x.
- **eslint-plugin-jsx-a11y 6.10.2** declares ESLint up to 9, but works with ESLint 10: its rules fired as expected in a trial.
- **npm 11 runs no install scripts unless approved.** Carbon's packages carry an install script that sends IBM usage telemetry, and Carbon's styles depend on the IBM Plex font packages.
- **`crypto.randomUUID` exists only on secure origins.** The browser suite reaches the app over plain HTTP inside Docker, as a customer's proxy might.
- **The Apps proxy authenticates every request**, files included, so the UI needs no login of its own.

## Decision

1. **One app, one origin.** The UI is a single-page app built to static files that the FastAPI app serves beside `/api/v1`.
   - The app serves it from its 404 handler, so it never shadows a route.
   - Hashed assets are cached for a year, and `index.html` is revalidated.
   - Every UI response carries a content security policy that allows only this origin: no inline scripts or styles, no other hosts, no framing.
   - `tools/build_dist.py` copies the build into the app's wheel and checks it there byte for byte, so both artifacts carry it and a Databricks App needs no Node.js.
2. **The stack.**
   - React 19, TypeScript 5.9 in strict mode, built with Vite 8, and IBM Carbon (`@carbon/react`), with the IBM Plex fonts bundled, never from IBM's CDN.
   - TanStack Query for server state, and React Router 8 with each page loaded on demand.
   - TanStack Table and Virtual stay approved but unused: 9a's lists are paged and filtered on the server, and Carbon's table covers them. 9b's grids may use them.
   - ESLint 10 with typescript-eslint's strictest type-checked rules and jsx-a11y's strict rules, with an npm override for jsx-a11y's peer range.
   - Vitest with Testing Library for unit and component tests.
3. **Money is exact end to end.** Every integer named `*_minor` is an amount in minor units.
   - The client reads those fields from the JSON's source text into `BigInt`, and writes `BigInt`s back as raw JSON numbers (`JSON.rawJSON`).
   - It formats exact decimal strings with `Intl.NumberFormat`.
   - The generated types make the same fields `bigint`.
   - A browser without the source-text reviver, `JSON.rawJSON` or exact decimal formatting gets a page asking for an update, never a rounded amount.
4. **The API's contract for the UI.**
   - The responses the UI reads are described in the OpenAPI document (`close_app/api_models.py`) without changing what is sent; a test checks real answers against the descriptions. `tools/gen_openapi.py` snapshots the document, the UI's types are generated from it, and both have drift checks.
   - Additions:
     - `whoami` lists the actions held in each scope;
     - `GET /journals` pages by a keyset cursor bound to the caller and the filters, and filters on `mine` and `awaiting=me`, by the approve step's own rules;
     - `GET /journal-setup` gives an editor the active templates, chart, dimensions and currency exponents;
     - each journal answer lists the actions the caller may take now (`allowed_actions`).
   - The server still checks every request.
5. **A people directory.** Migration 0009 adds `people`: the latest email and display name the proxy sent for each user id, written once per change per process. `GET /people` names the caller and anyone with a role in the caller's entities or at `GLOBAL`. Rows are never deleted, because the history still names people who left.
6. **Requests.**
   - Every POST carries an idempotency key made from `crypto.getRandomValues`, so it works on any origin, and the client's retries reuse it.
   - A busy 503 is retried after its `Retry-After`; a request with no answer is retried when that is safe.
   - Errors are RFC 9457 problems, shown as what happened and what to do, with the request id as a reference.
7. **Preferences only.** The browser keeps the theme and the working entity and period, nothing else.
8. **Accessibility: WCAG 2.2 AA.**
   - Every page the browser suite visits in Chromium is checked with axe, and a serious or critical finding fails.
   - Firefox and WebKit run the smoke flows without axe: Firefox's content process segfaulted under axe in Playwright's Firefox build, and axe's rules read the page's structure.
9. **The browser suite runs in the official Playwright image**, pinned by digest and matching `@playwright/test`, on the stack's Docker network. Chromium, Firefox and WebKit are then the same on a Mac, in a cloud container and on GitHub's runners, with nothing installed on the host.
10. **The toolchain.**
    - Node.js 26, the active LTS line, builds and tests the UI: from Homebrew on a Mac, from a checksum-pinned download in CI (`tools/install_node.sh`, so no third-party action is added).
    - npm installs exactly the lockfile with install scripts off, and `IBM_TELEMETRY_DISABLED` is set as well.

## Consequences

- **Building the app's images now needs Node.js** (`make app-dist` builds the UI). Tiers 1 to 3 don't.
- **The UI follows the API's descriptions.** A route the UI reads that changes its answer fails the contract test or the drift check before the UI breaks.
- **Carbon's full stylesheet is 110 KiB gzipped.** It loads once and is cached; importing only the components used would shrink it.
- **Open for 9c:** governance and administration, which may need more described responses and paged lists.

## Stage 9b: the close's screens

9b adds periods, the checklist board, flux, the ledger, journal imports, batches, the tie-outs and recurring journals ([stage-9b-summary.md](../stages/stage-9b-summary.md)). Decisions 1 to 10 stand. These add to them:

11. **A rejected upload is a problem document.** A journal import or an ERP trial balance that is refused answers 422 with `type`, `title`, the HTTP `status`, `detail` and its `issues`, beside the upload's own fields. The stored record still says "rejected". Before, one answered `"status": "rejected"` and the other had no title.
12. **An amount is always named `*_minor`.** Clients read exactly only the fields so named, and a browser rounds any other number past 2**53. The posting tie-out's sums are `debit_minor` and `credit_minor` (were `debits` and `credits`).
13. **A problem with a file names the file's own line and column.** An import's issues say `amount`, `line_description`, `dim:<dimension>` or `value:<column>`, not the draft's field names, and amounts in messages are in major units with the currency.
14. **Lists are paged on the server.** The batch list joins the journal list: summaries, newest first, by a keyset cursor bound to the caller and the filters. The journal list adds filters by source, import and batch, and for drafts in no batch; migration 0010 indexes journals by import.
15. **What a caller may do comes from the server.** A batch lists its allowed actions as a journal does, by the rules its moves check: any preparer adds their own drafts; the creator submits, cancels and recalls; an approver with the level's authority, who prepared none of it, approves (once a submission) or rejects.
16. **A screen gets a read model when the configuration API doesn't fit it.** `GET /recurring-schedule` gives each active recurring journal's schedule, amount, next due period, the periods due with no journal, and its latest journals, in one read. The definitions stay configurations, changed through maker-checker.
17. **People read the ERP's trial balances; only the integration client sends them.** The tie-outs page shows every upload with its problems and changes nothing.

Consequences of these: the 422 bodies of rejected uploads, the posting tie-out's field names and the batch list's shape changed. The UI and the tests are their only clients so far.
- **Open for 10d:** the UI's path through the Marketplace install, and whether the Apps proxy's host needs anything from the content security policy.

## Stage 9c: governance and administration

9c adds configurations through maker-checker, roles and assignments, delegations, the audit log with its verification, and the journaling and posting runs ([stage-9c-plan.md](../stages/stage-9c-plan.md)). Decisions 1 to 17 stand. These add to them:

18. **A configuration version lists the caller's allowed actions** (edit, submit, approve, reject, activate, retire), by the rules its edit and transitions check: the role where the configuration lives (`GLOBAL` for a global one, every entity for an entity-scoped one), its status, and separation of duties (no author approves or activates it).
19. **A specification is edited as JSON, and the server is its validator.** The editor checks only that the text is JSON; the server checks it against its kind's model and the active configuration on save, and its problems are listed by path. Forms per kind can come later; the API doesn't change for them.
20. **What changed is worked out in the browser, path by path.** Lists of records are matched by the field that names each (an account's code, a template's id), unique within each version, so one added account reads as one addition.
21. **People are found by the server, within what the caller may see.** `GET /people?q=` searches names, emails and ids, among the people the directory already shows the caller; an access administrator sees everyone who has signed in, so a new colleague with no role can be given one.
22. **The audit chain is verified a slice at a time.** `GET /audit-chain/verification` checks up to 50,000 events from a position and hash the caller gives, recomputing every record and link, and answers where it stopped; the browser loops to the head and shows progress. Nothing is stored between slices, and the only thing trusted is the caller's own starting point, which an earlier slice gave it. It needs `audit.read` at `GLOBAL`; the command line's whole check runs the same slices.
23. **The audit log pages newest first** (`before=`), as people read it, beside the oldest-first paging (`after=`) that exports use.
