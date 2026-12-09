# ADR-0025: a threat model the gate holds to the code

Status: proposed with Stage 11b. Date: 2026-12-09. Implements the roadmap's Stage 11 item on a threat model and its fixes ([stage-11-plan.md](../stages/stage-11-plan.md), "11b decisions").

## Context

The platform's security controls were built stage by stage, each with its tests:
- the identity the proxy asserts, and the authorization matrix and separation of duties (ADR-0014);
- the hash-chained audit log (ADR-0014);
- the fencing of the engine's writers (ADR-0007);
- the read path's bound parameters and the Spark API bans (ADR-0002, ADR-0009);
- the content security policy (ADR-0022);
- least-privilege credentials and grants (ADR-0021).

Nothing yet set them side by side against the threats a month-end close faces. Nor did anything show which threat each control answers, or which threats nothing answers.

A threat model that lives only in a document drifts from the code. A test renamed, deleted or never written leaves the document claiming a control nobody checks.

## Decision

- **One document,** [docs/security/threat-model.md](../security/threat-model.md), of the system as built:
  - its components and the trust boundaries between them;
  - the assets worth protecting;
  - a table of threats by STRIDE (spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege).
- **Every threat says how it is answered:**
  - the controls that answer it, and the tests that hold them, by name;
  - or that its risk is accepted, why, and which stage would close it.
- **The gate holds the table to the code.**
  - `tools/threat_model.py` reads it, and a tools test checks every test it names exists in the repository.
  - Gate 11b requires each named test to have passed in its own run.
  - A threat whose test is renamed or deleted fails the gate.
- **What the model finds is fixed** in the part of the app it touches, with a test, and the threat's row says `fixed`.
- **Out of scope, and the model says so:**
  - a third party's penetration test, which needs the owner;
  - the Databricks platform's own controls (single sign-on, SCIM, network policies, the Apps proxy), which the model relies on and names but does not test.

## Consequences

- **The model changes with the code.** A new route, table or credential needs its row, or the next review of the model finds the gap. The gate checks only that the rows it has are held.
- **Accepted risks are visible in one place,** with the stage that would close each.
- **Tests:** the table's shape and every named test's existence (tools tests), and each named test's result in the gate's run.
