# Stage 8c-2 summary: supporting balances

## What this part delivers

The second part of Stage 8c ([stage-8-plan.md](stage-8-plan.md), "8c-2 decisions" and "Gate 8c-2"), on sample inputs, built and tested locally with no Databricks compute. The decisions are in [ADR-0023](../adr/0023-account-reconciliations.md)'s "Stage 8c-2" section.

- **The subledger side of templates 8 and 12, computed:** the stored-value roll-forward, the open seller payables and the payment providers' balances, for each period's end, in the entity's functional currency and the GL's sign.
- **A stand-in job, `supporting_ref`,** that computes them from the lake with a pure-Python reference. It reports them with the digest of its inputs, and refuses what it can't compute exactly. It is defined in the engine's bundle and the local jobs service runs it.
- **Runs in the control plane:** the controller starts one for an entity; a scheduler task settles it and keeps its balances (migration 0012); one entity's runs never overlap.
- **Reconciliations that read them:** a profile's supporting balance can be computed. A refresh records the latest run's balance and the run, and a moved balance sends a signed-off reconciliation back to open. The sample profiles compute PSP clearing, stored value and seller payables.
- **Screens:** the latest run on the reconciliations page, with a button to compute the balances for the controller; a reconciliation's source, and its computed balance with the run it came from.
- **What the API adds** (in the authorization matrix, the route inventory and the idempotency suite, and described): starting a run, an entity's runs, and one run with its balances.
- **Gate 8c-2** (`make gate-8c2`) reruns every 8c-1 step and criterion and adds 8c-2's.

## Results

The gate's report, [stage-8c2-report.md](stage-8c2-report.md), is the record once it has run.

## Found and fixed while building

1. **Two request bodies shared a name.** The close tasks' and the reconciliations' reassign bodies were both `ReassignBody`. The OpenAPI document then named both by their module paths, and the UI's types changed for the close tasks. The reconciliations' is now `ReconReassignBody`.

## Where the build differs from the plan

Nothing yet.

## Needs your decision

1. **Nothing blocks the next part.** The roadmap's next items are 10b to 10d (the engine, the read path and installing, on Databricks), then Stages 11 and 12.
2. **Still open from 10a:** what `X-Forwarded-User` looks like on the dev workspace (`/api/v1/whoami` in your browser), whenever convenient.
