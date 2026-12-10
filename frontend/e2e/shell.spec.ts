// The frame (Stage 9a): who sees what, signed-out and unknown pages, and the theme.
import { expect, expectAccessible, openModule, signIn, test } from "./kit";

test("@smoke a preparer sees their navigation and home page, with no accessibility findings", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Welcome, alice" })).toBeVisible();
  const nav = await openModule(page, "Journal Entry");
  await expect(nav.getByRole("link", { name: "Journals", exact: true })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Approvals" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Account Reconciliations" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Waiting for your approval" })).toBeVisible();
  await expectAccessible(page);
});

test("someone without access to journals sees only the home page", async ({ page }) => {
  await signIn(page, "carol");
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "Welcome, carol" })).toBeVisible();
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await expect(nav.getByRole("link", { name: "Home" })).toBeVisible();
  await expect(nav.getByRole("button", { name: "Journal Entry" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "Journals", exact: true })).toHaveCount(0);
  await expectAccessible(page);
});

test("@smoke without a sign-in the page says so", async ({ page }) => {
  await page.goto("/__dev/logout");
  await page.goto("/journals");
  await expect(page.getByRole("heading", { level: 1, name: "You're not signed in" })).toBeVisible();
  await expectAccessible(page);
});

test("an unknown address says the page isn't there", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
  await expectAccessible(page);
});

test("the theme follows the user's choice, and is kept", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/");
  await page.getByRole("button", { name: "Your profile" }).click();
  await page.getByText("Dark", { exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
  await expectAccessible(page);
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "dark");
  await page.getByRole("button", { name: "Your profile" }).click();
  await page.getByText("Light", { exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-mantine-color-scheme", "light");
});
