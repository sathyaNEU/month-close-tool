# Stage 8c-1 summary: account reconciliations

## What this part delivers

The first part of Stage 8c ([stage-8-plan.md](stage-8-plan.md), "8c decisions" and "Gate 8c-1"), on sample inputs, built and tested on the local stack with no Databricks compute. The decisions are in [ADR-0023](../adr/0023-account-reconciliations.md).

- **Reconciliation profiles** as configuration (`reconciliation_profiles`), through maker-checker: each account's risk, frequency, people, tolerance and auto-certification rule, checked when saved and when activated. Sample profiles for US01 are published with the other samples (`docs/samples/journaling/48-*`).
- **Generating a period's reconciliations** from the active profiles: one per profile due (monthly, or in a quarter's last month), frozen against later versions, carrying the last certified reconciliation's items with the days they arose.
- **Balances:** the GL balance read through the read path with the time of the read, the supporting balance entered with its source, and the unexplained difference in exact minor units. A balance read again that hasn't moved keeps its sign-offs; one that moved goes back to open.
- **Reconciling items:** timing items, adjustments and list components, aged at the period's end, linked to journals, removed with their rows kept.
- **Certification:** preparer, reviewer and, for high risk, approver, with separation of duties enforced by the server and the table; send-back, reopen and reassignment, each kept in the history and audited.
- **Auto-certification** for low and medium risk: at a zero balance, without activity at the last certified balance, or within the tolerance of it, with its evidence; never for high risk.
- **The close waits for them:** a period with reconciliations closes only when every one is certified on a current GL balance, and the new `reconciliations_certified` check lets a checklist task ask the same.
- **Screens:** a period's reconciliations by account, counted by status and risk, filtered to what waits on you; and one reconciliation's balances, items and their ages, sign-offs, moves and history.
- **What the API adds** (each operation in the authorization matrix, the route inventory and the idempotency suite, and described in the OpenAPI document): the list, the summary, one reconciliation, generating, refreshing a period's or one, the supporting balance, items, and the moves.
- **Gate 8c-1** (`make gate-8c1`) reruns every 9c step and criterion and adds 8c-1's.

## Results

The gate's report, [stage-8c1-report.md](stage-8c1-report.md), is the record once it has run. Built beside gate 9b, the reconciliation tests (10), the authorization matrix, idempotency, route inventory, migration and close suites (32), the contracts' tests (513) and the UI's unit tests (39) pass, and the type checks and lint are clean.

## Found and fixed while building

1. **The no-activity rule needs the line count.** A net movement of zero can hide offsetting entries, so a reconciliation now records its GL lines in the period, and the rule needs none.
2. **Refreshing a whole period wrote an audit event per reconciliation.** It now writes one for the period, plus one for each reconciliation it sent back to open or certified; the history keeps every read.
3. **A close waited only for a checklist.** A period with reconciliations but no checklist would have closed past them; the close now waits for them either way.

## Where the build differs from the plan

1. **Supporting documents are named, not attached.** The supporting balance's note gives its source and document; attachments wait for the document store.
2. **The sample close checklist has no reconciliations task yet,** so the flows of earlier stages close as before.

## Needs your decision

1. **Nothing blocks the next part,** 8c-2: the job that computes supporting balances for templates 8 and 12 from the lake.
2. **Still open from 10a:** what `X-Forwarded-User` looks like on the dev workspace (`/api/v1/whoami` in your browser), whenever convenient.
