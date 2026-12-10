// Stage 17d-2: a reconciliation profile set built on screen: its statements, a profile with its account, people and a
// checklist question, a problem shown while a field is wrong, and the set saved as a draft. The sample set stays the
// active one, so nothing else the suite does changes.
import { expect, expectAccessible, signIn, test, unique } from "./kit";

test("@smoke a reconciliation profile set built on screen and saved as a draft", async ({ page }) => {
  test.setTimeout(120_000);
  const id = unique("ui_recs").replace(/[^a-z0-9_]/g, "_").toLowerCase();
  await signIn(page, "alice");
  await page.goto("/admin/configurations/reconciliation-profiles/new");
  await expect(page.getByRole("heading", { level: 1, name: "New reconciliation profiles" })).toBeVisible();
  await page.getByRole("textbox", { name: "Profile set id" }).fill(id);
  await page.getByRole("textbox", { name: "Name", exact: true }).first().fill(`Browser test ${id}`);
  await page.getByRole("textbox", { name: "What the preparer affirms (optional)" }).fill("I prepared it from complete documents.");
  await page.getByRole("button", { name: "Add a profile" }).click();
  const form = page.getByRole("region", { name: /^Profile profile_\d+$/ });
  await expect(form.getByText("It needs a name, up to 200 characters.")).toBeVisible();
  await form.getByRole("textbox", { name: "Name", exact: true }).fill("Payout provider clearing");
  await form.getByRole("combobox", { name: "Account" }).fill("1130");
  await page.getByRole("option", { name: /^1130 / }).click();
  await form.getByRole("textbox", { name: /^Preparer/ }).fill("1001");
  await form.getByRole("textbox", { name: /^Reviewer/ }).fill("1001"); // the same person: a problem shown
  await expect(form.getByText("The preparer, the reviewer and the approver are different people.")).toBeVisible();
  await form.getByRole("textbox", { name: /^Reviewer/ }).fill("1004");
  await form.getByRole("button", { name: "Add a question" }).click();
  await form.getByRole("textbox", { name: "Question 1", exact: true }).fill("Is the provider's report attached?");
  await expect(form.getByText("This profile can't be saved as it is")).toHaveCount(0);
  await expect(page.getByRole("table", { name: "Profiles" }).getByRole("row", { name: /Payout provider clearing/ })).toContainText(
    "None",
  );
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save as a draft" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `Reconciliation profiles: ${id}` })).toBeVisible();
  await expectAccessible(page);
});
