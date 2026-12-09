## What this part delivers

The third part of the enterprise UI ([stage-9c-plan.md](stage-9c-plan.md)): governance and administration, built and tested on the local stack with no Databricks compute. The decisions are in [ADR-0022](../adr/0022-the-enterprise-ui.md)'s "Stage 9c" section.

- **Configurations, maker-checker.**
  - Every kind the platform configures (14), each with its configurations and their latest versions; a "waiting for you" mark where the caller may approve or activate.
  - A configuration's versions, and a chosen version's specification, who created, submitted, approved, activated and retired it, and what changed against the version in force, path by path, with records matched by the field that names them.
  - A new configuration, the next version from an existing one, or an edit of a draft, as JSON. The server checks it on save and its problems are listed by path; a text that isn't JSON is refused before it is sent.
  - Submit, approve, reject (with a reason), activate, and retire (from a date after it took effect), offered only when the server says the caller may.
- **Roles and access.** Who holds which role where, filtered as you type; granting a role to a colleague found by name, and revoking one, after confirming.
- **Delegations.** The approval authority you delegated and that was delegated to you, with each one's state (upcoming, in effect, ended, ended early); delegating to a colleague found by name, for some entities and dates; ending one early.
- **The audit log.** Events newest first, filtered by action and actor, older pages on request; for an auditor of the whole platform, the hash chain verified from the first event to the head, with its progress.
- **Journaling and posting runs.** Each run for the working entity with its outcome, refreshed while one is working, and starting one where the caller may.
- **Reassigning a close task** on the checklist board: a new preparer (a manual task only), a new reviewer, or both, found by name.
- **What the API adds for it** (each with tests, and described in the OpenAPI document):
  - each configuration version lists the caller's allowed actions;
  - people search by name, email or id;
  - the audit log newest first, and the chain's verification a slice at a time;
  - described answers for configurations, roles, users, assignments, delegations, the audit log and the runs.

## Results

The gate's report, [stage-9c-report.md](stage-9c-report.md), is the record.

## The gate's result

The first run of gate 9c tested 7f3ade2 and took 164 minutes. 41 of its 42 steps passed, and 156 of its 159 criteria. Its last step started `close-dev`, checked it and stopped it again.

- **The failure.** It was one browser test, counted by three criteria: 9c's browser-suite criterion, and 9a's and 9b's as regression. The suite ran 52 tests and 51 passed. The test that failed was "an administrator grants a role to a colleague found by name, and revokes it", in Chromium.
- **The cause.** axe found the grant dialog's main button below the contrast threshold. The screenshot taken at the failure shows that button as it should be, white on blue, which passes. The button had just turned from disabled to enabled as the form became complete, and axe read its colours halfway through that transition.
- **The fix.** The browser suite's accessibility check (`expectAccessible`) now waits for every finite animation on the page to finish before axe reads it.
- **The rerun.** Gate 9c runs again in the shared run with 8c-1, 8c-2, 10b, 10c and 10d, on the commit with the fix, and that run writes this report anew. The failed report stays in the branch's history.

## Found and fixed while building

1. **The audit chain could only be verified from the command line**, in one pass. A screen can't wait for a pass over millions of events, so the server now verifies a slice at a time from a position the caller gives, and the command line runs the same slices with one head read first.
2. **A new colleague couldn't be found to be given a role.** The people directory shows a caller only colleagues with a role in their entities, so someone who had only signed in was invisible to everyone. An access administrator now sees everyone who has signed in.
3. **The search's wildcards.** A name holding `%` or `_` would have matched everything; they are taken literally.

## Where the build differs from the plan

1. **Specifications are edited as JSON,** with the server as the validator. Forms for each kind can follow without changing the API.

## Needs your decision

1. **Nothing blocks the next part.** Stage 9 is complete with 9c; the roadmap's next items are 8c, then 10b to 10d.
2. **Still open from 10a:** what `X-Forwarded-User` looks like on the dev workspace (`/api/v1/whoami` in your browser), whenever convenient.
