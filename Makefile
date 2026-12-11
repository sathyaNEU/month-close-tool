# Close platform — developer entry points. `make help` lists targets.
# Every gate target mirrors what CI runs, so a green `make gate-N` locally means a green pipeline.

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

BREW_PREFIX ?= /opt/homebrew
export PATH := $(BREW_PREFIX)/bin:$(HOME)/.local/bin:$(PATH)
ifeq ($(shell uname -s),Darwin)
export JAVA_HOME := $(BREW_PREFIX)/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
else
export JAVA_HOME ?= /usr/lib/jvm/java-21  # CI: actions/setup-java sets JAVA_HOME, which wins
endif
export HOMEBREW_NO_AUTO_UPDATE := 1
export HOMEBREW_NO_INSTALL_CLEANUP := 1
export HOMEBREW_NO_ENV_HINTS := 1
export PYSPARK_PYTHON := $(CURDIR)/.venv/bin/python
export PYSPARK_DRIVER_PYTHON := $(CURDIR)/.venv/bin/python

UV := uv
RUN := $(UV) run --frozen
COMPOSE := docker compose -f compose.test.yaml
STACK := docker compose
E2E_STACK := docker compose -f compose.yaml -f compose.e2e.yaml
BUILD_FLAGS ?=
PYTEST_ARGS ?=
PY_SRC := libs/contracts/src libs/platform/src engine/src datagen/src services/app/src services/jobs_emulator/src
S3_ENV := .local/secrets/s3.env
# Gates run for about an hour: keep the Mac awake (macOS's built-in caffeinate), because a sleep freezes the
# containers mid-test and breaks the wall-clock checks (it happened in the fourth Stage 4 gate run).
KEEP_AWAKE := $(shell command -v caffeinate >/dev/null 2>&1 && echo caffeinate -i)
GITLEAKS_IMAGE := ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
TRIVY_IMAGE ?= aquasec/trivy:0.74.0@sha256:62b1e65e8869bc4b4c6aa4fa2b21595256c7c2f6018a9d9ad61caf87187c1969
ACTIONLINT_IMAGE := rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667
# Stage 9a: the UI. Node runs only to build and test it. npm never runs packages' install scripts (Carbon's include
# IBM's telemetry), and the browser suite runs in the official Playwright image, on the stack's network, so Chromium,
# Firefox and WebKit are the same on every machine.
UI := cd frontend && IBM_TELEMETRY_DISABLED=true
PLAYWRIGHT_IMAGE ?= mcr.microsoft.com/playwright:v1.65.2-noble@sha256:d25b33f3d4d72b7cdc149823ebe8ced8df5d9cd2ceb543cfc92e1bfac071d2e5
UI_STACK_URL ?= http://devproxy:8088
UI_E2E_ARGS ?=

.PHONY: ui-demo lake-sample spark-jars gate-8b gate-8a gate-7c gate-7b gate-7a gate-6-ref gate-4 gate-3-ref gate-2b gate-2a datagen-determinism datagen-stack test-reference help bootstrap secrets check-versions lint format typecheck vectors test-unit test-spark \
        wheel-smoke compose-up compose-down up-pg test-platform test-app test-emulator test-parity security ci \
        app-dist spark-dist images up down down-v smoke test-e2e lint-workflows scan read-benchmark uc-spike gate-0 \
        gate-1a \
        gate-1b clean ui-deps ui ui-check ui-test ui-audit ui-e2e gate-9a gate-9b gate-9c gate-8c1 gate-8c2 gate-10a gate-10b gate-10c gate-10d gate-11a gate-11b gate-11c gate-11d gate-12a gate-13a gate-13c gate-14a gate-14b gate-14c gate-14d gate-15a gate-15c gate-15b1 gate-15b2 gate-15b3 gate-15d gate-15e1 gate-15e2 gate-15e3 gate-16a gate-16b1 gate-16b2 gate-16b3 gate-16c1 gate-16c2 gate-16c3 gate-16d1 gate-16d2 gate-16e1 gate-16e2 gate-16e3 gate-17a gate-17b gate-17c1 gate-17c2 gate-17d1 gate-17d2 gate-17d3 gates

