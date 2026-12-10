# Administrator's guide

For the workspace administrator who installs and runs the month-close app in their own Databricks workspace. It covers installing, people and their access, personal data, tables already in Databricks, running the app, and upgrading. Restoring lost or damaged data is in the [disaster recovery runbook](disaster-recovery.md).

The data in a fresh install is empty, or sample data when installed with `--sample-data`. Sample data is generated, and is no one's accounting.

## 1. What an install is

One command installs everything into one workspace, under names taken from the install's own (`acme` below). Its docstring lists each object ([`tools/databricks_install.py`](../../tools/databricks_install.py)):

- **the app** `close-acme`, a Databricks App: the screens and the API, behind the workspace's single sign-on;
- **its database** `close-acme`, a Lakebase Autoscaling project: journals, approvals, roles, configurations, the close, and the audit log;
- **the engine's jobs** `close-acme-<job>`, serverless, running as their own service principal `close-acme-jobs`;
- **the catalog** `close_acme`: the engine's tables, the evidence volume and the engine's wheels;
- **two secret scopes**: `close-acme` holds the app's page-cursor key, and `close-acme-pii` the key that tokenizes personal data, which only the jobs read.

The app reads the catalog through the workspace's serverless SQL warehouse.

## 2. Installing

You need a workspace with Unity Catalog, serverless compute, Lakebase Autoscaling and Databricks Apps, and a workspace admin's credentials for the installer.

1. **Plan:** `databricks_install.py plan --install acme`. It lists each object, to create or kept, and changes nothing.
2. **Apply:** `databricks_install.py apply --install acme`. It creates what is missing, runs the database migrations and the engine's DDL, deploys the app behind its health check, and stops it again. A second `apply` changes nothing new.
3. **Verify:** `databricks_install.py verify --install acme`. It checks the database's roles, the engine's jobs, the read path, the backups and the personal-data key's scope, and it starts the app for its checks, then stops it.
4. **Start the app** when people are to use it: `databricks apps start close-acme`. It bills by the hour while it runs.

**The first administrator** is whoever ran `apply`. Their email becomes the bootstrap email, and they are made `platform_admin` the first time they sign in. That happens once in an install's life: revoking every administrator later never hands the role back.

### Sizing

`plan` and `apply` take how big the install runs. A size whose app instances could open more connections than Lakebase accepts is refused before anything is made.

| Option | What it sets | Default |
|---|---|---|
| `--lakebase-cu LOW:HIGH` | Lakebase's autoscaling range, 0.5 to 64 CU, at most 16 CU wide | `1:1` |
| `--app-size` | `medium`, `large` or `xlarge` | the workspace's default |
| `--app-instances` | 1 to 5 | 1 |
| `--app-setting NAME=VALUE` | one of the app's settings below | the app's own |

The app's settings an install may set:

| Setting | What it is | Default |
|---|---|---|
| `db_pool_size`, `db_max_overflow` | each instance's database connections, and the extra it may open at a peak | 10 and 10 |
| `db_pool_wait_s` | how long a request waits for a connection before a 503 with Retry-After | 2 |
| `query_concurrency`, `query_slot_wait_s`, `query_timeout_s` | the read path's concurrent queries per instance, the wait for a slot, and a query's limit | 4, 2 and 30 |
| `worker_threads` | each instance's request threads | 40 |
| `write_burst`, `writes_per_second` | each person's write limit (0 turns it off) | the app's own |
| `groups_ttl_s`, `groups_stale_s` | how long a person's groups are fresh, and how long they may stand when they can't be read again (at most a day) | 600 and 86,400 |
| `leavers_dormant_days` | after how many days without a request a person with grants is marked dormant | 45 |

## 3. People and their access

People sign in through the workspace's single sign-on. The app knows a person by the identity the Apps proxy forwards, and holds no passwords.

### Roles

A role is held in a scope: an entity (`US01`) or `GLOBAL`. Each role's actions are fixed ([`close_app.authz`](../../services/app/src/close_app/authz.py)):

| Role | For |
|---|---|
| `platform_admin` | granting and revoking roles, opening access reviews (GLOBAL) |
| `config_author`, `config_approver` | drafting configurations, and approving and activating them: two people |
| `journal_preparer` | preparing journals and close tasks |
| `journal_approver_l1` to `_l3` | approving journals at each level |
| `controller` | an entity's periods, the close, its access review |
| `auditor` | reading journals, the audit log and access; taking evidence away |
| `match_preparer`, `match_approver` | matching (with the match workbench, later) |
| `integration_client` | the ERP's machine identity: trial balances and posting confirmations |
| `pii_viewer`, `privacy_officer` | revealing personal data in a scope; the officer also erases |

**Separation of duties** holds however a role is held:
- nobody approves their own journal;
- nobody grants a role to themselves or to a group they are in;
- nobody decides a review of their own access.

### Granting to people and to groups

Administration's **Roles and access** page grants a role to a person, found by name, or to a group.

- **A group** is named as the workspace shows it. Its members hold its roles while the app knows them as members.
  - The app reads a person's groups with their own sign-in. This uses **user authorization**: the installer turns it on with its default scopes, which read a person's identity and nothing else.
  - The groups are fresh for `groups_ttl_s`. When they can't be read again, they stand for `groups_stale_s`, and after that the person holds only their own grants.
  - Granting a role to a group, or deciding a group's review item, needs your own groups read just now. While the workspace can't be asked, it waits.
  - A workspace admin who restricts apps' OAuth scopes to "None" turns user authorization off. Group grants then give nothing, Home tells each person so, and nobody can grant a role to a group.
- **Who is in a group** is your identity provider's to review. The app counts the members it knows of: those who have signed in within a day.

