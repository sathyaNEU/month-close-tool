# ADR-0028: roles granted to groups

Status: proposed with Stage 13a. Date: 2026-12-09. Implements 13a of [stage-13-plan.md](../stages/stage-13-plan.md) ("13a decisions").

## Context

An install for 10,000 people can't grant each person their roles one at a time, nor keep those grants right as people join, move and leave. A company keeps that in its identity provider, as groups, and syncs them to Databricks. The Databricks Apps proxy forwards who a person is (`X-Forwarded-User`, `X-Forwarded-Email`, `X-Forwarded-Preferred-Username`), but not their groups. With user authorization, it also forwards the person's own token in `X-Forwarded-Access-Token`. That token's default scopes, `iam.current-user:read` and `iam.access-control:read`, let an app read the person's identity, and no data or compute.

Until this stage, the app read a person's roles from `role_assignments` by their id on every request. Everything that asks who holds a role read the same table: reminders, an approval level's approvers, access reviews and the people directory.

## Decision

- **A grant names a person or a group.** Group grants have their own table, `group_role_assignments`: the group's name as the workspace shows it, the role, the scope, who granted it and when, and its revocation.
  - The rules are a person's grant's: a platform administrator grants and revokes it at `GLOBAL`, and every change is audited (`access.grant_group`, `access.revoke_group`).
  - There is one active grant per group, role and scope, and grants are never deleted.
- **A person's groups come from Databricks, read as them.** On a request with a token, the app asks the workspace's identity endpoint for the current user (SCIM `/Me`) with that token, behind one interface (`GroupSource`).
  - It uses the answer only when the endpoint's person is the proxy's person (their email). Otherwise it uses no groups and keeps nothing.
  - It takes exactly one well-formed token. The proxy strips any a client sends.
  - Locally, the dev proxy forwards a stand-in token for each dev user, and the jobs emulator answers `/Me` with their groups from a fixture.
  - On Databricks, every create and update of the app asks for the person's token to be forwarded, and names no scopes of its own: the defaults apply only when an app names none, and a workspace refuses them by name.
- **Groups are cached in the database, and the cache fails closed.**
  - A person's groups are kept in `group_memberships` (person, groups, when read), shared by every instance, and in each instance's memory while fresh.
  - They are fresh for 10 minutes (`CLOSE_GROUPS_TTL_S`), then read again.
  - When they can't be read, the last read stands for up to a day (`CLOSE_GROUPS_STALE_S`). After that, or without a token (user authorization off), the person holds only their own grants.
  - A read waits at most 2 seconds (`CLOSE_GROUPS_TIMEOUT_S`). The settings can't let a read stand past a day.
- **What a group gives is a role like any other.**
  - A person holds the union of their own grants and their groups', read in one statement with their roles.
  - Separation of duties counts a role however it is held.
  - Nobody grants a role to a group they are in, or decides a review item of one. A granter or reviewer whose groups aren't known is refused (409), because the app can't tell that they aren't in the group.
- **Who holds a role** is one view, `effective_roles`: people's own grants, and the grants of the groups in each person's membership read within the last day. Reminders, escalations, approvers, close and workflow configurations, delegations and the people directory all read it. It counts everyone who has signed in within that day, as a person must sign in to act.
- **Access reviews cover group grants.**
  - A review lists each active group grant in its scopes as an item, with how many members the app knows of.
  - It is kept, or revoked with a reason, by someone who may review that scope and isn't in the group.
  - Closing the review revokes the marked grants, each audited.
- **The UI:**
  - Administration's access page grants a role to a group, found by its name, and revokes it.
  - An access review shows its group items.
  - Home shows each person's roles and where each comes from: granted to them, through a group, or both.

## Consequences

- An install grants roles to its identity provider's groups once, and people joining or leaving a group gain or lose its roles within 10 minutes, at most a day if the workspace can't answer.
- A person must sign in for the app to know their groups. Until then, reminders and approver lists don't count them through a group, and a review's "members known" counts only those who have signed in within a day. Who is in a group is the identity provider's to review: a person's token can't list a group's members.
- With user authorization off, group grants give nothing, and the screens say so: Home tells the person, and Administration can't grant a role to a group.
- Each request costs at most one read of the shared cache. A read of the identity endpoint happens only when that cache is older than 10 minutes.
- The endpoint is SCIM's `/Me`. If the dev workspace shows that IAM v2's list of a principal's groups suits better (nested groups), only the `GroupSource` changes.

## Not chosen

- **Reading every group's members with the app's own identity** (the SCIM groups API) would need the app's service principal to read the whole directory, and a sync to keep it current. Reading each person's own groups as them needs nothing beyond user authorization's default scopes.
- **A group header from the proxy:** the Apps proxy forwards none.
- **Granting by the group's id:** ids survive a rename in the identity provider, but names read better in a review. Names are used unless the owner chooses ids (stage-13-plan, "Needs your decision").
- **No cache:** reading the endpoint on every request would add its latency to each request and fail every request when it is down.

## Corrected with Stage 13c

A review of 13a found these. Migration 0019 was already on the dev workspace, so migration 0020 carries the schema's part.

- **Each read carries its own standing window.** A membership stores `stands_until`, set from the storing instance's `CLOSE_GROUPS_STALE_S`. `effective_roles` and the counts of known members use it. Before, the view counted any read of the last day, so a shorter setting left the database and the app disagreeing: a delegate could act with roles their delegator no longer held.
- **Memory never extends freshness.** An instance keeps a person's groups until the read's own fresh time ends, not a full ten minutes from when it loaded them. Before, leaving a group could take twice the window.
- **An outage backs off.** After the identity endpoint fails, an instance doesn't ask it again for 30 seconds, and keeps the standing groups in memory meanwhile. Before, every request waited for a timeout. A refusal of one person's token is theirs and backs off nobody. Malformed HTTP answers count as failures.
- **A slower read never overwrites a newer one.** A read is stored under the moment it was asked for, and only replaces an older read.
- **Separation of duties needs fresh groups.** Granting a role to a group, or deciding a group's review item, is refused while the person's groups only stand: they may have joined the group since their last read.
- **The evidence pack carries group grants.** A period's pack holds the groups' grants in its entity or global, their review items, and the access events of no one entity: global grants, and people found gone.
