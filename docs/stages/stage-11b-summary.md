# Stage 11b summary: the threat model, and what it found fixed

## What this part delivers

The second part of Stage 11 ([stage-11-plan.md](stage-11-plan.md), "11b decisions" and "Gate 11b"). The decisions are in [ADR-0025](../adr/0025-the-threat-model.md).

- **The threat model** ([docs/security/threat-model.md](../security/threat-model.md)), of the system as built: its components, nine trust boundaries, eight kinds of asset, and 42 threats by STRIDE. Each threat says:
  - its controls and the tests that hold them (23 held);
  - or what 11b changed (13 fixed);
  - or why its risk is accepted and what would close it (6 accepted).
- **The gate holds the model to the code.**
  - `tools/threat_model.py` reads the table, and a tools test checks every test it names exists (105 named).
  - Gate 11b requires each one to have passed in its own run, so a renamed or deleted test fails the gate.
- **What the model found, fixed:**
  - **Request guards**, before a request's body is read (`close_app/guards.py`):
    - a body is at most 16 MiB and must state its length;
    - a write from another site, or another app on the platform's domain, is refused (`Sec-Fetch-Site`);
    - each user's writes are a token bucket per instance (1,000 at once, 20 a second; a 429 says when to retry).
  - **Security headers on every answer,** not only the UI's pages: `nosniff`, no framing, a policy that allows nothing for anything that isn't the UI, no caching unless the answer says otherwise, and same-origin only.
  - **No API documentation served.** `/docs` and `/redoc` loaded scripts from a CDN with no security policy, and `/openapi.json` described the whole API to anyone. The committed OpenAPI document still describes the API, and the UI's types still come from it.
  - **The bootstrap admin happens once in an install's life.** The installer leaves the bootstrap email in every install's configuration, and if every admin was ever revoked, it handed the role back to whoever held that email.
  - **Errors and logs:**
    - A database error never lists the statement's values (`hide_parameters`); Postgres may still quote the one value it refused, which the model records as a residual.
    - Public readiness says only what kind of failure it met; the detail goes to the log.
    - The access log names the caller.
  - **The journal population export is audited,** with its SHA-256, as the evidence pack is.
  - **Stored idempotent answers are purged** every hour once their 24 hours are up.
  - **The local stack's containers can't gain privileges,** and those that need no capability have none. Postgres and SeaweedFS keep theirs, since their entrypoints change file ownership.
  - **Postgres and SeaweedFS are pinned by digest,** as every other image already was.
- **Controls that held untested, now tested:**
  - every request body refuses fields it doesn't know (165 bodies);
  - the CSV import's 5 MiB and 50,000-row limits;
  - a workbook's part count, size and nested entities;
  - the access reviews' tables kept;
  - the production UI's lack of a dev sign-in;
  - the CI workflows' permissions and action pins.

## Results

The gate's report, [stage-11b-report.md](stage-11b-report.md), is the record once it has run. Gates 11a and 11b share one run of 11b's steps. Before it:

| Check | Result |
|---|---|
| App tests | 311 passed (and the audit chain's known xfail); 14 new |
| Unit tests | the model's table and its 105 named tests, the compose hardening and digests, the workflows, the production build, the jar fetcher |
| Platform tests | 109 passed |
| Lint and types | ruff, the Spark-ban lint and mypy strict clean |

## Found and fixed while building

1. **A database error showed the value Postgres refused,** even with SQLAlchemy's parameters hidden. Postgres quotes an invalid input, or a duplicate key, in its own message. The test checks what `hide_parameters` guarantees (no statement's values listed), and the threat model records the residual.
2. **The extra-fields test first checked nothing.** FastAPI 0.141 includes routers lazily, so walking the app's routes found no bodies. It reads the published document instead, where an optional body is `anyOf` its model and null.

## Where the build differs from the plan

1. **Six risks are accepted rather than fixed,** each with its reason and what would close it:
   - the audit chain's tail rewritten by the database's owner;
   - the zombie writer's residual window;
   - a workspace admin running a job by hand;
   - personal data in the landing tables, which Stage 11d tokenizes;
   - forged headers on the local stack's network;
   - machine clients' sign-in on Databricks.

## Needs your decision

1. **How a machine client, the ERP, signs in on Databricks** (ADR-0014, threat T42): through the Apps proxy as a service principal, or by another route the workspace offers.
2. **A third party's penetration test,** when you want one; its findings would join the model's table.
3. Still open: a second, clean workspace; a Marketplace provider profile and the app's security review; workload identity federation for CI/CD; `X-Forwarded-User`'s format.
