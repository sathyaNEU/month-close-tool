# Stage 14a summary: Closewise's design system, the shell, and Journal Entry redesigned

## What this part delivers

The first part of Stage 14 ([stage-14-plan.md](stage-14-plan.md), "14a decisions" and "Gate 14a"), recorded in [ADR-0030](../adr/0030-closewise-design-system.md). On 2026-12-10 you asked for a complete redesign under a new brand. This part builds the design system and the frame, and moves Journal Entry onto them.

- **The brand: Closewise.**
  - The mark and wordmark, drawn in SVG.
  - A deep teal brand colour and a slate support colour.
  - Status colours defined once for every module. Done is teal, waiting on someone is blue, being worked is gray or cyan, needs attention is red or orange, finished without effect is dark.
  - Light and dark schemes from the same tokens, and the system's fonts.
- **Contrast is the theme's job, not each page's.**
  - Mantine's own colours fall below WCAG AA in places: its teal badges (4.3:1), its red buttons (3.9:1), its error text (3.3:1), its dimmed text (3.3:1), and the dark scheme's filled teal (3.0:1).
  - The theme moves each until it reads at 4.5:1, and a unit test holds every colour of the theme to that.
- **The shell.**
  - A top bar holds the mark, the entity and period the pages work in, and your menu (theme, sign-out).
  - The navigation is grouped by module, as a close team works: Home, Account Reconciliations, Journal Entry, Task Management, Variance Analysis, Reporting and Administration. Each entry shows only to whoever may use it.
  - A module of one page is a link. A module of several folds open, as a button the keyboard reaches, and starts open on the page shown.
- **Home is a dashboard:**
  - what waits for your approval, your drafts, the close's progress and the open periods, each a card that leads to it;
  - your tasks, the periods, your reminders and where your access comes from.
- **Journal Entry, every screen:**
  - the journals list on the grid, with sorting and column filters;
  - the journal page: its status and actions in the header, the lines with their totals, the documents, and beside them the summary, the approvals and a history timeline;
  - the editor: the header fields, a searchable account on each line, the totals and balance live, and every refusal shown where it applies;
  - the approvals inbox on the grid;
  - batches, with the list on the grid, and a batch's journals and the drafts to add as tables with an action on each row;
  - imports: an accessible file picker, problems listed by line and column, and the import's record;
  - recurring journals.
- **Shared building blocks**, so every module reads alike:
  - the page header: crumbs, title, status and actions;
  - panels, facts (label and value pairs) and stat cards;
  - the status badge and a notice that can be closed;
  - the record table, for short lists with an action on each row;
  - the file picker, and DataGrid for lists to browse.

  The problem notice, the loading state and the pager moved too, so the pages not yet moved use them already.
- **The grid's weight.** Only the grid modules in use are registered, which cut its chunk from 375 to 289 KB gzipped. In development, AG Grid's validation names any feature a screen uses whose module is missing, and it found one, which is now registered.
- **The browser tests follow the new controls:**
  - helpers for Mantine's dropdowns, which open a list of options rather than a native select;
  - a helper for the folding navigation;
  - grids found as grids;
  - the axe check scoped to an open Mantine dialog;
  - a hovered row's contrast read from the screen's pixels, since the grid paints the hover on a layer of its own.

Carbon stays for the screens 14b and 14c move: the close's screens, then administration, after which Carbon is removed.

## Results

Run on the design server, against a mock of the API, while the shared gate run (9c to 13c) held the stack:

- Static checks clean: the typecheck, ESLint's strict type-checked and accessibility rules, and the gate runner's ruff, mypy and tests.
- 56 unit tests pass, among them the theme's contrast for every colour.
- Axe passes on every moved page in light and dark: Home, the journals list, the journal page (pending and approved), the editor (empty, filled and refusing), the approvals inbox, batches and a batch, imports, and recurring journals. It also passes with the reject, cancel and new-batch dialogs open.
- The shell's JavaScript is 229.7 KiB gzipped, within its 250 KiB budget. The grid loads with the pages that use it.

Gate 14a (`make gate-14a`) is defined: every 13c step as regression, and 14a's criteria. It runs on a fresh stack once the shared run frees it, and writes [stage-14a-report.md](stage-14a-report.md).

## Needs your decision

1. **A typeface.** The system font stack works everywhere. A web font such as Inter (open source, its own package) would make the brand more distinct, but it is a new package.
2. **Icons.** The redesign keeps Carbon's icon set (approved, Apache 2.0) for now. Tabler Icons (MIT) suit Mantine's look better, but they are a new package.
