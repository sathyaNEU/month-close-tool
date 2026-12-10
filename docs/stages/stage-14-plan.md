# Stage 14 plan: Closewise, the design system and the shell

On 2026-12-10 you set the platform's direction: it replaces BlackLine, so it needs every BlackLine feature, through the UI and through an API, and the UI gets a complete redesign under a new brand. You chose the brand, **Closewise**; the libraries, **Mantine** and **AG Grid Community** (approved); and the order: this stage first, then each module rebuilt to parity in the new design, Transaction Matching first ([stage-15-plan.md](stage-15-plan.md)). The parity analysis that orders the modules after it is [docs/plan/blackline-parity.md](../plan/blackline-parity.md).

## What this stage starts from

- **The UI** (Stage 9) is React and TypeScript on IBM's Carbon: 43 components, 36 of them built from Carbon's. Its data layer (TanStack Query, the generated OpenAPI types, the ETag, If-Match and Idempotency-Key contract) and its i18n stay; only what draws the screens changes.
- **Its shape follows how the platform was built,** stage by stage: Journals, Batches, Recurring journals, Approvals, a Close section, Delegations and Administration. Match sets, pass rules, data sources and automated journal definitions are edited as JSON under Administration.
- **The browser suite** (40 tests in Chromium, the smoke flows in Firefox and WebKit, axe on every page) finds things by role and accessible name, so most of it survives a change of library.

## Three parts

- **14a, the design system and the shell.** The theme and brand; the shell with navigation by module; the shared building blocks; Home as a dashboard; then Journals, the approvals inbox, batches, imports and recurring journals moved onto them.
- **14b, the close's screens.** Periods, the close checklist (Task Management), flux (Variance Analysis), account reconciliations, the ledger and tie-outs, runs.
- **14c, administration, and Carbon removed.** Access, groups, access reviews, delegations, the audit log, personal data, configurations; Carbon and its styles taken out; the gate.

## 14a decisions

1. **The brand.** Closewise: a wordmark and a mark drawn in SVG, a palette of one deep brand colour, a support colour and an accent, with the status colours (matched, open, late, exception, approved, rejected) defined once. Light first; a dark scheme from the same tokens. The system font stack until you choose a typeface (below).
2. **Mantine for the components, AG Grid for the grids.** Mantine's theme carries the tokens. Every grid of records (journals, items, reconciliations, groups, audit events) is AG Grid with one Closewise theme: sorting, filtering, column choice, pinned columns, row selection with live sums where amounts are selected, and CSV export. Grids load on the pages that use them, not with the shell.
3. **The shell, by module, as a close team works:** a top bar (the mark, a global search, the entity and period in context, notifications, the person's menu) and a left navigation grouped by module: Home, Reconciliations, Matching, Journals, Tasks, Variance Analysis, Reports, and Administration, each showing only what the person's roles allow. Modules not built yet don't show.
4. **One way to build a page:** a page header with breadcrumbs, title, status and actions; list pages as filters over a grid; detail pages as a header, a summary and tabs; builders (match sets, rules, AJDs, templates) as forms with sections, in place of JSON. Empty, loading and error states are the same everywhere.
5. **Accessibility stays a gate:** WCAG 2.1 AA, axe on every page, keyboard use of every grid and dialog.
6. **The same data layer and contract:** no change to the API for the redesign itself; the browser suite moves screen by screen.

## Gate 14a (outline)

- Static checks, unit and component tests, the bundle budget (raised for AG Grid, which loads only with grid pages).
- The browser suite on the moved screens, with axe, in Chromium; its smoke flows in Firefox and WebKit.
- Regression: every earlier gate's steps.

## Needs your decision

1. **A typeface.** The system font stack works everywhere. A web font (Inter, from its own package, open-source) would make the brand more distinct; it is a new package, so it waits for your approval.
2. **Icons.** The redesign keeps Carbon's icon set (approved, Apache 2.0) for now. Tabler Icons (MIT) would suit Mantine's look better; a new package, so it waits for your approval.
