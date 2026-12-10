# Working on this repository with Claude Code

This is a month-close platform for a GOAT/StockX-style marketplace: BlackLine-level transaction matching and journal entry, on Databricks (a Databricks App with Lakebase, and Lakeflow Jobs), developed locally on Docker Compose. [README.md](README.md) explains the layout, and [docs/plan/ROADMAP.md](docs/plan/ROADMAP.md) is the plan with its changelog.

**Start every session with the resume note,** [docs/stages/stage-1b-next-steps.md](docs/stages/stage-1b-next-steps.md). It says what is signed off, what is waiting for the owner, and what comes next.

## Standing rules from the project owner

These apply to every session, local or in the cloud.

1. **Stage-gated delivery.** Build one stage, or one part of a stage, fully. Run every suite its gate runs, then `make gate-N`, which writes `docs/stages/stage-N-report.md`.
   - Then go on to the next part. On 2026-12-09 the owner said "keep building without stopping at gates".
   - A gate that fails is fixed and run again before the next part starts.
   - The owner reads the reports when convenient, and a sign-off can cover several parts.
2. **Plans are approved automatically.** After writing a stage's plan, start building it.
3. **No new third-party package without the owner's approval.** List a package you want under "Needs your decision" in the stage summary, and build what doesn't need it until it is approved.
   - Approved so far: `openpyxl` (and `et-xmlfile` with it), and `psycopg[binary]` in the engine.
   - Approved on 2026-12-09: the UI's packages listed in [docs/stages/stage-9-plan.md](docs/stages/stage-9-plan.md), with what they bring, and Node.js LTS to build and test them.
   - Approved on 2026-12-10, for the redesigned UI (Closewise, [docs/stages/stage-14-plan.md](docs/stages/stage-14-plan.md)): Mantine and AG Grid Community, with what they bring.
   - Approved on 2026-12-10, where the work needs them: the Inter typeface and the Tabler icons.
   - Not approved: `defusedxml`.
4. **Commit and push at good checkpoints.** On 2026-12-07 the owner delegated this: "you own the project end to end, whenever is a good time to commit you can".
   - Commit and push to the session's branch, without asking, whenever the work is at a good point: a part built with its tests passing, before a long run, or before handing back.
   - Secrets, `reports/` and `research_notes/` never go in.
5. **The research stays private.** `reports/` and `research_notes/` are kept out of this public repository.
6. **Don't mark the policy sheet "Confirmed"** ([docs/domain/policy-sheet-status.md](docs/domain/policy-sheet-status.md)).
7. **ADR status lines stay "proposed with Stage N".** The stage's sign-off document records the acceptance.
8. **Leave wording polish for the end.** The plain-English style pass, and American against British spelling, wait until the whole app is near the finish line.
9. **The Spark rule compiler stays unwritten** in these sessions. Build what doesn't need it (the stand-in, reference engines and samples are the pattern).
10. **If a safety classifier refuses an action,** don't pursue the same outcome another way, and don't reproduce the refused content.
11. **Secrets live in the gitignored `.local/secrets`** (`make secrets`). The app holds no object-store keys.
12. **Docker housekeeping.** On the owner's Mac, don't prune Docker's global build cache (other projects share it), and don't touch Docker Desktop's Group Containers folder.
   - In a cloud session the disk is a fixed allowance and the cache is this project's alone. On 2026-12-09 the owner approved pruning it there when the disk runs short ("Always take necessary actions and go ahead"): each gate's cold bring-up adds several GB of it.
13. **No `brew trust` of the Databricks tap** without the owner's go-ahead. It is needed for the Databricks CLI in Stage 10.
14. **The data is sample data.** It is not the owner's accounting until the real inputs arrive ([docs/domain/stage-6-inputs.md](docs/domain/stage-6-inputs.md) and [docs/domain/stage-7-inputs.md](docs/domain/stage-7-inputs.md)).

## What runs where

Each tier needs more than the one before it:

1. **Python only:** `make lint typecheck test-unit test-reference`.
2. **Java 21 as well:** the host Spark tests, `make test-spark`.
3. **Docker:** the app and platform suites, `make test-app test-platform`, against the test Postgres (`compose.test.yaml`).
4. **Docker with about 10 GB of memory:** the full stack (`make up`), the end-to-end suite (`make test-e2e`) and the gates (`make gate-N`).

**The UI (Stage 9) needs Node.js 26** (Homebrew's `node`, or `tools/install_node.sh`):
- `make ui-check ui-test ui` checks, tests and builds it;
- building the app's images (`make app-dist`, `make up`) builds it too, so tier 4 needs Node as well;
- the browser suite, `make ui-e2e`, runs in the pinned Playwright image against a running stack.

**Where this was built.** The gates were calibrated on an Apple Silicon Mac with Docker Desktop: `make bootstrap` uses Homebrew, and the gate keeps the Mac awake with `caffeinate`.

**In a new environment,** check what it can run, starting with tier 1. The CI workflow (`.github/workflows/ci.yml`) runs the same targets on Ubuntu.

**Fresh stacks.** Run the end-to-end suite on a fresh stack (`make down-v`, then `make up`, then `make test-e2e`), as each gate's cold bring-up does. The journaling stand-in's pins and the closed sample periods stay in the stack's volumes between runs.
