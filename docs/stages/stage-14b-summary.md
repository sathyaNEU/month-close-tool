# Stage 14b summary: the close's screens in the new design

## What this part delivers

The second part of Stage 14 ([stage-14-plan.md](stage-14-plan.md)): the close's screens move onto Closewise's design system ([ADR-0030](../adr/0030-closewise-design-system.md)), built from the blocks 14a made. Nothing in what they do changes.

- **Periods** (Task Management): each period with its dates, status, last change, evidence pack and moves. A reopen asks for its reason in a dialog.
- **The close checklist** (Task Management): the close's progress, then a board of three columns (to prepare, to review, done), each task a card with its kind, due date, preparer and what it waits for.
  - A task opens in a dialog: its facts, instructions, evidence, reassignment, a history timeline, and the moves open to the person.
  - The due date is labelled as a due date; the old screen called it the accounting date.
- **Flux** (Variance Analysis): the count of changes explained and still needed, then each account's change with its explanation. The reviewer's sign-off sits in the page's header.
- **Account reconciliations:**
  - the list: counts by status and risk as cards, the supporting-balances run, filters, and the reconciliations on the grid;
  - a reconciliation: its status and risk, four balance cards (GL, supporting, items, the unexplained difference, which turns red outside the tolerance), the supporting balance, the items with their ages, adding an item and reassigning. Beside them are the profile and the history.
- **The ledger** (Reporting): the trial balance with its totals and a link from each account to its posted lines on the grid, and the roll-forward across a range of periods.
- **The tie-outs** (Reporting): the GL against the ERP, each ERP upload with its problems, and posting against the ledger.
- **Runs** (Reporting): journaling and posting runs, each with a short explanation and the button to start one.
- **The people picker** (granting, delegating, reassigning) is a searchable Mantine dropdown: the server searches, and the person chosen stays shown when a later search doesn't find them.
- **Grids and tables:**
  - grid cells centre on the row;
  - a status badge in a table keeps its whole label, where it had been cut to "Refu…".
- **The browser tests follow:**
  - The check for whether the stack has a period read native `<option>` elements, which Mantine's dropdown doesn't render until it opens. The flux and ledger tests would have skipped silently. A new helper opens the dropdown and reads the periods it offers.
  - The reconciliation item's kind is chosen from the new dropdown.
  - The ledger's lines are found on the grid.
  - The task dialog's facts are found by the shared facts block.

What remains on Carbon is administration (14c) and the signed-out page.

## Results

Run on the design server against a mock of the API, while the shared gate run (9c to 13c) held the stack:

- Static checks clean (typecheck, ESLint, the gate runner's ruff and mypy); 56 unit tests pass.
- Axe passes on every 14b page in light and dark: periods (and its reopen dialog), the checklist (and a task's dialog), flux (and its explain dialog), the reconciliations list, a reconciliation, the ledger (both tabs) and an account's lines, the tie-outs (all three tabs), and runs (both tabs). The browser tests' own selectors find what they look for on each.
- The shell's JavaScript is 229.6 KiB gzipped, within its 250 KiB budget.

Gate 14b (`make gate-14b`) is defined: every 14a step as regression, and 14b's criteria. It runs on a fresh stack with gate 14a once the shared run frees the stack.
