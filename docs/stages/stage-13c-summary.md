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

## Needs your decision

1. **Revoking automatically.** Gone people's grants wait for a reviewer, as planned. Should the app revoke them by itself after some days, say 30? A misread directory is the risk it would carry.
2. **The app's identity reading users.** Whether a Databricks App's service principal may read the workspace's users is not documented. Gate 13c reports what `close-dev` found. If it may not, only dormant people are found, unless you grant the app's service principal that permission.
