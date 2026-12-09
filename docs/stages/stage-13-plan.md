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
  - every create and update of the app turns on user authorization with its default scopes, and `verify` checks it.
- **Gate 13a's item 6 is split.** The gate checks what the dev workspace proves without a browser sign-in: the token is forwarded with the default scopes, and the identity endpoint gives a person's groups as the app reads them. It counts the people whose groups the app has read there. Your one sign-in completes it.

## Needs your decision

1. **13b:** T42, how integrations sign in (a service principal through the Apps proxy, or the app's own client credentials).
2. **13a:** one browser sign-in to `close-dev` with user authorization on, to prove the endpoint (decision 6).
3. **Group names or ids:** the plan names groups as the workspace shows them. If your identity provider renames groups, grants by id survive a rename; names read better in a review. The plan takes names unless you say otherwise.
