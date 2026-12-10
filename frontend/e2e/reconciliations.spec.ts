// Account reconciliations in the browser (Stage 8c): a period's reconciliations by status and risk, and one worked
// from generation to approval: its GL balance read, supported and explained by its preparer, reviewed, and approved
// because it is high risk. December is a quarter's last month, so every sample profile is due in it. Stage 17b: the
// cash reconciliation is laid out as a bank reconciliation, and the carrier accrual's supporting balance is its
// schedule's.
import type { APIRequestContext, Page } from "@playwright/test";

import { apiAs, choose, expect, expectAccessible, signIn, test, workIn } from "./kit";

const PERIOD = "2026-12";
const CASH = `/api/v1/reconciliations/US01/${PERIOD}/cash_operating`;
const CARRIER = `/api/v1/reconciliations/US01/${PERIOD}/carrier_accrual`;
const key = () => ({ "Idempotency-Key": crypto.randomUUID() });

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

/** December's carrier accrual reconciliation (Stage 17b), generated if an earlier version's generation left it out,
 * and open. */
async function carrierOpen(request: APIRequestContext): Promise<void> {
  const dave = await apiAs(request, "dave");
  if ((await dave.get(CARRIER)).status() === 404) {
    const made = await dave.post("/api/v1/reconciliations", { headers: key(), data: { entity_id: "US01", period: PERIOD } });
    expect([201, 409], await made.text()).toContain(made.status());
  }
  const found = await dave.get(CARRIER);
  expect(found.status(), await found.text()).toBe(200);
  if (((await found.json()) as { status: string }).status !== "open") {
    const reopened = await dave.post(`${CARRIER}:reopen`, {
      headers: key(),
      data: { reason: "The browser suite adds to its schedule." },
    });
    expect(reopened.status(), await reopened.text()).toBe(200);
  }
}

