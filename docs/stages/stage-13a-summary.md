# Stage 13a summary: roles granted to groups

## What this part delivers

The first part of Stage 13 ([stage-13-plan.md](stage-13-plan.md), "13a decisions" and "Gate 13a"), with its record in [ADR-0028](../adr/0028-roles-granted-to-groups.md). An install for 10,000 people grants roles to its identity provider's groups, and people gain and lose them as they join and leave those groups.

- **Group grants** (migration 0019): `group_role_assignments` holds a group's name as the workspace shows it, the role, the scope, who granted it, and its revocation.
  - A platform administrator grants and revokes it at `GLOBAL` (`POST /api/v1/group-role-assignments`, `…/{id}:revoke`), and the audit log records both.
  - There is one active grant per group, role and scope. The list pages and searches like people's grants.
- **A person's groups, read as them.**
  - With user authorization, the Apps proxy forwards each person's token. The app asks the workspace's identity endpoint for the current user (SCIM `/Me`) with it, and needs nothing beyond user authorization's default scopes.
  - It uses the answer only when that identity is the proxy's person.
- **A cache that fails closed** (`group_memberships`, and each instance's memory):
  - a person's groups are fresh for 10 minutes;
  - when they can't be read again, the last read stands at most a day;
  - after that, or without a token, the person holds only their own grants.
  - The settings can't stretch a read past the day the database counts.
- **One answer to who holds a role.** The `effective_roles` view joins people's own grants with their groups' grants. Reminders, escalations, an approval level's approvers, close and workflow configurations, delegations and the people directory all read it, so a role held through a group counts wherever a role counts.
- **Separation of duties counts a role however it is held.**
  - Nobody grants a role to a group they are in, or decides a review item of one.
  - A granter or reviewer whose groups the app doesn't know is refused, because the app can't tell that they aren't in the group.
- **Access reviews cover group grants.** A review lists each group grant in its scopes with the members the app knows of. Each is kept or revoked with a reason, and closing the review revokes the marked ones.
- **The UI:**
  - Administration's access page grants a role to a group and revokes it.
  - A review shows its group items, to keep or revoke.
  - Home shows each person's roles and where each comes from: granted to them, through a group, or both.
  - When the app doesn't know a person's groups, Home says so, and an administrator can't grant a role to a group.
- **Locally:**
  - the dev proxy forwards a stand-in token for each dev user;
  - the jobs emulator answers the identity endpoint with their groups: alice in Finance US, bob in Finance EU, carol in Close Reviewers, dave in Platform Admins, erin in Approvers US.
- **On Databricks:**
  - every create and update of the app asks for each person's token to be forwarded, and names no scopes of its own, so user authorization's defaults apply (`iam.access-control:read`, `iam.current-user:read`). The dev workspace refused them named: they apply only when an app names none. This holds on `close-dev` and in an install;
  - `verify` checks that user authorization is on with its default scopes, and that the identity endpoint, read as the person running `verify`, gives their groups as the app reads them;
  - the migration job checks that the app's role can't delete group grants or write the view, and counts the people whose groups the app has read.

## Results

The gate's report, [stage-13a-report.md](stage-13a-report.md), is the record once it has run. Before it:

| Check | Result |
|---|---|
| App tests | 389 passed, 1 expected failure (the recomputed chain ADR-0014 accepts): a group's grant given and taken, the cache's windows and its failures, separation of duties, reminders, access reviews' group items, the window settings (5), the authorization matrix with every role held through a group, and the new writes replayed |
| Unit tests | 661 passed: every create and update of the app turns on user authorization, and `verify`'s identity checks |
| Jobs emulator | the identity endpoint gives a dev user's groups for their token, and refuses another |
| UI | type check, lint, and 47 unit tests: where a person's roles come from (2) |
| On the stack | the stack tests for identity and groups, 18 passed: a person's groups read with the token the dev proxy forwards, a group's grant reaching its member until it is revoked, no grant to one's own group. The browser suite, 61 passed and 2 skipped (two close tests that need the periods the stack test suite makes), the group test among them. It found one existing test whose search for the "Grant a role" button now also matched "Grant a role to a group", and asks for the exact name now |

## Gate 13a

`make gate-13a` runs every Stage 12a step as regression (47 steps, 222 criteria) and adds 8 criteria, the plan's seven and the records.

**Item 6 is split.** The plan's item 6, a signed-in person's groups read with their token on the dev workspace, needs someone to sign in through a browser. The gate checks everything short of that:

- user authorization is on, with its default scopes;
- the identity endpoint gives a person's groups as the app reads them;
- Lakebase is at 0019 with the group grants' rules.

The criterion's detail counts the people whose groups `close-dev` has read through the app: none until you sign in once.

## Corrected after a review

A review of 13a's code found no way to gain a role, but six defects, corrected with 13c (ADR-0028, "Corrected with Stage 13c"):

- each read of a person's groups now carries its own standing window, which the database's view honours;
- an instance no longer extends a read's freshness;
- an outage of the identity endpoint backs off instead of holding every request;
- a slower read can't overwrite a newer one;
- granting a role to a group, or deciding a group's review item, needs groups read just now, not only standing;
- the period's evidence pack carries group grants, their review items, and the global access events.

## Needs your decision

1. **One browser sign-in to `close-dev`**, to prove decision 6.
   1. Tell me when you can. I start `close-dev`.
   2. You open its address, accept the app's request to read your identity (Databricks asks once per app and set of scopes), and open Home.
   3. I check that your groups were read, grant a role to one of them, see it reach you, revoke it, and stop the app again.
2. **13b: T42**, how integrations sign in: a service principal through the Apps proxy, or the app's own client credentials.
3. **Group names or ids.** Grants name groups as the workspace shows them, which reads better in a review. If your identity provider renames groups, grants by id would survive a rename. Names stay unless you say otherwise.
