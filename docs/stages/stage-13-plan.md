# Stage 13 plan: identity at scale

An install for 10,000 people can't grant each person their roles one at a time, nor keep those grants right as people join, move and leave. A company manages that in its identity provider, as groups, and syncs them to Databricks. This stage lets a role be granted to a group. These decisions were approved automatically, as you asked for plans.

## Three parts

- **13a, roles granted to groups** (`make gate-13a`), built now.
- **13b, machine clients** (waits for your decision on T42): an integration signing in as a service principal, with its own grants and limits.
- **13c, leavers** (after 13a): people the workspace no longer knows lose what they held directly, through the access review, with what they still hold through groups shown beside it.

## What 13a starts from

- **The proxy forwards the person, not their groups.** Databricks Apps forward `X-Forwarded-User`, `X-Forwarded-Email` and `X-Forwarded-Preferred-Username` (the IdP's identifier, email and user name), and no group header ([HTTP headers](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/http-headers)).
- **User authorization forwards the person's token** in `x-forwarded-access-token`. Its default scopes, `iam.current-user:read` and `iam.access-control:read`, "allow the app to retrieve basic user identity information", and no data or compute. A workspace admin can restrict apps' OAuth scopes, and "None" turns user authorization off ([authorization](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/auth)).
- **Databricks' IAM v2** lists a principal's direct and nested groups (`GET /api/2.0/identity/principals/{id}/transitive-parent-groups`). The docs don't say who may call it, and workspace-local groups stay on SCIM ([IAM v2](https://docs.databricks.com/aws/en/admin/users-groups/scim/migrate-to-iam-v2)).
- **The app today** reads a principal's roles from `role_assignments` by user id, on every request, and everything that asks who holds a role (reminders, the approvers of a level, access reviews) reads the same table.

## 13a decisions

1. **A grant names a group or a person.** Group grants get their own table, `group_role_assignments`: the group's name as the workspace knows it, the role, the scope, who granted it and when, and revocation. It has the same rules as a person's grant:
   - granted and revoked by a platform administrator at GLOBAL;
   - audited;
   - one active grant per group, role and scope.
2. **A person's groups come from Databricks, as them.** On a request, the app reads the person's groups with their own forwarded token, from the workspace's identity endpoint for the current user. It needs nothing beyond user authorization's default scopes.
   - Behind one interface (`GroupSource`). If the endpoint the dev workspace proves (decision 6) is IAM v2's, only the source changes.
3. **Groups are cached, and the cache fails closed.**
   - A person's groups are kept in Postgres (`group_memberships`: person, groups, when read), so every instance shares them, and a request reads them in the one query that reads the person's roles.
   - They are read again after 10 minutes (a setting).
   - When they can't be read, the last ones stand for 24 hours (a setting); after that, the person holds only their own grants.
   - A request without a token (user authorization off) uses only the person's own grants, and Administration says so.
4. **What a group gives is a role like any other.**
   - A person holds the union of their own grants and their groups'.
   - Separation of duties counts a role however it is held: nobody approves their own journal because they hold the approver's role through a group.
   - Who holds a role in an entity (reminders, escalations) counts the people whose cached groups carry it. That is everyone who has signed in within the cache's life, as a person must sign in to act.
5. **Access reviews cover group grants.**
   - A review lists each group grant in its scopes as an item: keep, or revoke with a reason.
   - The members the app knows of are shown beside it.
   - A person's own grants are reviewed as before.
6. **Proved on the dev workspace before the gate.**
   - With user authorization on `close-dev`, the identity endpoint's answer for a signed-in person gives their groups.
   - That needs a person to sign in through the browser: you, once. The installer's `verify` checks the rest.
   - Locally, the dev proxy forwards a stand-in token for each dev user, and the jobs emulator answers the identity endpoint with their groups from a fixture.
7. **The UI:**
   - Administration's access page grants a role to a group as to a person, found by name.
   - Each person's roles say where they come from.
   - The review shows group items and their known members.

## Gate 13a

Every Stage 12a criterion runs as regression, and:

1. **A group's grant gives its members the role in its scope**, and revoking it takes the role away at the next read. The authorization matrix holds with every role held through a group.
2. **Separation of duties counts roles held through groups.**
3. **The cache fails closed:**
   - a person's groups are read again after their time;
   - a failed read keeps the last ones only as long as allowed;
   - no token means only the person's own grants.
4. **Reminders and approver lists find people who hold a role through a group.**
5. **Access reviews keep or revoke group grants,** with the members shown, and closing a review revokes what it marked.
6. **On the dev workspace:** a signed-in person's groups were read with their token, and a group grant gave them its role (your one sign-in).
7. **In the browser suite:** a group granted a role, a member acting with it, the grant revoked.

## 13a as built

- **As decided** ([stage-13a-summary.md](stage-13a-summary.md), [ADR-0028](../adr/0028-roles-granted-to-groups.md)), with two additions:
  - Home shows each person's roles and where each comes from;
  - every create and update of the app asks for the person's token to be forwarded, naming no scopes so the defaults apply (the dev workspace refused them named), and `verify` checks user authorization is on.
- **Gate 13a's item 6 is split.** The gate checks what the dev workspace proves without a browser sign-in: user authorization is on with its default scopes, and the identity endpoint gives a person's groups as the app reads them. It counts the people whose groups the app has read there. Your one sign-in completes it.

## 13c decisions

People leave. When the identity provider removes someone, Databricks deactivates or removes them in the workspace, but deactivating "does not remove its permissions or objects" ([users](https://docs.databricks.com/aws/en/admin/users-groups/users)). The app's grants are the app's to end. A leaver can't sign in, so they can't act. Their own grants still count wherever the app asks who holds a role (reminders, approvers, access reviews), and an auditor reads a leaver who still holds a role as a failed control.

1. **Roles through groups end on their own.** A person's groups stand at most a day after their last read, and nobody reads a leaver's groups again.
2. **The app knows when each person last signed in.** The people directory keeps the day of each person's latest request, written at most once a day per person.
3. **Two kinds of leaver are found,** once a day by the scheduler, among people who hold a grant of their own:
   - **dormant:** no request for 45 days (a setting);
   - **gone:** the workspace says the person is inactive, or doesn't know them.
     - The app asks with its own identity, by the person's email (SCIM `Users`).
     - The docs don't say whether an app's service principal may read users ([users API](https://docs.databricks.com/api/workspace/users)), so the dev workspace proves it: the app records at its start whether it can read the directory, and `verify` reports it.
     - Without that permission, only dormant people are found, and Administration says so.
4. **A person decides.** Found people are marked on Administration's access page and in the next access review, with what they still hold through groups beside it. A reviewer revokes their grants as anyone's, with a reason. Nothing is revoked automatically unless you choose that (below).
5. **Who holds a role skips gone people.** Reminders and approver lists don't count someone the workspace says is gone.

## Gate 13c

Every Stage 13a criterion runs as regression, and:

1. **A person's last sign-in day is kept,** written at most once a day per person and instance.
2. **Dormant and gone people are found** among those who hold a grant of their own. The directory is asked with the app's identity, and without it only dormant people are found.
3. **The access page and access reviews mark them,** with what they hold through groups, and revoking their grants works as for anyone.
4. **Reminders and approver lists skip gone people.**
5. **On the dev workspace:** whether the app's identity may read the workspace's users is recorded and reported.
6. **In the browser suite:** a dormant person marked in a review, and their grant revoked.

## 13c as built

- **As decided** ([stage-13c-summary.md](stage-13c-summary.md), [ADR-0029](../adr/0029-leavers.md)), with three additions:
  - a scan that would mark more than a fifth of the grantees gone at once marks nobody;
  - a request clears a gone mark;
  - a grant never used becomes dormant after the days.
- **Gate 13c's browser test** marks a person the workspace no longer lists, not a dormant one: on the stack, nobody can be 45 days old. The dormant marks are held by the app tests.

## Needs your decision

1. **13b:** T42, how integrations sign in (a service principal through the Apps proxy, or the app's own client credentials).
2. **13a:** one browser sign-in to `close-dev` with user authorization on, to prove the endpoint (decision 6).
3. **Group names or ids:** the plan names groups as the workspace shows them. If your identity provider renames groups, grants by id survive a rename; names read better in a review. The plan takes names unless you say otherwise.
4. **13c: revoking automatically.** Whether the grants of people the workspace says are gone are revoked without a reviewer after some days (30?), or always by a reviewer, as planned.
5. **13c: the app reading the workspace's users.** If gate 13c reports that `close-dev`'s service principal may not read them, only dormant people are found, unless you grant it that permission.
