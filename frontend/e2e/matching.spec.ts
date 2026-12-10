// Transaction Matching (Stage 15c): the match set library, a match set's rules in words, a run started from its page
// and settled by the stand-in job, the data sources and the runs. The sample step activates the bank template's data
// sources and match set (tools/ui_sample_data.py); the lake holds the generator's tiny data on the gate's stack.
import { expect, expectAccessible, navigate, signIn, test, workIn } from "./kit";

const SET = "Template 3: Stripe payouts to bai2 bank credits (US01)";

test("a match preparer reads a match set's rules in words and runs it", async ({ page }) => {
  test.setTimeout(300_000); // the run is a job on the stack: a Spark session starts for it
  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await navigate(page, "Transaction Matching", "Match sets");
  await expect(page.getByRole("heading", { level: 1, name: "Match sets" })).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("link", { name: SET }).click();
  await expect(page.getByRole("heading", { level: 1, name: SET })).toBeVisible();
  await expect(page.getByRole("heading", { level: 3, name: "1. Payout credited on time" })).toBeVisible();
  await expect(page.getByText("Both sides are in the same currency").first()).toBeVisible();
  await expect(
    page.getByText("b.value_date is from 1 business day before to 2 business days after a.value_date on the US_FED calendar"),
  ).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Run now" }).click();
  const newest = page.getByRole("region", { name: "Runs in US01" }).getByRole("row").nth(1); // newest first
  await expect(newest).toContainText("Running", { timeout: 30_000 });
  await expect(newest).toContainText("Succeeded", { timeout: 240_000 }); // the page refreshes while it runs
  await expectAccessible(page);

  await navigate(page, "Transaction Matching", "Data sources");
  await page.getByRole("link", { name: "bank_bai2" }).click();
  await expect(page.getByRole("table", { name: "Mapping" }).getByRole("row").filter({ hasText: "amount_minor" })).toHaveCount(1);
  await expectAccessible(page);

  await navigate(page, "Transaction Matching", "Matching runs");
  await expect(page.getByRole("region", { name: "Matching runs" }).getByRole("row").nth(1)).toContainText("Succeeded");
  await expectAccessible(page);
});
