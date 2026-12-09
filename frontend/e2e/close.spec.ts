// The close in the browser (Stage 9b): periods, the checklist board and a task's preparation, the flux review, and
// the ledger with its drill-down. On the same stack, the end-to-end suite journals and closes July 2026 and posts
// journals in September; a stack without them skips what needs them.
import type { Page } from "@playwright/test";

import { apiAs, expect, expectAccessible, signIn, test } from "./kit";

const SEPTEMBER = "2026-09"; // the latest period the stack's calendar can date a checklist for
const JULY = "2026-07";

async function workIn(page: Page, entity: string, period?: string): Promise<void> {
  await page.getByRole("combobox", { name: "Entity" }).first().selectOption(entity);
  if (period !== undefined) await page.getByRole("combobox", { name: "Period" }).first().selectOption(period);
}

async function hasPeriod(page: Page, period: string): Promise<boolean> {
  const options = await page.getByRole("combobox", { name: "Period" }).first().locator("option").evaluateAll((els) =>
    els.map((el) => (el as HTMLOptionElement).value),
  );
  return options.includes(period);
}

test("@smoke the controller sees an entity's periods and the moves each allows", async ({ page }) => {
  await signIn(page, "dave");
  await page.goto("/periods");
  await expect(page.getByRole("heading", { level: 1, name: "Periods" })).toBeVisible();
  await workIn(page, "US01");
  const december = page.getByRole("row", { name: /December 2026/ });
  await expect(december).toBeVisible();
  await expectAccessible(page);
  const reopen = page.getByRole("row", { name: /July 2026/ }).getByRole("button", { name: /Reopen/ });
  if ((await reopen.count()) > 0) {
    await reopen.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("button", { name: "Reopen" })).toBeDisabled(); // a reopen needs a reason
    await expectAccessible(page);
    await dialog.getByRole("button", { name: "Go back" }).click();
  }
});