help: ## List targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

bootstrap: ## Install/verify toolchain, sync the Python env, generate local secrets, install git hooks (idempotent)
	@if command -v brew >/dev/null 2>&1; then \
		brew bundle check --file=Brewfile --no-upgrade >/dev/null 2>&1 || brew bundle install --file=Brewfile --no-upgrade; \
	else \
		echo "bootstrap: no Homebrew, so uv and Java 21 come from your package manager; check-versions verifies them"; \
	fi
	$(UV) python install 3.12 >/dev/null
	$(UV) sync --all-packages --locked
	$(RUN) python tools/gen_local_secrets.py
	$(RUN) pre-commit install --install-hooks >/dev/null
	$(RUN) python tools/check_versions.py

secrets: ## Generate local-only credentials under .local/secrets (never overwrites)
	$(RUN) python tools/gen_local_secrets.py

check-versions: ## Verify tools and Python packages against tools/versions.lock
	$(RUN) python tools/check_versions.py

lint: ## ruff, format check, banned-Spark-API lint, stale test vectors
	$(RUN) ruff check .
	$(RUN) ruff format --check .
	$(RUN) python tools/lint_spark_bans.py
	$(RUN) python tools/gen_test_vectors.py --check

format: ## Auto-format and apply safe lint fixes
	$(RUN) ruff format .
	$(RUN) ruff check --fix .

typecheck: ## mypy --strict on every package, the migrations and tool code
	$(RUN) mypy $(PY_SRC) services/app/migrations tools

vectors: ## Regenerate shared test vectors (review the diff!)
	$(RUN) python tools/gen_test_vectors.py

test-unit: ## Pure-Python tests incl. the generator (contracts coverage >= 90%)
	$(RUN) pytest libs/contracts/tests datagen/tests tools/tests -q --cov=close_contracts --cov-branch --cov-fail-under=90 --cov-report=term $(PYTEST_ARGS)

test-reference: ## Pure-Python reference matcher: conditions, subset search, waterfall, template golden tests
	$(RUN) pytest engine/tests/reference -q --cov=close_engine.reference --cov-branch --cov-fail-under=90 --cov-report=term $(PYTEST_ARGS)

spark-jars: ## Resolve the host Spark sessions' packages once, trying again while Maven Central is busy (CI runs it first)
	$(RUN) python tools/warm_spark_jars.py

test-spark: ## Host Spark tests: shared vectors, digests, canaries, notebooks-as-scripts, S4 entrypoint parity
	$(RUN) pytest engine/tests/spark engine/tests/notebooks engine/tests/s4 -q -m spark -rxX $(PYTEST_ARGS)

wheel-smoke: ## Build both wheels, install into a clean venv, run close-job smoke, compare digest with dev env
	$(RUN) python tools/wheel_smoke.py

compose-up: secrets ## Start test dependencies (SeaweedFS) and wait until healthy
	$(COMPOSE) up -d --wait

compose-down: ## Stop test dependencies and delete their volumes
	$(COMPOSE) --profile pg down -v

up-pg: secrets ## Start the test Postgres (127.0.0.1:55432) as well as the test object store
	$(COMPOSE) --profile pg up -d --wait

test-platform: up-pg ## Control-plane library against the test Postgres: leases, outbox, scheduler, coordinator
	$(RUN) pytest libs/platform/tests -q -m "not slow" --timeout 300 -p no:cacheprovider $(PYTEST_ARGS)

test-app: up-pg ## The FastAPI app against the test Postgres with a scripted Jobs backend
	$(RUN) pytest services/app/tests -q --timeout 300 -p no:cacheprovider $(PYTEST_ARGS)

test-emulator: ## Jobs API emulator driven by the official databricks-sdk (runs fake jobs, no Spark)
	$(RUN) pytest services/jobs_emulator/tests -q --timeout 300 -p no:cacheprovider $(PYTEST_ARGS)

