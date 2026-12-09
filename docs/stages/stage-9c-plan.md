# Stage 9c plan: governance and administration

The third part of the enterprise UI ([stage-9-plan.md](stage-9-plan.md)). Plans are approved automatically (CLAUDE.md rule 2), so this records what 9c builds and what the API adds for it, before building.

## Screens

1. **Configurations, maker-checker.**
   - Every kind the platform configures, each with its configurations and their latest versions.
   - A configuration's versions, with who made, submitted, approved and activated each, and when.
   - A version's specification, its validation problems as the server reports them, and what changed against the active version, path by path.
   - A new draft from the active version, edited as JSON and checked by the server on save; submit, approve, reject (with a reason), activate and retire, offered only when the server says the caller may.
2. **Roles and assignments.** Who holds which role where, granting a role to someone found by name or email, and revoking one. Nobody grants themselves a role (the server's rule).
3. **Delegations.** The approval authority you've delegated and been delegated, for a level and dates; delegating it to a colleague found by name, and revoking.
4. **The audit log.** Events newest first, filtered by action and actor, and the hash chain's verification with its progress, however long the log.
5. **Journaling and posting runs.** Each run for the working entity with its outcome, and starting one where the caller may.
6. **Reassigning a close task** (from 9b): the people picker on the checklist board.

## What the API adds

1. **A configuration version says what the caller may do to it** (`allowed_actions`: edit, submit, approve, reject, activate, retire), by the rules its transitions check: the role where the configuration lives, and separation of duties (no author approves or activates). A configuration says whether a new version may be started.
2. **Described answers** for configurations, role assignments, delegations, the audit log and the runs, checked against real answers.
3. **People search:** `GET /people?q=` finds up to 20 people by name, email or id, among those the caller may see by the directory's existing rules.
4. **The audit log newest first:** `GET /audit-events` takes `before` as well as `after`, so a screen pages back from the latest event.
5. **The chain's verification in slices:** `GET /audit-chain/verification?after=&prev=` checks up to 50,000 events from a position the caller gives and answers where it stopped, so a screen shows progress and no request runs long. Only the caller's own position is trusted to the caller; the server recomputes every hash. `python -m close_app.audit verify` still checks the whole chain in one go.

## Tests and gate 9c

- App tests for each addition, and every described answer checked against its model.
- Component tests for the configuration diff and the verification's progress.
- Browser tests: a configuration through draft, submit, approve and activate by two people; granting and revoking a role; a delegation; the audit log and a verification to the head; starting a run.
- Gate 9c: every 9b step as regression, with 9c's criteria.
