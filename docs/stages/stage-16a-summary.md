# Stage 16a summary: journal builders and configuration bundles

## What this part delivers

The journal workflow's configuration is built on screen, and configuration moves between installs ([stage-16-plan.md](stage-16-plan.md), 16a; [ADR-0040](../adr/0040-journal-builders-and-configuration-bundles.md)). This is the first part of Stage 16, Journal Entry.

- **A template builder.** On Administration's configuration pages, a journal template's version is built in forms, beside its JSON:
  - general: its id, name, effective date and description;
  - header columns and line columns, each with its id, label, type, required, read-only, not negative, default, longest length and allowed values, added, moved and removed;
  - the accounts it allows: types, codes and ranges;
  - its limits.
- **An approval matrix builder.** The matrix's thresholds by currency, its routing rules in order, risk scoring, reminders, and the journals that may skip approval.
  - Each builder reads any version back as it is, amounts exact, and shows the server's issues where they are. Saving makes a draft, which goes through maker-checker as before.
- **Routing rules ask for more.** Besides entities, templates and accounts, a rule may ask for:
  - a total from an amount, in each currency it lists;
  - header values: a header column and the values that make the rule apply.
  - A rule's header column must be one its templates have, and its amounts in currencies with thresholds; a template's next version can't drop a column a rule naming it routes on.
- **Configuration moved between installs.** Administration's Configurations page has Export or import:
  - **Export** downloads the active versions of the kinds chosen, those the person reads, as a file: each with its content's hash, under one hash for the bundle, in the order an import makes them. It is audited.
  - **Import** checks a file at once with a dry run and lists what it would make: a draft of each configuration that differs here, the rest unchanged. Importing makes those drafts, all or nothing, each as its author would make it on screen, and links them. Nothing is activated: the drafts go through maker-checker here.
- **Reconciliation profiles** are on Administration's configuration pages. They had been left off since 8c-1; a test now holds the UI's kinds to the API's.

## How it was checked

- **The contract:** a rule's amount and header conditions, their limits, and how a journal matches them (a currency the rule doesn't list, or a journal without the column, doesn't match).
- **The app:**
  - A rule's header column is one its templates have, and its currency one with thresholds, when the matrix is saved and when it is activated; a template keeps the header columns a rule naming it routes on.
  - An export holds the active versions asked for, with their hashes, in the order an import makes them, and is audited; a person who reads configuration in one entity only doesn't get another's recurring journals.
  - An import of an unchanged bundle makes nothing; a changed item becomes the next draft, dated the day after the version active here; a dry run makes nothing and isn't audited; each import is audited with the drafts it made.
  - A bundle changed on the way is refused, as is an item its kind's rules refuse, naming it, and then nothing is made; an item whose id isn't its specification's is refused; an auditor can't import; more than 500 items, or more than 5 MiB, is refused.
  - Every POST replays (the import included), the authorization matrix covers the two new routes, and every list is paged or bounded.
- **The UI's unit tests:** the builders read a whole template or matrix back as it is, amounts exact, fill in the contract's defaults, and tell a column's, a rule's and a threshold's problem before the server does.
- **In the browser, with axe:**
  - a template built on screen with a header column of allowed values, then the matrix's next version given a rule for that template and one of the values, at three levels, each through maker-checker;
  - the journal templates exported to a file, and that file's import checked against this install (nothing differs); a file that isn't a bundle refused.
- **The threat model** has T69 to T72:
  - a bundle changed on the way, or an import half-made;
  - an import used to make what its sender couldn't make on screen;
  - an export carrying what its caller doesn't read, or a bundle too large;
  - a routing rule that never fires.

## Changes from the plan

ADR-0040 lists them:

- An import is checked first with a dry run, and a draft is dated so it can be activated after the version active here.
- Each item's hash is over its specification as exported, so a newer install's added defaults don't refuse an honest bundle.
- Reconciliation profiles are on Administration, found missing when the export listed the kinds.

## Also in this part

- **Gate step 35's small sample run, again.** The 15e-1 shared run timed it at 186 s against its 3 minutes. Its own timings showed why: about 45 s of migrations on a fresh prefix, 62 s generating while writing each batch in turn, and 62 s reading back and writing the run's records.
  - The generator's batches are now written while it goes on generating, four tables at a time, each table's batches in order. At most 120,000 rows wait for the lake at once, so the medium run's large batches still go one at a time and the jobs container's memory stays within its measured budget. A failed write stops the generator at once.
  - The run's manifest, break log and the answer key's last batches are written side by side, and the run record last, so a run's record means the rest of it is in.

- **Refusals that would have been 500s.** The new bundle-size test found the refusal named with a problem kind the app doesn't register, so it raised a 500 instead of a 413. A scan of the code found two older ones on paths no test had reached: three personal-data refusals (a 422) and the registered tables' "read path isn't configured" (a 503). All three are fixed, and a test now holds every problem kind the code names to the registered ones. An import's refusal of an item also keeps the type of what refused it.

## Needs your decision

Nothing new. Still waiting: AI assistance and its provider; close-dev's sample (gate step 44); personal data in uploaded files and registered tables (T61, T64); an email service for 16d's notifications.

## Packages

None new.