/** A sign-off through its statement's dialog (Stage 17c-2): the statement affirmed, then signed off. */
async function affirmAndSignOff(page: Page, button: string, dialog: string): Promise<void> {
  await page.getByRole("button", { name: button, exact: true }).click();
  const shown = page.getByRole("dialog", { name: dialog });
  await expect(shown.getByRole("button", { name: button, exact: true })).toBeDisabled();
  await shown.getByRole("checkbox", { name: "I affirm this statement" }).check();
  await shown.getByRole("button", { name: button, exact: true }).click();
  await expect(shown).toBeHidden();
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
  await page.getByLabel("Statement's closing balance (USD)").fill(gl); // Stage 17b: a bank reconciliation
  await page.getByLabel("Its source and document").fill("December's bank statement, closing balance.");
  await page.getByRole("button", { name: "Save the supporting balance" }).click();
  await expect(page.getByText("Fully explained")).toBeVisible();
  const bank = page.getByRole("table", { name: "Bank reconciliation" });
  await expect(bank.getByRole("row", { name: /^Difference/ })).toContainText("0.00");
  // An item the difference doesn't need puts it outside the tolerance, until it is removed.
  await choose(page.getByRole("combobox", { name: "Kind" }), { value: "list_component" });
  await page.getByLabel("Amount (negative to reduce)").fill("1.00");
  await page.getByLabel("Description").fill("A deposit counted twice");
  await page.getByRole("button", { name: "Add the item" }).click();
  await expect(page.getByText(/More than the tolerance/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Mark prepared" })).toHaveCount(0);
  await expectAccessible(page);
  await page.getByRole("table", { name: "Reconciling items" }).getByRole("button", { name: "Remove" }).last().click();
  await expect(page.getByText("Fully explained")).toBeVisible();
  // Stage 17c-2: the checklist answered, a no with its reason, then each sign-off affirms its statement
  await expect(page.getByRole("button", { name: "Mark prepared" })).toHaveCount(0);
  const checklist = page.getByRole("region", { name: "Checklist" });
  const attached = checklist.getByRole("region", { name: /^1\. Is the bank statement/ });
  await attached.getByText("Yes", { exact: true }).click();
  const old = checklist.getByRole("region", { name: /^2\. Has every outstanding item/ });
  await old.getByText("No", { exact: true }).click();
  await old.getByLabel("Comment: why not").fill("Two cheques from November are with the bank's investigations team.");
  const save = checklist.getByRole("button", { name: "Save the answers" });
  if (await save.isEnabled()) await save.click(); // a stack the suite ran on before may hold these answers already
  await expect(checklist.getByText(/to answer before it is prepared/)).toHaveCount(0);
  await expectAccessible(page);
  await affirmAndSignOff(page, "Mark prepared", "Prepare the reconciliation");
  await expect(page.getByText("Prepared.", { exact: true })).toBeVisible();

  await signIn(page, "dave");
  await page.goto(`/reconciliations/US01/${PERIOD}/cash_operating`);
  await expect(page.getByRole("region", { name: "Checklist" }).getByText(/^No: Two cheques/)).toBeVisible();
  await affirmAndSignOff(page, "Review", "Review the reconciliation");
  await expect(page.getByText("Reviewed.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0); // its approver is erin

  await signIn(page, "erin");
  await page.goto(`/reconciliations/US01/${PERIOD}/cash_operating`);
  await affirmAndSignOff(page, "Approve", "Approve the reconciliation");
  await expect(page.getByText("Approved: the reconciliation is certified.")).toBeVisible();
  await expect(page.locator(".tag-row").first()).toContainText("Certified");
  await expect(page.getByRole("list").filter({ hasText: "Approved" }).first()).toBeVisible();
  await expectAccessible(page);
});

test("an accrual reconciliation's schedule gives its supporting balance, and an accrual is settled", async ({
  page,
  request,
}) => {
  test.setTimeout(120_000);
  await carrierOpen(request);
  const labels = `November's labels ${String(Date.now())}`; // the stack keeps earlier runs' lines
  await signIn(page, "alice");
  await page.goto(`/reconciliations/US01/${PERIOD}/carrier_accrual`);
  await expect(page.getByRole("heading", { level: 1, name: /^2410 Carrier accrual/ })).toBeVisible();
  const form = page.getByRole("region", { name: "Add an accrual" });
  await form.getByLabel("Amount (USD)").fill("250.00");
  await form.getByLabel("Month accrued").fill("2026-11");
  await form.getByLabel("Month expected to settle").fill("2026-11");
  await form.getByLabel("Description").fill(labels);
  await form.getByRole("button", { name: "Add the line" }).click();
  const schedule = page.getByRole("table", { name: "Accrual schedule" });
  const row = schedule.getByRole("row", { name: new RegExp(labels) });
  await expect(row).toContainText("Overdue"); // still open after November
  await expect(page.getByText(/^its accrual schedule: \d+ accruals? open at 2026-12-31$/)).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: `Settle ${labels}` }).click();
  const settle = page.getByRole("region", { name: `Settle ${labels}` });
  await settle.getByLabel("How it settled (the invoice or payment, optional)").fill("Carrier invoice, December");
  await settle.getByRole("button", { name: "Settle" }).click();
  await expect(row).toContainText("Settled");
  await expect(row).toContainText("settled in December 2026");
  await expectAccessible(page);
});

test("a required adjustment's action plan is set, found by its owner and marked done", async ({ page, request }) => {
  test.setTimeout(120_000);
  await carrierOpen(request);
  const credit = `A carrier credit not yet booked ${String(Date.now())}`; // the stack keeps earlier runs' items
  const alice = await apiAs(request, "alice");
  const added = await alice.post(`${CARRIER}/items`, {
    headers: key(),
    data: { kind: "adjustment", description: credit, amount_minor: 4_000, arose_on: "2026-12-20" },
  });
  expect(added.status(), await added.text()).toBe(201);
  await signIn(page, "alice");
  await page.goto(`/reconciliations/US01/${PERIOD}/carrier_accrual`);
  await page.getByRole("button", { name: `Set a plan for ${credit}` }).click();
  const form = page.getByRole("region", { name: `Set an action plan for ${credit}` });
  await form.getByRole("combobox", { name: "Owner" }).fill("dave");
  await page.getByRole("option", { name: /dave@example\.com/ }).click();
  await form.getByLabel("Due on").fill("2026-12-31");
  await form.getByLabel("What will be done").fill("Book the carrier's credit note when it arrives.");
  await form.getByRole("button", { name: "Set the plan" }).click();
  const row = page.getByRole("table", { name: "Reconciling items" }).getByRole("row", { name: new RegExp(credit) });
  await expect(row).toContainText("Due Dec 31, 2026");
  await expectAccessible(page);

  await signIn(page, "dave");
  await page.goto("/action-plans");
  await workIn(page, "US01");
  await page.getByRole("switch", { name: "Only mine" }).check();
  const plans = page.getByRole("table", { name: "Action plans" });
  await expect(plans.getByRole("row", { name: new RegExp(credit) })).toBeVisible();
  await expectAccessible(page);
  await plans.getByRole("row", { name: new RegExp(credit) }).getByRole("link").click();
  await page.getByRole("button", { name: `Mark done the plan for ${credit}` }).click();
  const done = page.getByRole("region", { name: `Mark the plan for ${credit} done` });
  await done.getByLabel("What was done").fill("Booked in December's carrier journal.");
  await done.getByRole("button", { name: "Mark the plan done" }).click();
  await expect(page.getByRole("table", { name: "Reconciling items" }).getByRole("row", { name: new RegExp(credit) }))
    .toContainText(/Done /);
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
