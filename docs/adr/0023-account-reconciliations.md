# ADR-0023: account reconciliations

Status: proposed with Stage 8c. Date: 2026-12-09. Implements, on sample inputs, the first part of the roadmap's Stage 8c: account reconciliations, certified with separation of duties, and the close waiting for them. The second part, 8c-2, adds a job that computes supporting balances from the lake.

## Context

8b's close (ADR-0020) left account reconciliations to 8c. The plan's "8c decisions" ([stage-8-plan.md](../stages/stage-8-plan.md)) set out what they are; this records how they are built.
- **BlackLine's account reconciliations** are the model: attributes per account (risk, frequency, preparer, reviewer and approver), reconciling items in three classes (timing, adjustment, list component), auto-certification rules for low-risk accounts, and certification with separation of duties.
- **GL balances live in the Databricks GL**, read through the read path and never inside a database transaction, as 8b's checks read them.
- **The close** already waits for its checklist's tasks, and for every GL check made after the ledger's last change (ADR-0020).

## Decision

**Reconciliation profiles are configuration:** a `reconciliation_profiles` kind, one active at a time, through the maker-checker API like every other rule.
- **Each profile** names the account it reconciles, optionally the entities it is limited to, a risk rating (low, medium, high), a frequency (monthly, or quarterly in each quarter's last month), a preparer and a reviewer (an approver as well for high risk), where its supporting balance comes from (entered by the preparer in 8c-1), a tolerance per functional currency (zero unless given), and optionally an auto-certification rule (never for high risk).
- **Checked when saved:** unique ids, an account reconciled at most once in an entity, three different people, an account in the chart, entities in the entity set. On activation, the preparer must hold `close.prepare`, and the reviewer and approver `close.review`, in every entity the profile applies to.

**Generating a period's reconciliations.** The controller generates them for an entity and period: one per profile due, each a frozen copy of its profile (its people, risk, tolerance in the entity's functional currency, and rule), so a later version never changes a close in progress.
- **Generating again** adds only the reconciliations a later version made due, and never changes one already generated.
- **Items carry forward.** A new reconciliation copies the listed items of the latest earlier certified reconciliation of its profile, keeping the day each arose and pointing to the item it came from. An adjustment whose journal has posted by then isn't carried: the ledger holds it now.

**Balances.** A reconciliation compares the account's closing balance in the GL with its supporting balance.
- **The GL balance** is read through the read path, outside any transaction, after the Postgres time is taken, as 8b's checks do. The reconciliation records the balance, the period's net activity, its number of GL lines, and that time.
- **Reading again:** an unchanged balance keeps the reconciliation's sign-offs and makes it current again; a balance that moved sends it back to open, its sign-offs cleared (the balance they attested is gone). A read older than the one recorded is ignored.
- **The supporting balance** is entered by the preparer with its source and document, while the reconciliation is open.
- **The unexplained difference** is the GL balance, less the supporting balance, less the listed items, in exact integers of minor units.

**Reconciling items** explain the difference: a timing item (with the day it is expected to clear), a required adjustment, or a list component. Each has a signed amount that is never zero, a description, a reference and the day it arose, never after the period. Its age at the period's end puts it in a bucket: 0-30, 31-60, 61-90 or over 90 days. An item can be linked to a journal of the same entity. A removed item keeps its row, marked removed. A reconciliation lists at most 1,000 items; a longer list belongs in a supporting schedule (8c-2).

**Certification** moves `open -> prepared -> certified`, and for high risk `prepared -> reviewed -> certified`.
- **Who acts.** Its preparer refreshes it, enters the supporting balance and the items, and prepares it once the unexplained difference is within the tolerance. Its reviewer reviews it, which certifies it below high risk. For high risk, its approver approves it after the review.
- **Separation of duties.** Nobody reviews their own preparation, and the approver is neither the preparer nor the reviewer of it; the table's constraints enforce both too. Every sign-off needs the GL balance current.
- **Back to open.** The reviewer (of a prepared one) or the approver (of a reviewed one) sends it back with a reason. The controller reopens one with a reason, a certified one included, and reassigns one that isn't certified, to people holding the role.
- **A 409, not a 403,** for acting on a reconciliation assigned to someone else, as for close tasks.
- **Answers list the allowed actions** (refresh, edit, prepare, review, approve, send back, reopen, reassign) by the same rules, so a screen offers only those.

**Auto-certification**, for low and medium risk, when the profile has a rule. A refresh that leaves a reconciliation open tries it:
- `zero_balance`: the GL balance and the supporting balance are both zero;
- `no_activity`: no GL lines in the period (offsetting entries are activity), at the balance last certified;
- `within_tolerance_of_last`: the balance is within the tolerance of the one last certified.

The rule uses the entered supporting balance or, when none is entered, its own: zero for `zero_balance`, otherwise the last certified one's. The difference must still be within the tolerance. When the rule holds, the reconciliation is certified by `system:auto-certification`, with the rule's evidence; when it doesn't, the refresh's history says why. A person who sends one back or reopens it turns its rule off for that period, so a person certifies it.

**Moves take turns** on an entity's period (an advisory lock), then hold the period `FOR SHARE`. They happen only while it takes entries (open or soft-closed), and never interleave with its close.