test-parity: compose-up ## S2: Delta feature allowlist on the S3-compatible store, 3 consecutive runs
	set -a; source $(S3_ENV); set +a; export CLOSE_TEST_S3=1; \
	for i in 1 2 3; do \
	  echo "== parity run $$i/3 =="; \
	  $(RUN) pytest engine/tests/parity -q -m parity -p no:cacheprovider || exit 1; \
	done

ui-deps: ## Install the UI's packages exactly as locked (frontend/package-lock.json), without install scripts
	$(UI) npm ci --ignore-scripts --no-audit --no-fund

ui: ui-deps ## Build the UI into frontend/dist and check its size budget (app-dist packages it into the app's wheel)
	$(UI) npm run build
	$(UI) npm run budget

ui-check: ui-deps ## The UI's static checks: the OpenAPI snapshot and its types are current, tsc, ESLint
	$(RUN) python tools/gen_openapi.py --check
	$(UI) npm run api:types -- --check
	$(UI) npm run typecheck
	$(UI) npm run lint

ui-test: ui-deps ## The UI's unit and component tests (Vitest)
	$(UI) npm test

ui-audit: ui-deps ## npm audit of the UI's locked packages: nothing high or critical
	$(UI) npm audit --audit-level=high

ui-e2e: ## The browser suite: Playwright and axe in Chromium, Firefox and WebKit, against the stack (make up first)
	$(RUN) python tools/ui_sample_data.py
	docker run --rm --init --ipc=host --network close_backend --user "$$(id -u):$$(id -g)" -e HOME=/tmp \
	  -e CLOSE_UI_URL=$(UI_STACK_URL) -e CI=1 -v "$(CURDIR)/frontend:/work" -w /work $(PLAYWRIGHT_IMAGE) \
	  npx --no-install playwright test $(UI_E2E_ARGS)

lake-sample: ## A fresh stack's lake: its tables and the generator's tiny sample (seed 11), as the end-to-end suite writes them; the browser suite reads them
	$(STACK) exec -T app python - ddl_apply 1002 root_uri=s3a://close-lake/local < tools/stack_job.py
	$(STACK) exec -T app python - datagen 1003 profile=tiny seed=11 root_uri=s3a://close-lake/local < tools/stack_job.py

ui-demo: ## The browser suite recorded as a walkthrough of the features: a video and a final screen per test (frontend/demo-results)
	$(RUN) python tools/ui_sample_data.py
	docker run --rm --init --ipc=host --network close_backend --user "$$(id -u):$$(id -g)" -e HOME=/tmp \
	  -e CLOSE_UI_URL=$(UI_STACK_URL) -e CI=1 -v "$(CURDIR)/frontend:/work" -w /work $(PLAYWRIGHT_IMAGE) \
	  npx --no-install playwright test --config playwright.demo.config.ts $(UI_E2E_ARGS)

app-dist: ui ## Build dist/app: the Databricks App deploy artifact, with the UI (the close-app image installs only this)
	$(RUN) python tools/build_dist.py app

spark-dist: ## Build dist/spark: engine + jobs emulator runtime (the close-spark image installs only this)
	$(RUN) python tools/build_dist.py spark

images: secrets app-dist spark-dist ## Build the close-app and close-spark images (native architecture)
	$(STACK) build $(BUILD_FLAGS) app jobs

up: images ## Start the local stack and wait until healthy (devproxy: http://127.0.0.1:8088)
	mkdir -p .local/faults && chmod 1777 .local/faults  # the jobs container (uid 10001) writes pause-point markers here; a Linux host enforces that
	$(STACK) up -d --wait

down: ## Stop the local stack, keeping its data volumes
	$(STACK) --profile ha --profile faults down

down-v: ## Stop the local stack and delete its data volumes
	$(STACK) --profile ha --profile faults down -v

