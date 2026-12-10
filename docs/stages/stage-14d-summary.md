# Stage 14d summary: the Inter typeface and Tabler's icons

## What this part delivers

A small part added to Stage 14 after you approved the two packages on 2026-12-10 ([ADR-0030](../adr/0030-closewise-design-system.md), "Extended with Stage 14d").

- **Inter**, self-hosted, is the product's typeface in every screen, with the system's fonts while it loads. Its files are the app's own, so the content security policy needs no change.
- **Tabler's icons replace Carbon's,** through one module, and the last Carbon package is removed. The icons stay decorative, as before.
- **Gate 14d** (`make gate-14d`) holds it: no Carbon left, the icons through one module, Inter named first and built, the shell within its budget and every UI unit test passing, with every 14c step as regression.

## Results

- The UI's type check and ESLint are clean, and its 56 unit tests pass.
- The build is within budget: the shell's JavaScript is 218.5 KiB gzipped, about 3 KB less than with Carbon's icons. The CSS is unchanged, at 40 KB.
- The 13 design checks on the design server pass with the new typeface and icons: axe on every page of the product in light and dark, the editor flows, the dialogs, and the production build served with the content security policy.

The browser suite on the stack runs with gates 14a to 14d.