**The close.**
- **A period with reconciliations** closes only when every one is certified on a GL balance read after the ledger last changed. This holds with or without a checklist; a period without reconciliations closes as before.
- **The `reconciliations_certified` check**, for a checklist's automatic task, passes when every reconciliation the active profiles make due is generated and every generated one is certified and current. It is one of the GL checks, so the task is out of date once the ledger changes after it.

**History and audit.** Every move adds a row to the insert-only `reconciliation_events` and an audit event. Refreshing a whole period writes one audit event for the period, plus one for each reconciliation it sent back to open or certified; the history keeps every read.

**Who.** Reads need `journal.read`. Generating, refreshing a whole period, reopening and reassigning need `period.manage`; a reconciliation's own refresh, its supporting balance, its items and preparing it, `close.prepare`; reviewing, approving and sending back, `close.review`.

**Migration 0011** adds the kind and the check, and the reconciliation, item and history tables. The app may not delete reconciliations or items, nor change their history. The downgrade refuses while a reconciliation, a profile or a task with the check exists.

## Consequences

- **The ledger's last change is per entity**, as for 8b's checks: a posting in any period makes every reconciliation's GL balance out of date. The controller reads every balance again before the close, in one GL read; the unchanged ones keep their certification, so this is one step. Scoping it by period needs journaling runs that record the periods they wrote.
- **The sample checklist doesn't include the reconciliations task**, so the earlier stages' flows close as before; a checklist author adds it.
- **Supporting balances are entered** in 8c-1. 8c-2 computes them for templates 8 and 12 from the lake.
- **Documents are named, not attached:** the supporting balance's note gives its source and the document. Attachments wait for the document store, since the app holds no object-store keys.

## Alternatives considered

- **Refusing a refresh once prepared.** It would leave a certified reconciliation stale until the controller reopened it, whatever moved. A balance that didn't move needs no new sign-off, as in BlackLine.
- **An audit event per reconciliation for a period's refresh.** At 2,000 reconciliations that is 2,000 events for reads that change nothing; the history keeps each read, and the audit log the changes.
- **Generating once, as the checklist is.** A profile added mid-close would then never be reconciled that period.

## Stage 8c-2: supporting balances

**Context.** 8c-1's supporting balances are entered by the preparer. For the accounts whose subledger is in the lake, the balance side of templates 8 and 12, a job can compute them instead.

**Decision.**
- **Three computed sources,** each a balance at a period's end for one entity, in the entity's functional currency and in the GL's sign (a debit positive), so a reconciliation compares it with the GL balance as it is:
  - `stored_value` (template 8): the stored-value ledger rolled forward (opening, issued, redeemed, expired, breakage, escheat, closing), each entry converted at its own day's daily spot rate, half-even, as the GL converts a journal line; the liability's closing balance, negated;
  - `seller_payables` (template 12): the payables recorded by the period's end, less the payout items completed by then (a returned, failed or unclaimed item paid nothing), negated;
  - `psp_balance` (template 12): the payment providers' ending balances, net, their payouts included, each account mapped to its entity as its data source maps it.
- **A stand-in job computes them,** `supporting_ref`, like the journaling stand-in. It reads its inputs into Python (sample volumes only) and runs a pure-Python reference (`close_engine.reference.supporting`), the oracle a Spark job will be held to.
  - **Read-only.** It reads the lake and writes nothing to it, so it needs no writer fence.
  - **Its result line** carries every period's balances and the digest of its inputs.
  - **Refusals.** Inputs it can't compute from exactly (a rate or currency the reference data lacks, an entry of an unknown kind, an amount finer than its currency) end the run `refused`, never with a silent zero.
- **Runs.** The controller starts a run for an entity (`POST /api/v1/supporting/runs`), through the latest period the entity has.
  - **The lease.** A run takes the entity's `supporting:<entity>` lease, so two never overlap, while posting and journaling, which hold the ledger's lease, carry on.
  - **Settling.** A scheduler task settles a finished run. A succeeded run's balances are kept in Postgres (`supporting_balances`, insert-only, migration 0012). A refusal keeps its reason. A result that doesn't hold what a run reports (its entity, its digest, well-formed and unique balances) fails the run, with nothing kept.
- **Reconciliations read them.**
  - **The source.** A profile's `supporting` names `entered` or a computed source; the sample profiles compute PSP clearing, stored value and seller payables.
  - **On refresh**, a computed reconciliation records the latest succeeded run's balance for its entity, period and source, and that run. A computed balance that moved sends a signed-off reconciliation back to open, as a moved GL balance does.
  - **Nothing typed.** A computed balance can't be typed in.
  - **No run yet.** Preparing one that no run has computed says to start a run.
- **Who.** Starting a run needs `period.manage`; reading runs and their balances, `journal.read`.

**Consequences.**
- **Postgres keeps the balances, not the lake.** They are small (entities × periods × three), they belong to the run that computed them, and a reconciliation reads them in its own transaction. The Spark job that replaces the stand-in can write them to a Delta table as well, for analysis, without changing how reconciliations read them.
- **The stand-in reads everything into Python.** Like the journaling stand-in, it is for sample volumes; the Spark job is Stage 12's production-volume work.