LOAD_ARGS ?=
PSQL := $(STACK) exec -T postgres sh -c 'psql -X -q -U "$$POSTGRES_USER" -d close -v ON_ERROR_STOP=1 -c "$$0"'

load-test: ## Stage 12a: a close's mix for 10,000 people from beside the app on the stack's network (make up first)
	$(RUN) python tools/ui_sample_data.py
	$(PSQL) "CREATE EXTENSION IF NOT EXISTS pg_stat_statements; SELECT pg_stat_statements_reset()" >/dev/null
	docker run --rm --network close_backend -v "$(CURDIR)/tools:/load:ro" --env-file .local/secrets/pg-migrator.env \
	  -e PGHOST=postgres -e PGPORT=5432 --entrypoint python close-app:local \
	  /load/load_test.py --base http://app:8000 --budget /load/load_budget.json $(LOAD_ARGS)
	$(PSQL) "SELECT calls, round(total_exec_time) AS total_ms, round(mean_exec_time::numeric, 2) AS mean_ms, \
	  rows, left(regexp_replace(query, '\s+', ' ', 'g'), 150) AS query FROM pg_stat_statements \
	  ORDER BY total_exec_time DESC LIMIT 15"

smoke: ## One smoke run through devproxy as alice (make up first)
	$(RUN) python tools/stack_smoke.py

test-e2e: ## Fault-injection suite against the stack, with the e2e timing overrides (compose.e2e.yaml)
	mkdir -p .local/faults && chmod 1777 .local/faults  # the jobs container (uid 10001) writes pause-point markers here; a Linux host enforces that
	$(E2E_STACK) up -d --wait
	CLOSE_E2E=1 $(RUN) pytest tests/e2e -q -m stack --timeout 1800 -p no:cacheprovider -rA $(PYTEST_ARGS)

lint-workflows: ## actionlint + zizmor over .github/workflows (SHA pins, permissions, injection)
	docker run --rm -v "$(CURDIR)":/repo:ro -w /repo $(ACTIONLINT_IMAGE) -color
	$(RUN) zizmor --offline --min-severity low .github/workflows

scan: ## trivy: gate our images and Dockerfiles (policy in tools/run_trivy.py), write CycloneDX SBOMs
	$(RUN) python tools/run_trivy.py $(TRIVY_IMAGE)

uc-spike: ## Spike S1: the engine's Unity Catalog paths against UC OSS 0.6.0 (compose.uc.yaml)
	$(RUN) python tools/run_uc_spike.py

read-benchmark: ## Read-path latency through devproxy (100k rows p95 <= 1.5 s; 1M and 4 clients recorded)
	$(RUN) python tools/measure_read_path.py

security: ## bandit, pip-audit (installed env), gitleaks (tracked + untracked-not-ignored files)
	# Low findings are subprocess calls with fixed argv (no shell) in dev tools; gate on medium+.
	$(RUN) bandit -q -c pyproject.toml --severity-level medium --confidence-level medium -r $(PY_SRC) services/app/migrations tools
	$(RUN) python tools/run_pip_audit.py
	git ls-files -co --exclude-standard -z | tar --null -cf - -T - | \
	  docker run --rm -i --entrypoint sh $(GITLEAKS_IMAGE) -c \
	  'mkdir -p /scan && tar -xf - -C /scan && gitleaks dir /scan --redact --no-banner --exit-code 1'

ci: check-versions lint typecheck lint-workflows test-unit test-reference test-spark wheel-smoke test-parity test-platform test-app \
    test-emulator security images scan ## Everything CI runs (ci.yml), in CI order

datagen-stack: ## Gate 2b through the stack: ddl_apply <= 60 s and rerun 0; small <= 3 min; medium <= 25 min
	$(RUN) python tools/measure_datagen.py

datagen-determinism: ## Gate 2b: seeds 11/23/47 x 3 runs, local[1] vs local[4], identical landing digests
	$(RUN) python tools/datagen_determinism.py

gate-8b: ## Stage 8b: every 8a step as regression + the soft close, the close checklist, flux, the hard close, stack
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 8b

