// What the browser tests share: signing in as a dev user, the API for setting things up, axe, and the content
// security policy's violations.
import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type APIRequestContext, type Page } from "@playwright/test";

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
  // With a dialog open, the page behind it is dimmed and out of reach: only the dialog is checked.
  if ((await page.locator(".cds--modal.is-visible").count()) > 0) builder.include(".cds--modal.is-visible");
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
