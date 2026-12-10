// Closewise's brand (Stage 14): one deep brand colour, a support colour and an accent, and the status colours,
// defined once. The theme (theme.tsx) and every component read them from here.

import {
  createTheme,
  darken,
  getPrimaryShade,
  lighten,
  luminance,
  type CSSVariablesResolver,
  type MantineColorsTuple,
} from "@mantine/core";

export const PRODUCT = "Closewise";

// Deep teal: the brand. Ten shades, light to dark, as Mantine expects; shade 7 is the brand colour itself.
const closewise: MantineColorsTuple = [
  "#e6f6f4",
  "#cdece8",
  "#9dd8d0",
  "#69c3b7",
  "#40b1a2",
  "#26a596",
  "#159d8e",
  "#0b6e66",
  "#075e57",
  "#004c46",
];

// Slate: the support colour, for the frame and secondary text.
const slate: MantineColorsTuple = [
  "#f4f6f8",
  "#e7eaee",
  "#ccd2da",
  "#aeb8c5",
  "#94a2b3",
  "#8394a8",
  "#7a8ca3",
  "#67798f",
  "#5a6b80",
  "#1f2a37",
];

// What each status means is fixed across the product, so a matched item, an approved journal and a certified
// reconciliation read alike.
export const STATUS_COLOURS: Readonly<Record<string, string>> = {
  // done
  approved: "teal",
  posted: "teal",
  erp_confirmed: "teal",
  matched: "teal",
  certified: "teal",
  reconciled: "teal",
  completed: "teal",
  closed: "teal",
  // waiting on someone
  pending_approval: "blue",
  submitted: "blue",
  prepared: "blue",
  in_review: "blue",
  suggested: "blue",
  // being worked
  draft: "gray",
  open: "gray",
  not_started: "gray",
  in_progress: "cyan",
  posting: "cyan",
  soft_closed: "cyan",
  // needs attention
  rejected: "red",
  erp_rejected: "red", // Stage 16c: the GL took it, the ERP didn't; a reversal and a new journal correct it
  failed: "red",
  late: "red",
  exception: "orange",
  refused: "orange",
  // finished without effect
  cancelled: "dark",
  recalled: "dark",
  locked: "violet",
};

export function statusColour(status: string): string {
  return STATUS_COLOURS[status] ?? "gray";
}

const SYSTEM_FONTS =
  '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, "Noto Sans", sans-serif';
/** Stage 14d: Inter, self-hosted (`@fontsource-variable/inter`), with the system's fonts while it loads. */
export const FONTS = `"Inter Variable", ${SYSTEM_FONTS}`;

export const theme = createTheme({
  primaryColor: "closewise",
  primaryShade: { light: 7, dark: 5 },
  colors: { closewise, slate },
  fontFamily: FONTS,
  fontFamilyMonospace: 'ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace',
  headings: { fontFamily: FONTS, fontWeight: "650" },
  defaultRadius: "md",
  cursorType: "pointer",
  focusRing: "auto",
  components: {
    Button: { defaultProps: { radius: "md" } },
    Badge: { defaultProps: { radius: "sm", variant: "light" } },
    Paper: { defaultProps: { radius: "md" } },
  },
});

/** WCAG's contrast ratio between two colours: 1 to 21. */
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

/** Text colour that reads on a background at WCAG AA (4.5:1, with a margin): the colour itself, or the colour moved
 * in small steps until it does: darker on a light background, lighter on a dark one. */
export function readableOn(colour: string, background: string): string {
  const onDark = luminance(background) < 0.179; // below it, light text contrasts more than dark
  let ink = colour;
  for (let step = 1; contrast(ink, background) < 4.6 && step <= 14; step += 1) {
    ink = onDark ? lighten(colour, step * 0.06) : darken(colour, step * 0.05);
  }
  return ink;
}

const WHITE = "#ffffff";
export const CANVAS = { light: "#f5f7f9", dark: "#0f1418" }; // closewise.css's --cw-canvas

/** The colour variables Closewise sets over Mantine's, so text meets WCAG AA wherever the theme puts it:
 * - text on a light tint (badges, alerts): shade 9 on shade 1, which falls short for some colours (Mantine's teal is
 *   4.3:1, its orange 3.6:1), is darkened until it reads;
 * - white text on a filled colour (buttons, filled badges), and an outline button's text on the page, darken their
 *   colour until they read (Mantine's red is 3.9:1; the brand's dark-scheme teal 3.0:1);
 * - error text is red 6 on light pages, 3.3:1 on white, and red 8 on dark ones: each moves until it reads, on the
 *   page and on an input (an invalid input shows its text in it);
 * - dimmed text (subtitles, breadcrumbs, hints) is gray 6 on light pages, 3.3:1 on white, and dark 2 on dark ones,
 *   4.0:1: slate 8 (5.5:1) and dark 1 (7.7:1) instead. */
export const cssVariables: CSSVariablesResolver = (current) => {
  const light: Record<string, string> = { "--mantine-color-dimmed": "var(--mantine-color-slate-8)" };
  const dark: Record<string, string> = { "--mantine-color-dimmed": "var(--mantine-color-dark-1)" };
  const shade = { light: getPrimaryShade(current, "light"), dark: getPrimaryShade(current, "dark") };
  for (const [name, shades] of Object.entries(current.colors)) {
    const tintInk = readableOn(shades[9], shades[1]);
    if (tintInk !== shades[9]) light[`--mantine-color-${name}-light-color`] = tintInk;
    for (const scheme of ["light", "dark"] as const) {
      const target = scheme === "light" ? light : dark;
      const base = shades[shade[scheme]];
      const filled = readableOn(base, WHITE); // white text on it
      if (filled !== base) {
        target[`--mantine-color-${name}-filled`] = filled;
        target[`--mantine-color-${name}-filled-hover`] = darken(filled, 0.1);
      }
    }
    const outline = readableOn(shades[shade.light], CANVAS.light);
    if (outline !== shades[shade.light]) light[`--mantine-color-${name}-outline`] = outline;
  }
  light["--mantine-color-error"] = readableOn(current.colors.red[6], WHITE);
  // on an input's background (dark 6): the lightest an error's text stands on in the dark scheme
  dark["--mantine-color-error"] = readableOn(current.colors.red[8], current.colors.dark[6]);
  return { variables: {}, light, dark };
};