gate-10a: ## Stage 10a: every 8b step as regression + the app on Lakebase in the dev workspace (needs DATABRICKS_HOST)
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 10a

gate-9a: ## Stage 9a: every 10a step as regression + the UI's checks, tests, budget, artifacts and the browser suite
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 9a

gate-9b: ## Stage 9b: every 9a step as regression + the close's screens, imports, batches, tie-outs, recurring
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 9b

gate-9c: ## Stage 9c: every 9b step as regression + configurations, access, delegations, the audit log, runs
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 9c

gate-8c1: ## Stage 8c-1: every 9c step as regression + account reconciliations and their screens
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 8c1

gate-8c2: ## Stage 8c-2: every 8c-1 step as regression + the supporting-balances job and its runs
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 8c2

gate-10b: ## Stage 10b: every 8c-2 step as regression + the engine's jobs on serverless and Unity Catalog
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 10b

gate-10c: ## Stage 10c: every 10b step as regression + the read path on a SQL warehouse
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 10c

gate-10d: ## Stage 10d: every 10c step as regression + a clean install on the dev workspace, then removed
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 10d

gate-11a: ## Stage 11a: every 10d step as regression + the evidence pack, access reviews, the writer check
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 11a

gate-11b: ## Stage 11b: every 11a step as regression + the threat model and what it found fixed
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 11b

gate-11c: ## Stage 11c: every 11b step as regression + a restore drill on the dev workspace
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 11c

gate-11d: ## Stage 11d: every 11c step as regression + personal data tokenized where it lands, revealed on request
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 11d

gate-12a: ## Stage 12a: every 11d step as regression + one install for 10,000 people (indexes, backpressure, the load test)
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 12a

gate-13a: ## Stage 13a: every 12a step as regression + roles granted to groups, read with each person's own token
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 13a

gate-13c: ## Stage 13c: every 13a step as regression + leavers, found as dormant or gone and decided by a reviewer
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 13c

gate-14a: ## Stage 14a: every 13c step as regression + Closewise's design system, the shell and Journal Entry redesigned
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 14a

gate-14b: ## Stage 14b: every 14a step as regression + the close's screens in the new design
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 14b

gate-14c: ## Stage 14c: every 14b step as regression + administration redesigned, Carbon removed, the style nonce
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 14c

gate-14d: ## Stage 14d: every 14c step as regression + the Inter typeface and Tabler's icons
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 14d

gate-15a: ## Stage 15a: every 14d step as regression + matching runs with the stand-in job
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15a

gate-15c: ## Stage 15c: every 15a step as regression + the Matching module and its builders
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15c

gate-15b1: ## Stage 15b-1: every 15c step as regression + matching results through the read path
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15b1

gate-15b2: ## Stage 15b-2: every 15b-1 step as regression + people's commands on matching results
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15b2

gate-15b3: ## Stage 15b-3: every 15b-2 step as regression + reason codes, comments and exceptions on matching results
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15b3

gate-15d: ## Stage 15d: every 15b-3 step as regression + the matching workspace, saved views and commands in bulk
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15d

gate-15e1: ## Stage 15e-1: every 15d step as regression + files uploaded to data sources, landed and matched
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15e1

gate-15e2: ## Stage 15e-2: every 15e-1 step as regression + tables already in Databricks registered and matched
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15e2

gate-15e3: ## Stage 15e-3: every 15e-2 step as regression + reconciliations and journals from matching
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 15e3

gate-16a: ## Stage 16a: every 15e-3 step as regression + journal builders and configuration bundles
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16a

gate-16b1: ## Stage 16b-1: every 16a step as regression + journal rules as configuration
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16b1

gate-16b2: ## Stage 16b-2: every 16b-1 step as regression + running journal rules
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16b2

gate-16b3: ## Stage 16b-3: every 16b-2 step as regression + journal rules on screen
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16b3

