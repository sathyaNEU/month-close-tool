# Stage 17d-2 summary: the reconciliation profiles builder

## What this part delivers

The second of Stage 17's fourth part ([stage-17-plan.md](stage-17-plan.md), "17d-2" as detailed on 2026-12-10). [ADR-0047](../adr/0047-reconciliation-groups-daily-quantities-builder.md) records it.

- **Profiles built on screen.** Administration's page for reconciliation profiles now has a builder, as journal templates, the approval matrix and the journaling definitions do. The JSON is still beside it, and can be edited and read back.
- **The set:** its id, name and start date, and the statements each sign-off affirms.
- **The profiles** in a table, each with its accounts, risk, frequency and template, its people, and how many problems it has. Profiles can be added, edited and removed.
- **Every field a profile has** is in its form. The account and group come from the chart, and the match set from those saved. The tolerance can be an amount per currency and a percentage, and the checklist's questions are edited in place.
  - The form keeps fields consistent. Choosing a prepaid or accrual template sets the supporting source to the schedule, and choosing high risk clears the automatic rule a high-risk profile can't have.
- **Problems are shown as they are made,** by the same rules the server applies (people, risk, approver, supporting source, template, rules, group, checklist; ids and accounts across the set). The server still checks the chart, entities, match sets and people's roles when the set is saved and activated.
- **A smaller shell.** The builder's own words load with it, not with every page, which keeps the app's first load within its size budget.
- Gate 17d2.

## How it was checked

- **The UI** (6 new Vitest tests, 181 in all):
  - the sample set read and written back unchanged;
  - a new profile's defaults;
  - each problem the contract would refuse, in a profile and in the set;
  - the builder laying out the sample's profiles, one edited (its problem shown) and one added.
- **The browser** (with axe): a profile set built on screen and saved as a draft. It has a statement, and a profile with its account, people and a checklist question, with a problem shown while the reviewer is the preparer.
- **Everything else:** the full app suite, unchanged by this part.

## Needs your decision

Nothing new. Still open: an email service, the AI assistance provider, close-dev's sample, and personal data in uploaded files and registered tables.