### Access reviews

An administrator opens a review over some scopes, with a due date ([ADR-0024](../adr/0024-compliance-evidence.md)).
- Each grant in those scopes is an item, a person's or a group's.
- A reviewer who may review that scope keeps it, or marks it for revocation with a reason.
- Closing the review, once every item is decided, revokes the marked grants. Every step is audited.

### Leavers

When someone leaves, your identity provider removes them, and Databricks deactivates or removes them in the workspace. The app's own grants outlive that ([ADR-0029](../adr/0029-leavers.md)).

- **Roles through groups end on their own** within a day.
- **The app marks leavers among people with grants of their own:**
  - **dormant:** no request for `leavers_dormant_days`;
  - **gone:** the workspace lists them as inactive, or not at all. The app reads the workspace's users once a day with its own identity, and looks up anyone the list leaves out on their own. If the workspace doesn't let the app's service principal read users, only dormant people are found, and the Roles and access page says so.
  - A scan that reads an empty list, or would mark more than a fifth of the grantees at once, marks nobody, and the Roles and access page says so: check the workspace's users.
- **The marks show** on the Roles and access page and in access reviews. A reviewer revokes the grants. Nothing is revoked automatically.
- Reminders and approver lists skip people the workspace says are gone.

## 4. Personal data

Personal values in the landing data (buyers, sellers, tracking numbers, bank text) are tokens where they land. The values themselves are only in the vault ([ADR-0027](../adr/0027-tokenized-personal-data.md)).

- **`pii_viewer`** reveals a token's value in their scope, for a case reference. Every reveal is audited before its answer leaves.
- **`privacy_officer`** also erases a person from the vault, for a data-subject request. The tokens stay in the books, which keep balancing.
- **The tokenizing key** lives in the `close-acme-pii` secret scope, which only the jobs' service principal reads. Never rotate it: a new key gives every value a new token.

## 5. Tables already in Databricks

A data source for matching may read a table already in your workspace, such as a bank feed, a processor's settlements or an ERP extract, instead of a landing table or uploaded files ([ADR-0038](../adr/0038-tables-already-in-databricks-as-data-sources.md)).

1. **Grant read access** to two service principals: the app's (Databricks Apps makes one for `close-acme`), which reads the table's columns, and the jobs' (`close-acme-jobs`), which reads its rows. Each needs `USE CATALOG` on the table's catalog, `USE SCHEMA` on its schema, and `SELECT` on the table:

   ```sql
   GRANT USE CATALOG ON CATALOG finance TO `<principal>`;
   GRANT USE SCHEMA ON SCHEMA finance.bank TO `<principal>`;
   GRANT SELECT ON TABLE finance.bank.statement_lines TO `<principal>`;
   ```

   The installer grants nothing outside the install's own catalog, and the app finds only what it was granted.
2. **Register the table** on Transaction Matching's Registered tables page, by its three-part name, as a `platform_admin`. Only a Delta table outside the install's own catalog is taken, since each run pins the version it reads: a view isn't. A table has 500 columns at most, and an install 200 tables.
3. **Author a data source** that reads it, as any other: the builder offers it beside the landing tables, with its columns typed as the matching rules read them. Floating-point and nested columns aren't offered: amounts come from decimals.

When the table's columns change, **read them again** on the same page. A data source version is checked against them when it is next saved, and a run reads them as they are when it starts. A table is **removed** once no data source version names it.

Such a table's personal data isn't tokenized: 11d's tokens cover the landing data the platform writes. Map no personal column, or register a Delta table made without them (T64 in the [threat model](../security/threat-model.md)).

## 6. Running the app

- **Health.**
  - `/healthz` answers while the process runs.
  - `/readyz` answers only when the database's schema is at the app's head and its dependencies (the Jobs API, the read path) answer. A deployment waits for it.
- **Logs** are one JSON line per event, each with the request's id from the Apps proxy (`X-Request-Id`). A problem's answer carries the same id, and the screens show it as the problem's reference.
- **Busy answers.** When an instance has no database connection or read slot free within its wait, it answers 503 with `Retry-After`, and the screens retry. Persistent 503s mean the install needs more instances, a larger Lakebase range, or larger pools (Sizing).
- **Scheduled work** runs on one instance at a time, whatever the number of instances:
  - reminders and escalations;
  - recurring journals;
  - polling the engine's runs;
  - the leavers' scan;
  - purges of expired keys, delivered outbox events and old reminders.
- **The audit log** is a hash chain. Administration's Audit log page verifies it to its head; an auditor may too.

## 7. Upgrading

Upgrade with the new release's installer: `databricks_install.py apply --install acme`, with the same sizing.

- It uploads the new release and runs its migrations, which go forward only, before the new app is deployed. Readiness holds the new app back until the schema is at its head.
- Take a Lakebase snapshot first, or note the time: the runbook's first case restores the database to any second of the last 7 days.
- `verify` afterwards checks the install as after a first install.

## 8. Removing an install

`databricks_install.py remove --install acme --confirm close-acme` deletes the app, the jobs, the secret scopes, the catalog, the Lakebase project and the installer's folder, after the app's name is typed again.

- The jobs' service principal leaves the workspace. It stays an identity of your account until an account admin deletes it, and a later install of the same name reuses it.
- **Removal deletes the data.** Export what you need first: the period's evidence packs, and the audit log.

## 9. Not yet in this release

- **Machine clients on Databricks** (13b): how an integration such as your ERP signs in waits for your decision (T42). Locally, the ERP holds `integration_client` through the same proxy as people.
- **The match workbench** waits for the Spark rule compiler.
- **A second region,** and a third party's penetration test, wait for you.
