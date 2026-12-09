// Recurring journals (Stage 9b): the working entity's active recurring journals, each with its schedule, amount,
// next due period and the journals it made. The stack's sample data activates one, from November 2026.
import { expect, expectAccessible, signIn, test } from "./kit";

test("@smoke a preparer sees the recurring journals with their schedules", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("link", { name: "Recurring journals" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Recurring journals" })).toBeVisible();
  const item = page
    .getByRole("listitem")
    .filter({ has: page.getByRole("heading", { name: "Monthly chargeback reserve top-up" }) });
  await expect(item).toContainText("Monthly, on day 28");
  await expect(item).toContainText("from November 2026 until further notice");
  await expect(item).toContainText("$2,500.00");
  await expect(item).toContainText("Next due");
  await expectAccessible(page);
});
