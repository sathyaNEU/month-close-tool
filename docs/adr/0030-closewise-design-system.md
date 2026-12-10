# ADR-0030: Closewise's design system, on Mantine and AG Grid

Status: proposed with Stage 14a. Date: 2026-12-10. Implements 14a of [stage-14-plan.md](../stages/stage-14-plan.md) ("14a decisions").

## Context

- The UI (Stage 9, ADR-0022) was built on IBM's Carbon.
- On 2026-12-10 the owner set the product's direction: it replaces BlackLine, under a new brand, with a complete redesign that follows standard UI practice. They chose the brand, Closewise, and the libraries, Mantine and AG Grid Community (CLAUDE.md rule 3).
- A close team works in records: journals, items, reconciliations. They sort them, filter them, sum what they select, and export them.
- Accessibility stays a gate: WCAG 2.1 AA, with axe on every page in the browser suite.

## Decision

- **Mantine draws the product, and AG Grid Community draws grids of records.**
  - Lists people browse, sort and filter are grids: journals, approvals, batches, a file's journals. Grids load with the pages that use them, not with the shell.
  - Short lists with an action on each row stay plain tables, which keyboards and screen readers work row by row: a batch's journals, the drafts to add, a file's problems.
  - Only the grid modules in use are registered: the rows held in the browser, the column filters and cell classes. In development, AG Grid's validation reports any feature a screen uses whose module is missing.
- **The brand is defined in one file,** `frontend/src/app/brand.ts`.
  - A palette of a deep teal brand colour and a slate support colour.
  - Status colours defined once, so a matched item, an approved journal and a certified reconciliation read alike in every module.
  - Light and dark schemes from the same tokens.
  - The system font stack until a typeface is chosen.
- **The theme enforces contrast, not each page.** Mantine's own colours put text below 4.5:1 in places: its teal badges, its red buttons, its error and dimmed text.
  - A CSS-variables resolver moves each such colour until it reads at AA: tints, filled and outline colours, error and dimmed text.
  - A unit test holds every colour of the theme to that.
  - A grid paints a hovered row on a layer of its own, which no element's background reports. The browser suite reads that row's contrast from the screen's pixels.
- **The shell.**
  - A top bar holds the mark, the entity and period the pages work in, and the person's menu.
  - The navigation is grouped by module, each entry shown only to whoever may use it.
  - A module of one page is a link. A module of several folds open, as a button the keyboard reaches, and starts open when it holds the page shown.
- **One way to build a page**, from shared blocks:
  - the page header: crumbs, title, status and actions;
  - panels, facts (label and value pairs) and stat cards;
  - the status badge, a notice that can be closed, and the record table;
  - an accessible file picker: a real, labelled file input;
  - DataGrid.

  Empty, loading and error states are the same everywhere.
- **Carbon stays for the pages not yet moved,** inside the same theme provider. 14b moves the close's screens, and 14c moves administration and removes Carbon. Carbon's icons stay (approved) until an icon set is chosen.
- **Nothing below the screens changes:** the data layer, the i18n, the API contract.

## Consequences

- The shell's JavaScript is 229.7 KiB gzipped, within its 250 KiB budget. The grid is a separate chunk of 289 KB gzipped, loaded on the first grid page and cached after.
- Both libraries' styles load until 14c removes Carbon's.
- The browser tests find things by role and name, so they moved with the controls:
  - Mantine's dropdown is a combobox whose options open in a list, not a native select;
  - a grid has the role grid, not table;
  - the accessibility check covers only an open Mantine dialog, as it did Carbon's.
- jsdom has no `matchMedia` or `ResizeObserver`, which Mantine reads. The unit tests' setup stubs them.
