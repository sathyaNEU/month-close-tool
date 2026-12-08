## What this part delivers

On 2026-12-07 you set a new goal: a product any company installs from Databricks Marketplace into its own workspace, for 10,000+ users. You set up a development workspace and asked to start building the app in the recommended order. This part runs the app for real on that workspace. The plan is the "10a decisions" in [stage-10-plan.md](stage-10-plan.md), and the decisions are in [ADR-0021](../adr/0021-the-app-and-lakebase-on-databricks.md).

- **The app is a Databricks App on the dev workspace.** It runs on Python 3.12, connects to Lakebase with its own service principal, and goes live only when `/readyz` finds the schema at the app's head. URL: `https://close-dev-<workspace id>.aws.databricksapps.com`.
- **Lakebase Autoscaling**, project `close-dev`. Lakebase Provisioned can no longer be created. The project suspends after 5 idle minutes; its default was 24 hours.
- **No passwords anywhere.**
  - The app mints a Lakebase token for its service principal and renews it on every instance before it expires.
  - The migration job mints one for whoever runs it.
  - A static password is still refused inside an app.
- **The local role design holds on Lakebase.**
  - `close_migrator` owns the `close` schema and every table.
  - The app's service principal is a member of `close_app` only, so it reads and writes data, appends to the audit log, and can't create objects or update or delete audit events.
  - A migration job does the setup and the migrations inside Databricks, as the deploying identity, and checks all of this, the schema version and the audit chain on every run.
- **No jobs yet.** The engine's jobs come with 10b. Until then a run answers 503, and readiness doesn't ask the Jobs API.
- **The first platform admin.** The dev target names your email. The first time you open the app, with no admin existing yet, you become `platform_admin` at `GLOBAL`, once, with an `access.bootstrap` audit event.
- **Deploying, and keeping the cost down.**
  - `tools/databricks_dev.py deploy` builds the artifact, uploads it, makes sure the app has its database, runs the migration job and deploys behind the health check.
  - A running app bills by the hour even when idle, so development stays local and the app runs only for checks.
  - `verify` re-runs the checks for this gate. It starts a stopped app for the check and stops it again afterwards. `start` and `stop` do the rest.

## Results

| Check | Result |
|---|---|
| Migration job on the workspace | 8 of 8 checks: app role in `close_app` only, not in `close_migrator`, no `CREATE` on `close`, can append to the audit log, can't update or delete audit events, `close_migrator` owns every table, schema at 0008, audit chain verifies |
| App on the workspace | deployment SUCCEEDED behind `/readyz`, RUNNING, Lakebase attached as `postgres` |
| New tests | the minter and its refresh; the app's credential choice; optional jobs and the 503; the Lakebase role design on a fresh local database (twice, idempotent); the first-admin bootstrap (once, audited, never while an admin exists, one grant under a race); the artifact's pyproject, the rendered `app.yaml`, the job's parameters and libraries, the result line |
| Security | trivy PASS on both images after upgrading `certifi` and `pyasn1`; pip-audit clean after upgrading three development packages; gitleaks clean |

## Found and fixed while building

1. **Your workspace refused our lock.** Workspaces enforce minimum package versions, and `certifi` 2026.7.22 was under the floor (`>=2026.10.19`), for a critical CVE. The lock now has 2026.11.20.
2. **Two months of new CVEs.** trivy found four high ones in `pyasn1` 0.6.4 (now 0.6.5). pip-audit found advisories in three development-only packages: `filelock` (now 4.3.3), `virtualenv` (now 21.16.0) and `msgpack` (now 1.2.4). All are version bumps of existing dependencies, with no new packages.
3. **Builds behind a TLS-inspecting proxy.**
   - In this cloud session, image builds and trivy could not verify certificates. The gate now keeps the caller's `BUILD_FLAGS` in its cold bring-up, and the trivy image can be overridden (`TRIVY_IMAGE ?=`), so a session can pass images that trust its proxy.
   - On a Mac nothing changes.
