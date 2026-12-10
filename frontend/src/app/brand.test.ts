// Closewise's colours meet WCAG AA wherever the theme puts text: on every light tint (badges, alerts) and, for dimmed
// text, on the pages' backgrounds in both schemes.
import { DEFAULT_THEME, mergeMantineTheme } from "@mantine/core";
import { describe, expect, it } from "vitest";

import { contrast, cssVariables, readableOn, statusColour, STATUS_COLOURS, theme } from "./brand";

const full = mergeMantineTheme(DEFAULT_THEME, theme);
const variables = cssVariables(full);
const CANVAS = { light: "#f5f7f9", dark: "#0f1418" }; // closewise.css's --cw-canvas

describe("the theme's contrast", () => {
  it("reads at AA on every light tint", () => {
    for (const [name, shades] of Object.entries(full.colors)) {
      const ink = variables.light[`--mantine-color-${name}-light-color`] ?? shades[9];
      expect(contrast(ink, shades[1]), name).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("darkens only the tints that need it", () => {
    expect(variables.light["--mantine-color-teal-light-color"]).toBeDefined(); // Mantine's teal: 4.3:1
    expect(variables.light["--mantine-color-orange-light-color"]).toBeDefined(); // 3.6:1
    expect(variables.light["--mantine-color-closewise-light-color"]).toBeUndefined(); // the brand reads as it is
  });

  it("reads dimmed text at AA on white, the canvas and the dark body", () => {
    expect(variables.light["--mantine-color-dimmed"]).toBe("var(--mantine-color-slate-8)");
    const slate = full.colors.slate?.[8] ?? "";
    expect(contrast(slate, full.white)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(slate, CANVAS.light)).toBeGreaterThanOrEqual(4.5);
    expect(variables.dark["--mantine-color-dimmed"]).toBe("var(--mantine-color-dark-1)");
    const dimmed = full.colors.dark[1];
    expect(contrast(dimmed, full.colors.dark[7])).toBeGreaterThanOrEqual(4.5);
    expect(contrast(dimmed, CANVAS.dark)).toBeGreaterThanOrEqual(4.5);
  });

  it("leaves a readable colour as it is", () => {
    expect(readableOn("#000000", "#ffffff")).toBe("#000000");
    expect(contrast(readableOn("#ffd43b", "#ffffff"), "#ffffff")).toBeGreaterThanOrEqual(4.5);
  });
});

describe("status colours", () => {
  it("are colours of the theme, and an unknown status is gray", () => {
    for (const colour of Object.values(STATUS_COLOURS)) expect(full.colors[colour], colour).toBeDefined();
    expect(statusColour("no-such-status")).toBe("gray");
  });
});