gate-16c1: ## Stage 16c-1: every 16b-3 step as regression + the ERP adapter and the stand-in ERP
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16c1

gate-16c2: ## Stage 16c-2: every 16c-1 step as regression + journal file extracts
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16c2

gate-16c3: ## Stage 16c-3: every 16c-2 step as regression + the ERP on screen, imports that submit, stack and browser
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16c3

gate-16d1: ## Stage 16d-1: every 16c-3 step as regression + comments and links on a journal
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16d1

gate-16d2: ## Stage 16d-2: every 16d-1 step as regression + the next approvers told, and email's outbox
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16d2

gate-16e1: ## Stage 16e-1: every 16d-2 step as regression + the journaling catalog and what the builders read
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16e1

gate-16e2: ## Stage 16e-2: every 16e-1 step as regression + the event type and account mapping builders
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16e2

gate-16e3: ## Stage 16e-3: every 16e-2 step as regression + the definition builder, the period in words, the definitions
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 16e3

gate-17a: ## Stage 17a: every 16e-3 step as regression + a percentage tolerance, and certification by the matching
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 17a

gate-17b: ## Stage 17b: every 17a step as regression + bank, prepaid and accrual reconciliations with schedules
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 17b

gate-17c1: ## Stage 17c-1: every 17b step as regression + action plans on required adjustments
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 17c1

gate-17c2: ## Stage 17c-2: every 17c-1 step as regression + checklists and certification statements
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 17c2

gate-17d1: ## Stage 17d-1: every 17c-2 step as regression + account groups
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 17d1

gate-17d2: ## Stage 17d-2: every 17d-1 step as regression + the reconciliation profiles builder
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 17d2

gate-17d3: ## Stage 17d-3: every 17d-2 step as regression + daily reconciliations
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 17d3

GATES ?=
gates: ## Several gates sharing one run of the last one's steps, a report each: make gates GATES="8c1 8c2 10b 10c"
	@test -n "$(GATES)" || (echo 'name them: make gates GATES="8c1 8c2 10b 10c"' && exit 2)
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py $(GATES)

gate-8a: ## Stage 8a: every 7c step as regression + the journaling stand-in, balances, the ERP tie-out, stack
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 8a

gate-7c: ## Stage 7c: every 7b step as regression + D9 at submit, narrow rates, functional terms, V008, stack
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 7c

gate-7b: ## Stage 7b: every 7a step as regression + posting exactly once, ERP write-back, ledger reads, XLSX, stack
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 7b

gate-7a: ## Stage 7a: every 6-ref step as regression + journal states, SoD, routing, periods, evidence, stack
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 7a

gate-6-ref: ## Stage 6 first slice: every Stage 4 step as regression + journaling engine = oracle, invariants, config APIs
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 6-ref

gate-4: ## Stage 4 gate: every 3-ref step as regression + authorization matrix, SoD, audit chain, maker-checker
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 4

gate-3-ref: ## Stage 3 reference slice: every 2b step as regression + reference matcher, invariants, template scores
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 3-ref

gate-2b: ## Stage 2b gate: every 2a step as regression + migrations, table contracts, generator, answer key
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 2b

gate-2a: ## Stage 2a gate: every 1b step as regression + schema drift, DSL, config and Spark-semantics criteria
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 2a

gate-1b: ## Stage 1b gate: Stage 0 + 1a steps + read path, catalog, CI, trivy; writes docs/stages/stage-1b-report.md
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 1b

gate-1a: ## Stage 1a gate: Stage 0 steps + platform/app/emulator/e2e suites; writes docs/stages/stage-1a-report.md
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 1a

gate-0: ## Stage 0 gate: bootstrap idempotency + ci + ADR checks; writes docs/stages/stage-0-report.md
	$(KEEP_AWAKE) $(RUN) python tools/run_gate.py 0

clean: ## Remove caches and build artefacts (keeps .venv and secrets)
	rm -rf .pytest_cache .mypy_cache .ruff_cache .hypothesis htmlcov .coverage dist build spark-warehouse
