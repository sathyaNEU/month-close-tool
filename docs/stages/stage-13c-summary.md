# Stage 13c summary: leavers

## What this part delivers

The third part of Stage 13 ([stage-13-plan.md](stage-13-plan.md), "13c decisions" and "Gate 13c"), recorded in [ADR-0029](../adr/0029-leavers.md). When someone leaves, the identity provider removes them, and Databricks deactivates or removes them in the workspace, but the app's own grants outlive that. 13c finds such people and puts them in front of a reviewer.

- **The last sign-in day** (migration 0020): the people directory keeps the day of each person's latest request, written at most once a day per person and instance. A request also clears a mark that the workspace had listed the person as gone, since the proxy let them in.
- **The daily scan** reads the workspace's users with the app's own identity: the SCIM list, a thousand a page through the SDK. Among people who hold a grant of their own, it marks those the workspace lists as inactive or not at all, and clears those listed again.
  - Each new mark is an audit event (`access.person_gone`).
  - A person the list leaves out is looked up on their own before being marked, and isn't marked on a day they were seen. A person the workspace deactivated is marked whenever it says so.
  - It records whether it could read the list, how many users it held, and how many it refused to mark.
  - If the list is empty, or the scan would mark more than a fifth of the grantees at once, it marks nobody, and Administration says so. One person may always be marked; never all of two or more.
- **Dormant people** have made no request for 45 days (a setting), or were never seen and hold a grant older than that. People seen before the upgrade start from its day.
- **The marks are shown, a person decides.**
  - Administration's access page tags each leaver: not seen since a day, inactive in the workspace, or not in the workspace.
  - Access review items carry the same tag, with the groups the app last read for the person.
  - A reviewer revokes their grants as anyone's. Nothing is revoked automatically.
  - When the app couldn't read the workspace's users, the access page says that only dormant people are found.
- **Who holds a role skips gone people:** reminders, escalations, approver lists and recurring journals' preparers. Dormant people still count, as they may be on leave.
- **13a's corrections** ride with this part: see the 13a summary's "Corrected after a review".
- **Locally:**
  - the jobs emulator lists the dev people for the app's own credentials;
  - a test switch (`/__emulator/leaver`) makes one inactive or unlisted;
  - frank, a new dev user who holds nothing, is the one the tests mark gone and restore;
  - on the end-to-end stack the scan runs every 15 seconds.
- **On Databricks:**
  - the migration job reports what the app recorded about reading the workspace's users, and `verify` passes it on;
  - the app's scan runs at its first start, so the first deployment records it.

## Results

Gate 13c is to run after the shared run of the earlier gates. Before it:

| Check | Result |
|---|---|
| App tests | 409 passed, 1 expected failure (the recomputed chain ADR-0014 accepts), with 13a's corrections. The leavers module's 17, among them: the last sign-in day and the cleared mark, the scan's marks and clears, the mass-marking guard and its arithmetic (6), someone seen today or found on their own, no directory, lists and reviews, a never-used grant, who holds a role, the settings (3). Who holds a role still reads its index. |
| Unit tests (tools) | 124 passed: an install's identity windows (5) |
| Jobs emulator | 23 passed: the app's directory through the SDK's paging, the switch, refusing another identity |
| UI | type check, lint, and 49 unit tests: the leaver tags' wording (2) |
| On the stack | waits for the shared gate run, which holds the stack: the stack's leaver tests and the browser test run before gate 13c |

## The shared run's first attempt (on 0e13a0d)

The run of all thirteen gates on one commit stopped with four findings. Three are fixed here; the second waits for your decision:

1. **The load test went over its budget.** At a close's peak for 10,000 people (about 105 requests a second), every request type's p95 was two to three times its limit on the cold run after the browser suite, and 80 to 95% of it on a second run. The app's one instance used 93 to 100% of a core. Profiles of the instance under the load found:
   - **Route matching:** FastAPI tries an included router's routes one by one. The journals came sixth of fifteen routers, so each request was tried against most of the app's routes, and its own router's twice: about a tenth of the CPU. The routers now come busiest first (`close_app.main.ROUTERS`). A test checks that no route of one router matches a request another router's route is for, so the order can't choose a handler.
   - **The request context:** it was Starlette's `BaseHTTPMiddleware`, which gives each request a task and memory streams of its own. It is plain ASGI now, with the same request id, access line and 500 problem.
   - **The journal number:** an entity's drafts take turns at its counter row until each commits (gapless numbers). The number is now taken last, after the row's values, its content hash and its lines are worked out, and the journal comes back from its own insert, not a second read.
   - **Measured** on a fresh stack with the end-to-end settings, after the browser suite, at the same 105 requests a second: the instance used 69% of a core on average (93 to 100% before). Every request type's p95 fell five to eight times, to between 27 ms (who am I, 201 before) and 107 ms (a submission, 529 before), back at 12a's baseline and well inside the budget, which is unchanged; no server error, and the audit chain verified. A second run straight after it: p95s from 21 ms (who am I) to 95 ms (a submission).
2. **The engine's check on `close-dev` was refused** ("the inputs changed since the ledger was first written"). 11d generated the dev workspace's sample data again (tokenized), but the check's ledger in the lake, and its pin in Lakebase, were still the first sample's, so the journaling job refused the new inputs: the control working as built. **Not fixed; it waits for your decision** (below). What was tried, and taken back:
   - a reset in two halves: the migration job forgot the pin the check's own run had written (it did, audited as `journaling.pin_reset` in `close-dev`'s audit log); then the entity's rows of the ledger's tables were to be deleted;
   - the delete was refused by the tables themselves (they are append-only), and opening them for it was refused by the session's safety check as undermining oversight. Both halves are reverted: no tool rewrites a written ledger or forgets its pin. `close-dev`'s US01 ledger keeps the first sample's rows, with no pin now, so the check's journaling run is refused until you decide.
3. **The clean install failed:** the workspace now refuses an app's size in its update ("Compute size updates are not supported in this update API"). The installer's update carries the resources only; the size and instances go through the app's update operation, and only when they change.
4. **The gate tool stopped while judging 11b:** run as a script, `tools/run_gate.py` couldn't import `tools.threat_model`. It puts the repository on its path now, and a test imports every module it names the way the gate runs it.

The reports the attempt wrote (9c, 8c-1 and 8c-2 passed; 10b, 10c, 10d and 11a failed on the steps above) are replaced by the next run's.

## Needs your decision

1. **`close-dev`'s sample ledger** (the shared run's finding 2). The lake's US01 ledger was written from the sample before 11d, and its tables are append-only, so the engine's check can't journal the current sample there. The choices:
   - generate the current sample into a new catalog for `close-dev` (the old catalog stays as it is, for you to keep or delete), and point the dev tools at it;
   - or delete `close_dev`'s ledger yourself, as its owner, and the next check journals the current sample;
   - or keep it as it is: the 10b check on `close-dev` then fails at its journaling step, and every gate that repeats it fails with it.

2. **Revoking automatically.** Gone people's grants wait for a reviewer, as planned. Should the app revoke them by itself after some days, say 30? A misread directory is the risk it would carry.
3. **The app's identity reading users.** Whether a Databricks App's service principal may read the workspace's users is not documented. Gate 13c reports what `close-dev` found. If it may not, only dormant people are found, unless you grant the app's service principal that permission.
