## What this part delivers

The first part of the enterprise UI ([stage-9-plan.md](stage-9-plan.md)), built and tested on the local stack with no Databricks compute. The decisions are in [ADR-0022](../adr/0022-the-enterprise-ui.md).

- **The frame.** IBM Carbon's UI shell: a dark header and side navigation that shows only what the person may use, a profile panel with the theme (light, dark or the system's), and the entity and period the pages work in.
- **Home.** What waits for your approval, your drafts, your close tasks in the chosen period, where each period stands, and your reminders.
- **Journals.**
  - The list: filtered by status, entity, period and "only mine", 50 at a time by cursor.
  - A journal: its lines with account names, the summary, approvals, history and documents.
  - Its buttons are exactly the actions the server says you may take: edit, submit, recall, approve, reject (with a reason), cancel (after confirming), reverse, and add or remove documents.
- **The editor.**
  - The journal's template decides its header fields, the accounts it allows and the columns of its lines.
  - Accounts are searched as you type, and an account's required dimensions are asked for on its line.
  - Debits and credits have their own columns, and the totals say whether the journal balances.
  - The server's refusals land on the fields they are about, and leaving with unsaved changes asks first.
- **Approvals.** The journals waiting at a level you may approve, oldest wait first, by the same rules as approving: delegations count, you never see your own journal, and you approve at most one level of each.
- **Money is exact everywhere.**
  - Amounts travel as integers of minor units and are read into `BigInt` from the JSON's text, so nothing is rounded however large: a unit test sends 2**60 and gets every digit back.
  - They are shown in the reader's locale.
- **For people, and for procurement.**
  - Accessibility: WCAG 2.2 AA, checked with axe on every page the browser suite visits.
  - The UI keeps nothing in the browser but preferences, loads nothing from another host, and runs under a content security policy that allows only its own origin.
  - Supported browsers: the current and previous Chrome, Edge, Firefox and Safari, and the current Firefox ESR. Others get a page asking for an update.
- **What the API adds for it** (each with tests, and described in the OpenAPI document the UI's types come from):
  - `whoami` lists the actions held in each scope;
  - journal lists page by cursor, with "mine" and "awaiting my approval";
  - one call gives the editor the active configuration;
  - a people directory gives names for user ids (migration 0009);
  - each journal says what the caller may do to it now.

## Results

| Check | Result |
|---|---|
| UI unit tests | 25 Vitest tests: exact money in and out, formatting in en-US and de-DE, the API client's ETags, idempotency keys, retries and problems, the editor's rules, the support check |
| Browser suite | 22 Playwright tests: 12 in Chromium with axe on every page, and the 5 smoke flows in each of Firefox and WebKit, against the local stack |
| App tests | 15 new: whoami, cursor paging and its binding, mine, awaiting=me with delegations, the editor's setup, the people directory, allowed actions, the described responses, and serving the UI |
| Size | The shell's JavaScript is 149 KiB gzipped (budget 250); the largest page, the editor, is 24 KiB |
| Security | npm audit: no advisories in 434 packages; install scripts off; no CDN; CSP `default-src 'none'` with only `'self'` allowed |

## The gate's result

Gate 9a ran every step on 56804bc ([stage-9a-report.md](stage-9a-report.md)) and failed two regression criteria, both fixed for gate 9b, which runs every 9a step again:

1. **Security: gitleaks reported four "leaks".** They are lines of the generated OpenAPI document, `"x-close-access": "journal.approve.l1"` and the like: gitleaks's generic-api-key rule reads the key's "access" and the dotted value as a credential. CI's security job failed on them too. `.gitleaks.toml` now keeps gitleaks's default rules and allows only such lines; a planted token is still reported, under that key or any other.
2. **Spark Connect's memory headroom: 1,744 of 2,048 MiB (85.2%), against at most 85%.** The peak has drifted between 1,644 and 1,744 MiB across gates, so this run crossed the line by a few MiB. Its JVM's own caps (1 GiB heap, 256 MiB direct memory, 256 MiB metaspace, 128 MiB code cache) and native overhead allow about 1.9 GiB, which a 2 GiB container can't hold with 15% to spare. The container now has 2,304 MiB, sized from those caps; the stack's sum of peaks (7.80 GiB in this run) stays inside its 8.5 GiB budget.

## Found and fixed while building

1. **Idempotency keys needed a secure origin.**
   - The browser suite reaches the app over plain HTTP inside Docker. There `crypto.randomUUID` doesn't exist, and every browser got the update page.
   - Keys now come from `crypto.getRandomValues`, which exists everywhere, so the UI also works behind any proxy that serves it over HTTP.
2. **The unsaved-changes guard blocked a saved journal.** It read the form's "changed" flag from the previous render, so saving and moving to the new journal asked whether to discard the changes. The guard now reads the flag as it is.
3. **axe found four problems**, all fixed:
   - an `aria-label` on Carbon's header panel, which is a plain `div`;
   - a definition list holding a tag that was neither a term nor a definition;
   - a lines table that scrolled sideways but couldn't be reached by keyboard, now a labelled, focusable region;
   - contrast measured during a dialog's fade-in. The suite now asks for reduced motion, which Carbon honours.
4. **A refreshing list didn't say so.** The previous page stays on screen while the next one loads, and the list now marks itself busy, so assistive technology and the tests both know.
5. **The server's words weren't always people's.** An unbalanced journal was refused as "debits 1000 don't equal credits 500", in minor units. Known refusals now have their own wording, and the rest show the server's message.
6. **Currency settings were read for an unreadable entity.** On a page with no entity chosen, the UI asked for the first entity's settings, which for someone with no journal rights there was a 403. It now picks an entity where they may read journals.
7. **The UI's route could shadow the API's.** A catch-all route for the UI's addresses also caught routes added after it. The UI is now the app's 404 handler, so it answers only what nothing else does.
8. **Two Playwright artifacts, kept out of the results.** WebKit reports Playwright's own injected scripts as policy violations, so the suite reads violations from the browsers' own console messages. Firefox's content process segfaulted under axe now and then, so axe runs in Chromium (see below).

## Where the build differs from the plan

1. **TypeScript 5.9, not 7.0.** typescript-eslint and openapi-typescript don't support the native compiler yet. Types are erased at build, so nothing shipped changes; 7.0 can follow when they do.
2. **ESLint 10, with an npm override** that lets eslint-plugin-jsx-a11y use it. Its peer range stops at ESLint 9, but its rules work with 10, as a trial showed.
3. **TanStack Table and Virtual aren't used yet.** 9a's lists are paged and filtered on the server, and Carbon's accessible table covers them. They stay approved for 9b's grids.
4. **axe runs in Chromium only.** Firefox and WebKit run the smoke flows without it, because Firefox's content process segfaulted under axe in Playwright's Firefox build. axe's rules read the page's structure, so one engine checks every page.
5. **The browser suite runs in the official Playwright image** (3.6 GB, pinned by digest), so nothing is installed on the host, and the three browsers match `@playwright/test` everywhere.
6. **Node in CI comes from nodejs.org,** checked against a pinned SHA-256 (`tools/install_node.sh`), not from `actions/setup-node`. That adds no third-party action.
7. **The API grew for the UI:** the described responses, `allowed_actions`, the people directory and the editor's setup call. The plan didn't list these; ADR-0022 records them.

## Needs your decision

1. **Nothing blocks 9b.** The plan's packages cover the close's screens.
2. **Still open from 10a:** what `X-Forwarded-User` looks like on the dev workspace (`/api/v1/whoami` in your browser), whenever convenient.
