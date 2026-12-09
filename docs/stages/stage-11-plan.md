# Stage 11 plan: enterprise hardening and compliance evidence

The roadmap's Stage 11 asks for a threat model and penetration-test fixes; backup, restore and DR drills to at least BlackLine's floor (99.9% availability, a 2-hour RPO, a 24-hour RTO); tokenized PII; automated ITGC evidence (change logs, access reviews, the `DESCRIBE HISTORY` writer check); and auditor export packs. This plan splits it into four parts, each with its own gate. These decisions were approved automatically, as you asked for plans.

## Four parts

- **11a, evidence an auditor can take away** (`make gate-11a`):
  - the period's evidence pack, one file;
  - access reviews;
  - the change log of configurations;
  - the writer check on the engine's tables.
- **11b, the threat model** (`make gate-11b`): STRIDE over the architecture as built, each threat with its control and the test that holds it, and fixes for what it finds.
- **11c, backup, restore and DR** (`make gate-11c`): drills on the dev workspace that restore Lakebase to a point in time on a branch and the Delta tables to a version, check the audit chain and the ledger after, and record how long each took against the RPO and RTO.
- **11d, tokenized PII** (`make gate-11d`): the landing data's personal fields tokenized when they land, and shown in clear only to the roles that need them.

## 11a decisions

1. **The evidence pack.** A controller or an auditor downloads one ZIP per entity and period. It holds:
   - the period's journals with their lines, approvals and posting;
   - the reconciliations with their GL reads, supporting balances, items and sign-offs;
   - the close checklist with its sign-offs, the flux explanations, and the tie-outs;
   - who held which role on the entity during the period, from the assignments' grant and revoke times;
   - the audit events for the entity in the period, with their sequence numbers and hashes;
   - `manifest.json`: every file's SHA-256, the period, the entity, who generated the pack and when, and the audit chain's head at that moment.
   The files are CSV, readable anywhere; the manifest is canonical JSON. Generating a pack is audited with the pack's SHA-256, so a copy can be checked against the record later. Nothing in a pack is new data: it is the system of record, read in one transaction.
2. **Access reviews.** A platform admin opens a review over some or all entities: every active role assignment in scope becomes an item.
   - An entity's controller decides its items: keep, or revoke with a reason. Nobody decides their own access.
   - Closing the review revokes what was marked for revocation, in the same transaction, and records who decided what. A review closes only when every item is decided.
   - The review page lists what is left, and its record is part of the next evidence pack.
3. **The change log** lists every configuration version activated or retired, with its maker, its approvers and when, by period. It is already in the audit log; the pack and the governance screens read it as one list.
4. **The writer check.** For each of the engine's ledger and match tables, the Delta history for the period lists who committed. Every commit must be by the install's jobs principal, or locally the jobs service. Anything else is an exception in the pack and on the close's checks. On Databricks it reads the history through the SQL warehouse (10c); locally, through Spark Connect.
   - *As built:* locally the jobs service is known by the run metadata every engine commit carries; `OPTIMIZE` and `VACUUM` pass whoever ran them; the engine's tables keep 400 days of history (V010). ADR-0024 has the details.

## Gate 11a

Every Stage 10d criterion runs as regression, and:
1. The pack: every file it lists is in it with that SHA-256. It holds exactly the period's journals, reconciliations and audit events for the entity, and nothing of another. Its generation is audited, and an auditor can download it but change nothing.
2. Access reviews: items for every active assignment in scope; nobody decides their own; closing revokes exactly the marked ones and refuses while any is undecided; every step is audited.
3. The writer check finds a commit by anyone but the jobs' identity, and passes a period with none.
4. The UI: the pack's download on the close page, the review on the governance pages, in the browser suite with axe.
5. ADR-0024 records the decisions.

## 11b decisions

1. **The threat model is a document in the repository** ([docs/security/threat-model.md](../security/threat-model.md)), of the system as built. It covers:
   - its components and the trust boundaries between them: the browser, the platform's proxy, the app, Postgres or Lakebase, the jobs, the lake, the read path, the installer and CI;
   - what is worth protecting: the ledger, the journals and their approvals, the audit chain, who holds which role, the configurations, the credentials, and the personal data in the landing tables;
   - the threats, by STRIDE, at each boundary.
2. **Every threat names its controls and the tests that hold them,** or says why its risk is accepted and which stage would close it.
3. **The gate holds the model to the code.** Gate 11b reads the model's table of threats: every test it names must exist and pass in the gate's own run, in the JUnit reports or the browser suite's results. A renamed or deleted test fails the gate, so the model can't drift from what is built.
4. **Fixes for what the model finds,** each with its test, in the parts of the app it touches. The evidence pack's formula guard (11a) is the first such finding.
5. **Out of scope, and said so in the model:**
   - a penetration test by a third party, which needs the owner;
   - the Databricks platform's own controls (single sign-on, SCIM, network policies, the Apps proxy), which the model relies on and names but does not test.

## Gate 11b

