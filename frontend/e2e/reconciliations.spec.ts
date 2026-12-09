// Account reconciliations in the browser (Stage 8c): a period's reconciliations by status and risk, and one worked
// from generation to approval: its GL balance read, supported and explained by its preparer, reviewed, and approved
// because it is high risk. December is a quarter's last month, so every sample profile is due in it.
import type { APIRequestContext, Page } from "@playwright/test";

import { apiAs, expect, expectAccessible, signIn, test } from "./kit";

const PERIOD = "2026-12";
const CASH = `/api/v1/reconciliations/US01/${PERIOD}/cash_operating`;
const key = () => ({ "Idempotency-Key": crypto.randomUUID() });

async function workIn(page: Page, entity: string, period: string): Promise<void> {
  await page.getByRole("combobox", { name: "Entity" }).first().selectOption(entity);
  await page.getByRole("combobox", { name: "Period" }).first().selectOption(period);
}

/** December's reconciliations generated (by the controller, through the API), with operating cash open again. */
async function cashOpen(request: APIRequestContext): Promise<void> {
  const dave = await apiAs(request, "dave");
  const summary = await dave.get(`/api/v1/reconciliations/summary?entity_id=US01&period=${PERIOD}`);
  expect(summary.status(), await summary.text()).toBe(200);
  if (((await summary.json()) as { total: number }).total === 0) {
    const made = await dave.post("/api/v1/reconciliations", { headers: key(), data: { entity_id: "US01", period: PERIOD } });
    expect(made.status(), await made.text()).toBe(201);
  }
  if (((await (await dave.get(CASH)).json()) as { status: string }).status !== "open") {
    const reopened = await dave.post(`${CASH}:reopen`, {
      headers: key(),
      data: { reason: "The browser suite works it again." },
    });
    expect(reopened.status(), await reopened.text()).toBe(200);
  }
}

test("@smoke a period's reconciliations are counted by status and risk", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/reconciliations");
  await workIn(page, "US01", PERIOD);
  await expect(page.getByRole("heading", { level: 1, name: "Account reconciliations" })).toBeVisible();
  await expect(page.getByLabel("Reconciliations by status and risk")).toContainText("Certified");
  await expectAccessible(page);
});

// Not @smoke: they change shared reconciliations and read the ledger through Spark Connect, so they run in one browser.
test("the controller generates a period's reconciliations and reads every GL balance", async ({ page }) => {
  test.setTimeout(180_000);
  await signIn(page, "dave");
  await page.goto("/reconciliations");
  await workIn(page, "US01", PERIOD);
  // isVisible() doesn't wait: decide only once the page has its summary (a slow runner was still loading it).
  await expect(page.getByLabel("Reconciliations by status and risk")).toBeVisible();
  const generate = page.getByRole("button", { name: "Generate the reconciliations" });
  if (await generate.isVisible()) {
    await generate.click();
    await expect(page.getByText(/^Generated \d+/)).toBeVisible();
  }
  await page.getByRole("button", { name: "Refresh every GL balance" }).click();
  await expect(page.getByText(/^Read \d+ GL balances/)).toBeVisible({ timeout: 90_000 });
  const cash = page.getByRole("row", { name: /Operating cash to the bank statement/ });
  await expect(cash).toContainText("High risk");
  await expectAccessible(page);
});

test("a high-risk reconciliation goes from its preparer through review to approval", async ({ page, request }) => {
  test.setTimeout(240_000);
  await cashOpen(request);
  await signIn(page, "alice");
  await page.goto(`/reconciliations/US01/${PERIOD}/cash_operating`);
  await expect(page.getByRole("heading", { level: 1, name: /^1010 Operating cash/ })).toBeVisible();
  await page.getByRole("button", { name: "Refresh the GL balance" }).click();
  await expect(page.getByText("The GL balance was read again.")).toBeVisible({ timeout: 90_000 });
  const balances = page.getByRole("region", { name: "Balances" });
  const gl = (await balances.locator(".recon-balance__value").first().innerText()).replace(/[^0-9.-]/g, "");
  await page.getByLabel("Supporting balance (USD)").fill(gl);
  await page.getByLabel("Its source and document").fill("December's bank statement, closing balance.");
  await page.getByRole("button", { name: "Save the supporting balance" }).click();
  await expect(page.getByText("Fully explained")).toBeVisible();
  // An item the difference doesn't need puts it outside the tolerance, until it is removed.
  await page.getByLabel("Kind").selectOption("list_component");
  await page.getByLabel("Amount (negative to reduce)").fill("1.00");
  await page.getByLabel("Description").fill("A deposit counted twice");
  await page.getByRole("button", { name: "Add the item" }).click();
  await expect(page.getByText(/More than the tolerance/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark prepared" })).toHaveCount(0);
  await expectAccessible(page);
  await page.getByRole("table", { name: "Reconciling items" }).getByRole("button", { name: "Remove" }).last().click();
  await expect(page.getByText("Fully explained")).toBeVisible();
  await page.getByRole("button", { name: "Mark prepared" }).click();
  await expect(page.getByText("Prepared.", { exact: true })).toBeVisible();

  await signIn(page, "dave");
  await page.goto(`/reconciliations/US01/${PERIOD}/cash_operating`);
  await page.getByRole("button", { name: "Review", exact: true }).click();
  await expect(page.getByText("Reviewed.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0); // its approver is erin

  await signIn(page, "erin");
  await page.goto(`/reconciliations/US01/${PERIOD}/cash_operating`);
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Approved: the reconciliation is certified.")).toBeVisible();
  await expect(page.locator(".tag-row").first()).toContainText("Certified");
  await expect(page.getByRole("list").filter({ hasText: "Approved" }).first()).toBeVisible();
  await expectAccessible(page);
});

// Stage 8c-2: the supporting-balances job runs on the stack, so this takes the time a Spark job does.
test("the controller computes the supporting balances, and a computed reconciliation reads them", async ({
  page,
  request,
}) => {
  test.setTimeout(360_000);
  await cashOpen(request); // December's reconciliations generated
  await signIn(page, "dave");
  await page.goto("/reconciliations");
  await workIn(page, "US01", PERIOD);
  const runs = page.getByRole("region", { name: "Supporting balances" });
  await runs.getByRole("button", { name: "Compute the supporting balances" }).click();
  await expect(runs.getByText("Computing")).toBeVisible({ timeout: 30_000 });
  await expect(runs.getByText("Computed", { exact: true })).toBeVisible({ timeout: 300_000 });
  await expectAccessible(page);

  await signIn(page, "alice");
  await page.goto(`/reconciliations/US01/${PERIOD}/stored_value`);
  await expect(page.getByText("The stored-value ledger (template 8)")).toBeVisible();
  await page.getByRole("button", { name: "Refresh the GL balance" }).click();
  await expect(page.getByText(/^stored_value, computed by run /)).toBeVisible({ timeout: 90_000 });
  await expect(page.getByLabel("Supporting balance (USD)")).toHaveCount(0); // a computed balance isn't typed in
  await expectAccessible(page);
});
