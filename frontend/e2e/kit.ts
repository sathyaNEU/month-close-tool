// What the browser tests share: signing in as a dev user, the API for setting things up, axe, and the content
// security policy's violations.
import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type APIRequestContext, type Locator, type Page } from "@playwright/test";

// erp: the ERP's integration client; frank: the leaver the Stage 13c tests mark gone and restore
export type DevUser = "alice" | "bob" | "carol" | "dave" | "erin" | "erp" | "frank";

/** Sign the page in as a dev user (devproxy's stand-in for the Apps proxy). */
export async function signIn(page: Page, user: DevUser): Promise<void> {
  await page.goto(`/__dev/login/${user}`);
}

/** Sign in as a dev user and wait for Home to greet them, so the people directory has their name: the greeting
 * needs the app's answer to who they are, which is what records them. A test that only loaded the page could sign
 * someone else in before that request went out. */
export async function introduce(page: Page, user: DevUser): Promise<void> {
  await signIn(page, user);
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: new RegExp(`^Welcome, ${user}$`) })).toBeVisible();
}

/** Choose an option in one of the UI's dropdowns (Stage 14: Mantine's Select, a combobox whose list of options opens
 * in a layer of its own, not a native select). An option is named by its label, or by its value with `{ value }`. */
export async function choose(field: Locator, option: string | RegExp | { value: string }): Promise<void> {
  await field.click();
  const list = field.page().getByRole("listbox");
  const wanted =
    typeof option === "object" && "value" in option
      ? list.locator(`[role="option"][value="${option.value}"]`)
      : list.getByRole("option", { name: option, exact: typeof option === "string" });
  await wanted.click();
  await expect(list).toBeHidden();
}

/** The values one of the UI's dropdowns offers: read from the list it opens (Mantine renders none until then), which
 * is closed again. */
export async function offered(field: Locator): Promise<string[]> {
  await field.click();
  const list = field.page().getByRole("listbox");
  await expect(list).toBeVisible();
  const values = await list
    .locator('[role="option"]')
    .evaluateAll((options) => options.map((option) => option.getAttribute("value") ?? ""));
  await field.page().keyboard.press("Escape");
  await expect(list).toBeHidden();
  return values;
}

/** Work in an entity and, if given, a period ("2026-12"): the context the top bar keeps for every page. */
export async function workIn(page: Page, entity: string, period?: string): Promise<void> {
  await choose(page.getByRole("combobox", { name: "Entity" }).first(), { value: entity });
  if (period !== undefined) await choose(page.getByRole("combobox", { name: "Period" }).first(), { value: period });
}

/** The main navigation, with a module's pages showing: a module of several pages folds away unless it holds the page
 * shown, so this opens it first if it's folded. */
export async function openModule(page: Page, module: string): Promise<Locator> {
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  const group = nav.getByRole("button", { name: module, exact: true });
  if ((await group.getAttribute("aria-expanded")) !== "true") await group.click();
  await expect(group).toHaveAttribute("aria-expanded", "true");
  return nav;
}

/** Go to a page through the main navigation: one of a module's pages. */
export async function navigate(page: Page, module: string, entry: string): Promise<void> {
  const nav = await openModule(page, module);
  await nav.getByRole("link", { name: entry, exact: true }).click();
}

/** The colour the screen shows at a point of the page, as "rgb(r, g, b)": read from a screenshot's pixels, for what
 * no element's styles report (a grid paints a hovered row on a layer of its own). */
export async function paintedColour(page: Page, x: number, y: number): Promise<string> {
  // A PNG's bytes: Playwright answers with Node's Buffer, which the UI's types leave out.
  const png = (await page.screenshot({ clip: { x, y, width: 1, height: 1 } })) as unknown as Uint8Array;
  return page.evaluate(async (bytes) => {
    const bitmap = await createImageBitmap(new Blob([new Uint8Array(bytes)], { type: "image/png" }));
    const canvas = document.createElement("canvas");
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    const context = canvas.getContext("2d");
    context?.drawImage(bitmap, 0, 0);
    const [r = 0, g = 0, b = 0] = context?.getImageData(0, 0, 1, 1).data ?? [];
    return `rgb(${r}, ${g}, ${b})`;
  }, Array.from(png));
}