test("the controller downloads a period's evidence pack, one ZIP", async ({ page }) => {
  await signIn(page, "dave");
  await page.goto("/periods");
  await workIn(page, "US01");
  const december = page.getByRole("row", { name: /December 2026/ });
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    december.getByRole("link", { name: /Evidence pack/ }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("evidence-US01-2026-12.zip");
  expect(await download.failure()).toBeNull(); // the app's tests hold its files and manifest to the record
  await expectAccessible(page);
});

test("@smoke the board shows a period's tasks by status, and a task its history", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/close");
  await workIn(page, "US01", SEPTEMBER);
  await expect(page.getByRole("heading", { level: 1, name: "Close checklist" })).toBeVisible();
  for (const column of ["To prepare", "To review", "Done"]) {
    await expect(page.getByRole("region", { name: new RegExp(column) })).toBeVisible();
  }
  await page.getByRole("button", { name: /^Controller's close sign-off/ }).click();
  await expect(page.getByRole("dialog").getByText("Generated", { exact: true })).toBeVisible();
  await expectAccessible(page);
});

// Not @smoke: it changes a shared task, so it runs in one browser.
test("a preparer marks a close task prepared on the board", async ({ page, request }) => {
  const dave = await apiAs(request, "dave");
  const key = () => ({ "Idempotency-Key": crypto.randomUUID() });
  if ((await dave.get(`/api/v1/periods/US01/${SEPTEMBER}`)).status() === 404) {
    const opened = await dave.post("/api/v1/periods", { headers: key(), data: { entity_id: "US01", period: SEPTEMBER } });
    expect(opened.status(), await opened.text()).toBe(201);
  }
  const checklist = await dave.get(`/api/v1/close/checklists?entity_id=US01&period=${SEPTEMBER}`);
  if (checklist.status() === 404) {
    const made = await dave.post("/api/v1/close/checklists", {
      headers: key(),
      data: { entity_id: "US01", period: SEPTEMBER },
    });
    expect(made.status(), await made.text()).toBe(201);
  }
  const task = `/api/v1/close/tasks/US01/${SEPTEMBER}/shipping_label_cutoff`;
  if (((await (await dave.get(task)).json()) as { status: string }).status !== "open") {
    const reopened = await dave.post(`${task}:reopen`, {
      headers: key(),
      data: { reason: "The browser suite prepares it again." },
    });
    expect(reopened.status(), await reopened.text()).toBe(200);
  }
  await signIn(page, "alice");
  await page.goto("/close");
  await workIn(page, "US01", SEPTEMBER);
  await expect(page.getByRole("heading", { level: 1, name: "Close checklist" })).toBeVisible();
  const toPrepare = page.getByRole("region", { name: /To prepare/ });
  await expectAccessible(page);
  await toPrepare.getByRole("button", { name: /^Cut off shipping labels/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Mark prepared" }).click();
  await dialog.getByLabel("Note (optional)").fill("Labels cut off at midnight, checked against the carrier file.");
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Mark prepared" }).click();
  await expect(dialog.locator(".facts__row").filter({ hasText: "Status" })).toContainText("To review");
  await dialog.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("region", { name: /To review/ }).getByRole("button", { name: /^Cut off shipping labels/ })).toBeVisible();
});

// The flux and the ledger read through Spark Connect: they run in one browser, not three at once.
test("the flux review shows each account's change and what still needs explaining", async ({ page }) => {
  test.setTimeout(180_000); // Spark Connect reads the ledger for it
  await signIn(page, "dave");
  await page.goto("/flux");
  await workIn(page, "US01");
  test.skip(!(await hasPeriod(page, JULY)), "July 2026 isn't on this stack: the end-to-end suite journals it");
  await workIn(page, "US01", JULY);
  // The flux and the ledger are read through Spark Connect, which can take a while when it starts cold.
  await expect(page.getByText(/changes explained/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("heading", { level: 1, name: "Flux review" })).toBeVisible();
  await expectAccessible(page);
});

test("the ledger shows September's balances and drills down to an account's posted lines", async ({ page }) => {
  test.setTimeout(180_000); // three reads through Spark Connect
  await signIn(page, "dave");
  await page.goto("/ledger");
  await workIn(page, "US01");
  // September holds the journals the end-to-end suite posts (5020 against 2410).
  test.skip(!(await hasPeriod(page, SEPTEMBER)), "September 2026 isn't on this stack: the end-to-end suite posts it");
  await workIn(page, "US01", SEPTEMBER);
  const account = page.getByRole("table", { name: "Balances" }).getByRole("link", { name: /^5020 / });
  test.skip(
    !(await account.waitFor({ state: "visible", timeout: 60_000 }).then(
      () => true,
      () => false,
    )),
    "nothing is posted to 5020 in September on this stack",
  );
  await expectAccessible(page);
  await account.click();
  await expect(page).toHaveURL(/\/ledger\/lines\?account=5020/);
  await expect(page.getByRole("heading", { level: 1, name: /Lines of 5020/ })).toBeVisible();
  await expect(page.getByRole("table").getByRole("link").first()).toBeVisible({ timeout: 60_000 });
  await expectAccessible(page);
  await page.getByRole("link", { name: "Ledger" }).first().click();
  await page.getByRole("tab", { name: "Roll-forward" }).click();
  await expect(page.getByText(/opens where the last one closed|don't open where they closed/).first()).toBeVisible({
    timeout: 60_000,
  });
  await expectAccessible(page);
});

test("a hovered row's links keep their contrast", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/journals");
  const row = page.getByRole("table", { name: "Journals" }).getByRole("row").nth(1);
  await row.hover();
  await page.waitForTimeout(500); // Carbon eases a row's hover colours in
  const [link, background] = await row.evaluate((tr) => {
    const a = tr.querySelector("a");
    let node: Element | null = a; // the first opaque background behind the link
    let paint = "rgb(255, 255, 255)";
    while (node !== null) {
      const colour = getComputedStyle(node).backgroundColor;
      if (colour !== "rgba(0, 0, 0, 0)" && colour !== "transparent") {
        paint = colour;
        break;
      }
      node = node.parentElement;
    }
    return [a ? getComputedStyle(a).color : "", paint];
  });
  const luminance = (rgb: string) => {
    const [r = 0, g = 0, b = 0] = (rgb.match(/\d+/g) ?? []).map(Number).map((c) => {
      const s = c / 255;
      return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const [hi, lo] = [luminance(background), luminance(link)].sort((a, b) => b - a) as [number, number];
  expect((hi + 0.05) / (lo + 0.05), `${link} on ${background}`).toBeGreaterThanOrEqual(4.5);
});
