// Journals in the browser (Stage 9a): the editor, the list, the inbox, approving and rejecting, a stale page, and
// amounts shown to the last digit.
import { apiAs, choose, expect, expectAccessible, journal, signIn, test, unique } from "./kit";

async function chooseAccount(page: import("@playwright/test").Page, line: number, code: string): Promise<void> {
  const box = page.getByRole("combobox", { name: `Account for line ${line}` });
  await box.click();
  await box.fill(code);
  await page.getByRole("option", { name: new RegExp(`^${code} `) }).click();
}

test("@smoke a preparer writes a journal in the editor, saves it and submits it", async ({ page }) => {
  const description = unique("Dispute fees for week 50, from the editor");
  await signIn(page, "alice");
  await page.goto("/journals/new");
  await expect(page.getByRole("heading", { level: 1, name: "New journal" })).toBeVisible();
  await choose(page.getByRole("combobox", { name: "Template" }), "Standard journal");
  await page.getByLabel("Accounting date").fill("2026-12-15");
  await page.getByLabel("Description", { exact: true }).fill(description);
  await chooseAccount(page, 1, "6050");
  await page.getByLabel("Debit for line 1").fill("1,234.56");
  await chooseAccount(page, 2, "2430");
  await page.getByLabel("Credit for line 2").fill("1234.56");
  await expect(page.getByText("Balanced", { exact: true })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page).toHaveURL(/\/journals\/[0-9a-f-]{36}$/);
  await expect(page.getByText(description)).toBeVisible();
  await expect(page.getByText("Draft", { exact: true })).toBeVisible();
  await expect(page.getByRole("cell", { name: "1,234.56" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByText("Submitted for approval.")).toBeVisible();
  await expect(page.getByText("Pending approval", { exact: true })).toBeVisible();
  await expectAccessible(page);
});

test("the editor says what to fix, and the server's refusal shows on the page", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/journals/new");
  await choose(page.getByRole("combobox", { name: "Template" }), "Standard journal");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("At least 10 characters", { exact: true })).toBeVisible();
  await expect(page.getByText("A journal needs at least two lines")).toBeVisible();
  await page.getByLabel("Description", { exact: true }).fill(unique("An unbalanced journal on purpose"));
  await chooseAccount(page, 1, "6050");
  await page.getByLabel("Debit for line 1").fill("10.00");
  await chooseAccount(page, 2, "2430");
  await page.getByLabel("Credit for line 2").fill("5.00");
  await expect(page.getByText("Not balanced", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByRole("status").or(page.getByRole("alert")).filter({ hasText: /balance/i }).first()).toBeVisible();
  await expect(page).toHaveURL(/\/journals\/new$/);
  await expectAccessible(page);
});

test("the list filters by status and by the preparer", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/journals");
  await expect(page.getByRole("heading", { level: 1, name: "Journals" })).toBeVisible();
  await expectAccessible(page);
  await choose(page.getByRole("combobox", { name: "Status" }), "Draft");
  await expect(page).toHaveURL(/status=draft/);
  await expect(page.locator("[aria-busy]").first()).toHaveAttribute("aria-busy", "false");
  const statuses = page.getByRole("grid", { name: "Journals" }).locator('[role="gridcell"][aria-colindex="4"]');
  await expect(statuses.first()).toHaveText("Draft");
  for (const text of await statuses.allTextContents()) expect(text).toBe("Draft");
  await page.getByText("Only mine", { exact: true }).click();
  await expect(page).toHaveURL(/mine=true/);
});

test("@smoke an approver approves a journal from the inbox", async ({ page, request }) => {
  const description = unique("Dispute fees billed this week, for the inbox");
  const pending = await journal(request, description, 600_000, { submit: true });
  await signIn(page, "dave");
  await page.goto("/approvals");
  await expect(page.getByRole("heading", { level: 1, name: "Approvals" })).toBeVisible();
  const row = page.getByRole("row").filter({ hasText: description });
  await expect(row).toBeVisible();
  await expectAccessible(page);
  await row.getByRole("link").click();
  await expect(page).toHaveURL(new RegExp(`/journals/${pending.journal_id}$`));
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Approved.", { exact: true })).toBeVisible();
  await expect(page.getByText("Approved", { exact: true }).first()).toBeVisible();
});

test("rejecting needs a reason, and the preparer reads it in the history", async ({ page, request }) => {
  const description = unique("Dispute fees to send back");
  const pending = await journal(request, description, 600_000, { submit: true });
  const reason = "Attach the provider's invoice, please.";
  await signIn(page, "dave");
  await page.goto(`/journals/${pending.journal_id}`);
  await page.getByRole("button", { name: "Reject" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("button", { name: "Reject" })).toBeDisabled();
  await dialog.getByLabel("Reason").fill(reason);
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByText("Sent back to the preparer.")).toBeVisible();
  await signIn(page, "alice");
  await page.goto(`/journals/${pending.journal_id}`);
  await expect(page.getByText("Rejected", { exact: true })).toBeVisible();
  await expect(page.getByText(reason)).toBeVisible();
});

test("a journal someone else changed says so, and offers a reload", async ({ page, request }) => {
  const pending = await journal(request, unique("Dispute fees recalled under an approver"), 600_000, { submit: true });
  await signIn(page, "dave");
  await page.goto(`/journals/${pending.journal_id}`);
  await expect(page.getByRole("button", { name: "Approve" })).toBeVisible();
  const alice = await apiAs(request, "alice");
  const recalled = await alice.post(`/api/v1/journals/${pending.journal_id}:recall`, {
    headers: { "Idempotency-Key": crypto.randomUUID(), "If-Match": pending.etag },
  });
  expect(recalled.status()).toBe(200);
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText("Someone changed this")).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0);
});

test("@smoke amounts are shown to the last digit", async ({ page, request }) => {
  const big = await journal(request, unique("The largest line a journal may carry"), 1_000_000_000_000_000);
  await signIn(page, "alice");
  await page.goto(`/journals/${big.journal_id}`);
  await expect(page.getByRole("row", { name: /Totals/ })).toContainText("10,000,000,000,000.00");
  await expectAccessible(page);
});
