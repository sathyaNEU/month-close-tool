# ADR-0029: leavers

Status: proposed with Stage 13c. Date: 2026-12-09. Implements 13c of [stage-13-plan.md](../stages/stage-13-plan.md) ("13c decisions").

## Context

People leave. When the identity provider removes someone, Databricks deactivates or removes them in the workspace. Deactivating a user "does not remove its permissions or objects", and removing one "does not revoke their permission grants" ([users](https://docs.databricks.com/aws/en/admin/users-groups/users)): the app's grants are the app's to end.

A leaver can't sign in, so they can't act. But their own grants still count wherever the app asks who holds a role: reminders, an approval level's approvers, access reviews. An auditor reads a leaver who still holds a role as a failed control.

## Decision

- **Roles held through groups end on their own.** A person's groups stand at most a day after their last read (ADR-0028), and nobody reads a leaver's groups again.
- **The app keeps each person's last sign-in day:** `people.last_seen_on` (migration 0020).
  - It is written at most once a day per person and instance.
  - People seen before this stage start from the migration's day, so dormancy counts from the upgrade.
- **Two kinds of leaver are found**, among people who hold a grant of their own:
  - **dormant:** no request for 45 days (`CLOSE_LEAVERS_DORMANT_DAYS`, 1 to 3,650), or, never seen, a grant older than that;
  - **gone:** the workspace's users list the person as inactive, or not at all.
- **The scan.** Once a day (`CLOSE_LEAVERS_INTERVAL_S`), and at the app's first start, the app reads the workspace's users with its own identity: the SCIM users list, through the SDK's paging, a thousand a page.
  - It matches each grantee by their email, the user name the proxy sends, with case folded.
  - It marks the newly gone and clears anyone listed as active again. Each new mark is an audit event (`access.person_gone`).
  - **A person the list leaves out is looked up on their own** before being marked. A list read a page at a time can skip someone when another user leaves meanwhile. They are never marked on a day they were seen: the proxy let them in.
  - **A person the workspace lists as inactive is marked whenever it says so.** Deactivating someone is an administrator's act, and ends their sign-ins.
  - It records whether the list could be read, how many users it held and how many it refused to mark, in `workspace_directory`.
  - **A scan that reads an empty list, or would mark more than a fifth of the grantees gone at once,** marks nobody. Administration says so. One person may always be marked, and never all of two or more. A directory that seems to have lost that many people is more likely misread than emptied.
- **A request clears a gone mark:** the proxy let the person in.
- **Without the permission to read users**, nothing is marked gone, and only dormant people are found. The docs don't say whether an app's service principal may read the workspace's users ([users API](https://docs.databricks.com/api/workspace/users)). The app records what it found, `verify` reports it, and Administration says when it couldn't read them.
- **A person decides.**
  - The access page and access reviews mark each leaver: not seen since a day, inactive in the workspace, or not in the workspace.
  - A review item also shows the groups the app last read for the person.
  - A reviewer revokes their grants as anyone's, with a reason. Nothing is revoked automatically: that is the owner's choice to make (Needs your decision).
- **Who holds a role skips gone people:** reminders, escalations, approver lists and recurring journals' preparers don't count someone the workspace says is gone. A dormant person still counts: they may be on leave.
- **Locally,** the jobs emulator lists the dev people for the app's own credentials, and a test switch (`/__emulator/leaver`) makes one inactive or unlisted. frank, a dev user who holds nothing, is the one the tests mark gone and restore.

## Consequences

- A leaver's grants are flagged within a day of the workspace removing or deactivating them, if the app may read users; within 45 days of their last request otherwise.
- Reading the workspace's users is a list of every user once a day. That is 10 calls for 10,000 people, not one per person.
- Each person's request costs one more small update a day.
- A grant made to someone who never signs in is flagged dormant once it is 45 days old.

## Not chosen

- **Revoking automatically when the workspace says someone is gone:** a misread directory would revoke everyone's access at once. A reviewer decides, and the mass-marking guard keeps a misread from even flagging them.
- **Asking the workspace about each person with grants** (`Users?filter=userName eq …`): one call per person a day, 10,000 calls in an install of 10,000 people, where the list is 10.
- **Reading users with each person's forwarded token:** a leaver never signs in, so their token never arrives.
