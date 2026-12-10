# Stage 14c summary: administration in the new design, and Carbon removed

## What this part delivers

The third part of Stage 14 ([stage-14-plan.md](stage-14-plan.md)). With it, every screen of the product is on Closewise's design system ([ADR-0030](../adr/0030-closewise-design-system.md), "Extended with Stage 14c"), and IBM's Carbon is gone.

- **Administration on Mantine:**
  - roles and access, with a search, the leaver marks, grants to people and to groups, and revoking after a confirmation;
  - access reviews: the list, opening a review with its scopes and due date, and a review's items kept or revoked (a revoke asks for its reason);
  - delegations given and received;
  - the audit log with its filters, and the chain's verification with its progress;
  - personal data: revealing tokens, finding them by value, and erasing people;
  - configurations: the list by kind, a configuration's versions, a version's changes and specification, the maker-checker moves, and the JSON editor.
- **The pages outside the frame** (signed out, an unsupported browser, a failure to load) carry the brand.
- **Shared pieces added:** a confirmation dialog (named by its act), and the role and scope fields that granting a role uses.
- **Carbon removed:**
  - its components, its stylesheet, IBM Plex and Sass are gone, and the UI's few classes of its own are a plain stylesheet;
  - Carbon's icons stay (approved) until an icon set is chosen;
  - the CSS the UI loads fell from 149 to 40 KB gzipped, and the shell's JavaScript from 229.6 to 221.4 KiB.
- **The content security policy keeps refusing inline styles, except the theme's.**
  - Mantine and AG Grid write their theme into `<style>` elements as a page runs, which the policy (`style-src 'self'`) refuses. On the stack, every page would have lost its layout, and the browser suite fails any test on a refusal.
  - The app now gives each page a nonce of its own, in the page and in its policy. Only the theme's `<style>` elements carry it. Every other inline style and every inline script is still refused, and the page is never stored.
  - The threat model's T05 names it.
- **Contrast in the dark scheme:** an invalid field shows its text in the error colour on the field's background. That background is lighter than the page, so the error colour now reads against it too, and a unit test holds it.
- **The browser tests follow:** roles and scopes are chosen from the new dropdowns, and the theme test reads Mantine's colour-scheme attribute.

## Results

Run on the design server against a mock of the API, while the shared gate run (9c to 13c) held the stack:

- Static checks clean: typecheck, ESLint, and ruff and mypy on the app and the gate runner. The UI's 56 unit tests pass, and the app's UI-serving tests pass, among them the new nonce test.
- Axe passes on every administration page in light and dark, with the grant dialog open and the JSON editor refusing unreadable JSON. The 14a and 14b checks pass again on the final code: 13 checks across every page of the product.
- **The policy on the build:** the production build was served as the app serves it (a nonce per page, the same policy header) and opened in a browser across Home, the journals list and a journal, the reconciliations list and one reconciliation, the checklist and the ledger. Not one refusal: every `<style>` element carried the page's nonce, and the theme's colours and the grid's styles applied.

Gate 14c (`make gate-14c`) is defined: every 14b step as regression, and 14c's criteria. Gates 14a, 14b and 14c run on a fresh stack once the shared run frees it. Their browser suite is the first on the stack with the redesign.