Every 11a criterion runs as regression, and:
1. The threat model: every threat has a control and a test, or an accepted risk with its reason; every test it names passes in the gate's run.
2. Each fix the model found, with its test.
3. ADR-0025 records the decisions.

## 11c decisions

1. **What is kept, and for how long.**
   - **The system of record, Lakebase:**
     - Point-in-time restore to any second of the project's history window. The installer sets it to 7 days (`history_retention_duration`).
     - A daily snapshot kept 30 days, from the project's snapshot schedule.
     - So no committed write older than a second is lost, and the RPO is seconds.
   - **The lake.** Each Delta table can be restored to any version whose data files are still kept: 7 days, Delta's default, and the engine's history is kept 400 days (V010).
   - **Configuration and code.** They are in the repository and the installer, which rebuilds an install from nothing (10d).
2. **The drill** (`tools/databricks_drill.py`), on the dev workspace, leaving nothing running. It records each phase's time.
   - **Lakebase:**
     - It reads the audit chain's head, then branches the project at that moment.
     - The branch has a one-hour TTL, so it removes itself if the drill stops.
     - On the branch it verifies the whole audit chain to that head, and compares key tables' row counts with the source at the same moment.
     - Then it deletes the branch.
   - **The lake:**
     - For each engine table, it clones the table at its version from the same moment into a scratch schema (`SHALLOW CLONE ... VERSION AS OF`).
     - It checks the clone's row count against the version's own, then drops the clone.
   - **What it reports:** what was restored, the RPO achieved, and the time to a usable copy, against the targets (RPO 2 hours, RTO 24 hours).
3. **A runbook** ([docs/ops/disaster-recovery.md](../ops/disaster-recovery.md)) gives the steps and who takes them:
   - a bad deploy or corrupted data: branch at a moment before it, check, then point the app at the branch;
   - a dropped or corrupted Delta table: `RESTORE TABLE ... TO VERSION AS OF`;
   - a lost install: reinstall, then restore Lakebase from its latest snapshot;
   - and what the platform's own DR covers (a lost region).
4. **Availability.**
   - The app is stateless behind its readiness check, and runs on more than one instance (horizontal scaling).
   - The platform's availability is Databricks' (ADR-0006: Apps have no documented SLA). The runbook says what that means for a 99.9% target.

## Gate 11c

Every 11b criterion runs as regression, and:
1. The drill on the dev workspace:
   - the branch verifies the audit chain to the head read when it was made;
   - its counts and every clone's count match their sources;
   - the RPO and the time to a usable copy are within the targets;
   - nothing of the drill is left in the workspace.
2. The drill tool's tests: the branch at a moment, with its TTL; the clones and their checks; the cleanup whatever happens.
3. The installer sets the history window and the snapshot schedule.
4. The runbook, and ADR-0026.

## 11d decisions

1. **Personal data is tokenized where it lands.**
   - The landing tables' personal fields are replaced by tokens before anything else reads them:
     - the buyer and seller ids;
     - shipping tracking numbers;
     - bank statement references and remittance text;
     - payout destinations.
   - A token is an HMAC of the value under the install's key, so equal values give equal tokens, and matching and joins work unchanged.
2. **The vault.**
   - A token's clear value is kept in a vault table, in a schema only the tokenizing job and the detokenizing role can read.
   - The key is a secret: a secret scope on Databricks, and `.local/secrets` locally.
3. **Clear values on request only.** A new action, `pii.read`, held by a new role (`pii_viewer`), turns tokens back into values through the app. Each request is audited with the tokens it revealed.
4. **Erasure.** Deleting a person's vault rows leaves their tokens in the books with no way back to them, which is the right to be forgotten without rewriting the ledger.
   - *As built* (ADR-0027):
     - The token is `pii_` and 32 hex characters, one domain for every column; free bank text keeps the providers' names in clear.
     - The providers' and the bank's own references stay clear: they identify transfers between companies, and template 3 compares them.
     - The vault keeps each token by scope (an entity, or GLOBAL for rows of no entity), so `pii.read` is held per entity like every other data action.
     - Two roles: `pii_viewer` (`pii.read`) and `privacy_officer` (`pii.read`, `pii.erase`).
     - The key has a secret scope of its own, so the app, which reads the cursor key's scope, can't read it.
     - Every reveal and search names its case as a reference, and the audit names tokens only.

## Gate 11d

Every Stage 11c criterion runs as regression, and:
1. No personal value leaves the generator or lands in clear: every token is in the vault for its row's scope before a row holds it, and another key gives the same books.
2. Matching and the books are unchanged: every template family scores as before and the journal engine equals its oracle.
3. An erasure deletes a person's values in every scope and leaves their tokens in the books. The files that held the values go at the vacuum, and the log never held them.
4. Reveal and search need `pii.read` in their scope, and each is audited with tokens only before its answer. Erasure is a privacy officer's.
5. The key is the jobs' alone, locally and on a clean install. A landed token is revealed through the SQL warehouse.
6. The UI's page in the browser suite with axe, and ADR-0027.