/** The API as a dev user, for setting up what a test needs. */
export async function apiAs(request: APIRequestContext, user: DevUser): Promise<APIRequestContext> {
  const response = await request.get(`/__dev/login/${user}`);
  expect(response.ok()).toBe(true);
  return request;
}

// Node's Buffer: the tests run in Node, but the UI's types leave Node's out (Playwright's file payloads need one).
declare const Buffer: { from: (text: string, encoding: "utf-8") => Uint8Array };

/** A file to put in an upload control, made from text. */
export function textFile(name: string, text: string, mimeType = "text/csv") {
  return { name, mimeType, buffer: Buffer.from(text, "utf-8") };
}

let counter = 0;
export function unique(text: string): string {
  counter += 1;
  return `${text} ${Date.now().toString(36)}${counter}`;
}

interface Created {
  journal_id: string;
  etag: string;
  number: number;
}

/** A journal made through the API (as alice), returned as the API answers it. */
export async function journal(
  request: APIRequestContext,
  description: string,
  amountMinor: number,
  options: { submit?: boolean; date?: string } = {},
): Promise<Created> {
  await apiAs(request, "alice");
  const created = await request.post("/api/v1/journals", {
    headers: { "Idempotency-Key": crypto.randomUUID() },
    data: {
      entity_id: "US01",
      template_id: "sample_standard_journal",
      accounting_date: options.date ?? "2026-12-15",
      description,
      lines: [
        { account: "6050", side: "DR", amount_minor: amountMinor },
        { account: "2430", side: "CR", amount_minor: amountMinor },
      ],
    },
  });
  expect(created.status(), await created.text()).toBe(201);
  let body = (await created.json()) as Created;
  if (options.submit === true) {
    const submitted = await request.post(`/api/v1/journals/${body.journal_id}:submit`, {
      headers: { "Idempotency-Key": crypto.randomUUID(), "If-Match": body.etag },
    });
    expect(submitted.status(), await submitted.text()).toBe(200);
    body = (await submitted.json()) as Created;
  }
  return body;
}

/** No serious or critical WCAG 2.2 AA finding on the page as it is now (in an open dialog, if there is one). axe runs in Chromium, on every page a test
 * visits there: Firefox's content process (Playwright 1.65.2's build, in Docker) segfaults under axe now and then,
 * and axe's rules read the page's structure, so Firefox and WebKit run the same flows without it. */
export async function expectAccessible(page: Page): Promise<void> {
  if (page.context().browser()?.browserType().name() !== "chromium") return;
  await page.mouse.move(0, 0); // the same state every time: a hover depends on where the last click left the mouse
  // A transition in flight (a button turning enabled, a dialog fading in) has colours halfway between its two states,
  // and axe would judge those: every finite animation finishes first. Gate 9c's first run caught a dialog's button
  // halfway from disabled to enabled.
  await page.evaluate(async () => {
    const finite = document.getAnimations().filter((a) => a.effect?.getComputedTiming().endTime !== Infinity);
    await Promise.all(finite.map((a) => a.finished.catch(() => undefined)));
  });
  const builder = new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]);
  // With a dialog open, the page behind it is dimmed and out of reach: only the dialog is checked (Mantine's, and
  // Carbon's on the pages not yet moved).
  if ((await page.locator(".mantine-Modal-content").count()) > 0) builder.include(".mantine-Modal-content");
  else if ((await page.locator(".cds--modal.is-visible").count()) > 0) builder.include(".cds--modal.is-visible");
  const results = await builder.analyze();
  const blocking = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(
    blocking.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join("; ")})`),
  ).toEqual([]);
}

/** Every page records what the content security policy refused, from the browsers' own console messages; a test
 * fails on any. (Not through an init script: WebKit reports Playwright's own init-script injection as a violation.) */
const REFUSED = /Content[- ]Security[- ]Policy|Refused to (apply|load|execute|connect|frame|create)/i;

export const test = base.extend<{ cspViolations: string[] }>({
  cspViolations: [
    async ({ page }, use) => {
      const refused: string[] = [];
      page.on("console", (message) => {
        if (REFUSED.test(message.text())) refused.push(message.text());
      });
      await use(refused);
      expect(refused).toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