4. **The cloud container's `uv` was older than the project's floor** (0.11.32 against 0.12.0). It is upgraded in the container only.
5. **The job's libraries took a `.gitignore`.** `uv build` leaves one in the wheels folder, and the job passed every file there as a library. It now passes wheels only, with a test.
6. **The first gate on Linux.** The gates were calibrated on your Mac; this one ran in the cloud session's Linux container, and five things assumed a Mac.
   - **The report's machine.** It read the CPU and memory with macOS commands, so on Linux it would have shown "?" and 0 GiB. It now reads Linux's own sources. Its Git line now also says whether the tree had uncommitted changes when the run started.
   - **The memory watcher.** It read only cgroup v2 files, and this host is on cgroup v1, so it measured nothing. The verdict already fails when nothing was measured, so it couldn't have passed by mistake, but it couldn't pass at all. It now reads v1's equivalent files when Docker reports cgroup v1, with tests for both layouts.
   - **Homebrew.** `make bootstrap` installed its tools with `brew`, so it failed where there is none. Now it uses Homebrew when there is one; elsewhere uv and Java 21 come from the system's package manager, and `check-versions` verifies them, as before. The bootstrap fingerprint says which case it saw.
   - **The fault markers.** The end-to-end suite's fault switches are files in a shared folder. On Linux the jobs container's user couldn't write them, which failed 21 tests. The folder is now writable by every container (`1777`). On the Mac, Docker Desktop's file sharing already allowed it, which is why these tests passed in every earlier gate.
   - **A workspace in the shell.** The emulator's SDK tests read `DATABRICKS_HOST` and `DATABRICKS_TOKEN` from the shell; the gate sets them for its last step. Two tests then had a token and a client secret at once, and the SDK refused them. Every variable the SDK reads is now cleared for these tests, so they behave the same in any shell and can never reach a real workspace. This would have hit anyone with the Databricks CLI set up.

7. **A restart lost a whole gate run, twice.** The cloud container restarted without warning during two runs of this gate, which takes about 2.5 hours here. A run cut short can now be resumed with `make gate-N GATE_RESUME=1`.
   - It reuses only steps the earlier attempt recorded as finished, and only on the same commit with a clean working tree, then and now; otherwise it refuses.
   - A step inside a phase that started something (the test databases, the stack, the memory watcher) goes back to that phase's first step, because a restart loses what it started.
   - The report says the run was resumed and marks every reused step. A restart therefore costs at most one phase, under an hour, instead of the whole run.
8. **A tool's warning failed a check.** The third run finished all 35 steps, then failed one check: two `make bootstrap` runs must leave identical fingerprints, and the fingerprint is JSON.
   - A step's output is its stdout followed by its stderr. This container sets `UV_NATIVE_TLS`, which uv now warns is deprecated, so a warning followed the JSON.
   - The check now reads the JSON document and leaves out what follows it, with a test. The gate then ran again from the start.
9. **This gate also covers the second fix pass** of 2026-12-08 and the CI changes, because they share its commit.
   - The fixes: the audit head, automatic reversals, period order, close-task dependencies and turns, batch ETags, configurations taking turns, the close gate's checks, and big numbers (journal totals included). The resume note lists them.
   - CI last ran on `main` on 2026-10-03, and three jobs failed. The Docker floor is now 28.0.0, the version on GitHub's runners (it was the Mac's 29); SeaweedFS's unreadable credentials file was already fixed. CI now also runs on the session branches, and a failed run prints each container's log lines in the job's log.
10. **CI's first runs on GitHub since October** found one more thing, which the gates here hadn't: two workbook-import tests failed on the runner with `SystemError: error return without exception set`.
    - The workbook is parsed in a child process limited to 256 MiB of address space. The child imported the app (FastAPI, pydantic, SQLAlchemy) and, through openpyxl, numpy, whose OpenBLAS reserves address space for a thread per CPU. It peaked at 247 MiB on a two-row workbook, so a little more on the runner ran it out.
    - The child is now its own module, importing only the standard library and openpyxl, with numpy kept out. It peaks at about 45 MiB, so the limit is left for the workbook. Two tests keep it so: it reads a workbook within 96 MiB, and it imports nothing of the app.

## Where the build differs from the plan

1. **The audit chain is checked by the migration job** on every run, not by hand.
2. **The deploy script, not a bundle.** Bundles and the Databricks CLI wait for 10d and your go-ahead on the CLI.
3. **The hello-world app** from the first workspace check showed the identity headers the Apps proxy sends. It has been deleted, at your request.

## Needs your decision

1. **Accept ADR-0021.**
2. **Check two things in your browser.** Open the app at `/api/v1/whoami`:
   - it should show your identity from the Apps headers, and `platform_admin` at `GLOBAL` from the first-admin bootstrap;
   - tell me what `user_id` looks like. ADR-0021 records the real format of `X-Forwarded-User`.
3. **Packages for the enterprise UI (Stage 9).** Rule 3 needs your approval for: React and TypeScript, built with Vite; an accessible component library (IBM Carbon or Microsoft Fluent UI); TanStack Table for large grids; Playwright and axe-core for browser and accessibility tests.
4. **Sign-off at every gate.** You now own decisions through me ("you own the project end to end"). Should I keep stopping at each gate for sign-off, or keep building, with every gate still run, and let you review the reports when convenient?
5. **Costs.**
   - `close-dev` is stopped between checks, and the hello-world app is deleted.
   - Lakebase scales to zero after 5 idle minutes.
   - The SQL warehouse stops after 10.
