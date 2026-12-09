// Governance and administration (Stage 9c): a configuration through maker-checker by two people, roles granted and
// revoked, a delegation, the audit log with the chain's verification, and the runs. Each test leaves the stack as
// other tests read it: the template it adds is retired, the role revoked, the delegation ended.
import { apiAs, expect, expectAccessible, signIn, test, unique } from "./kit";

test("a template goes from draft to active and is retired, with two people", async ({ page, request }) => {
  test.setTimeout(120_000);
  await apiAs(request, "alice");
  const versions = (await (await request.get("/api/v1/journal-templates/sample_standard_journal/versions")).json()) as {
    items: { version: number; status: string }[];
  };
  const active = versions.items.find((v) => v.status === "active");
  expect(active).toBeDefined();
  const sample = (await (
    await request.get(`/api/v1/journal-templates/sample_standard_journal/versions/${String(active?.version)}`)
  ).json()) as { spec: Record<string, unknown> };
  const id = unique("e2e_template").replace(/[^a-z0-9_]/g, "_").toLowerCase();
  const spec = { ...sample.spec, template_id: id, name: `Browser test ${id}` };

  await signIn(page, "alice");
  await page.goto("/admin/configurations?kind=journal-templates");
  await expect(page.getByRole("heading", { level: 1, name: "Configurations" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "New configuration" }).click();
  await page.getByLabel("Specification (JSON)").fill("{ not json");
  await page.getByRole("button", { name: "Save the draft" }).click();
  await expect(page.getByLabel("Specification (JSON)")).toHaveAttribute("aria-invalid", "true"); // not sent
  await page.getByLabel("Specification (JSON)").fill(JSON.stringify(spec, null, 2));
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save the draft" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `Journal templates: ${id}` })).toBeVisible();
  await expect(page.getByText("This is the first version")).toBeVisible();
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByText("Submitted. Someone else approves it.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve" })).toHaveCount(0); // never their own
  const url = page.url();

  await signIn(page, "dave");
  await page.goto(url);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Approved. It is activated next.")).toBeVisible();
  await page.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText("Active. The version it replaces is retired.")).toBeVisible();
  await page.getByRole("tab", { name: "Specification" }).click();
  await expect(page.getByRole("region", { name: "Specification" })).toContainText(id);
  await expectAccessible(page);
  await page.getByRole("button", { name: "Retire" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Retire" }).click();
  await expect(page.getByText("Retired.", { exact: true })).toBeVisible();
});

test("an administrator grants a role to a colleague found by name, and revokes it", async ({ page }) => {
  await signIn(page, "bob"); // so the directory knows bob's name
  await page.goto("/");
  await signIn(page, "dave");
  await page.goto("/admin/access");
  await expect(page.getByRole("heading", { level: 1, name: "Roles and access" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Grant a role" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox", { name: "To", exact: true }).fill("bob");
  await page.getByRole("option", { name: /bob/ }).first().click();
  await dialog.getByLabel("Role").selectOption("config_author"); // a role bob holds nowhere
  await dialog.getByRole("combobox", { name: "Where" }).fill("US01");
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Grant a role" }).click();
  const granted = page.getByRole("row").filter({ hasText: "1002" }).filter({ hasText: "config_author" });
  await expect(granted).toHaveCount(1);
  await granted.getByRole("button", { name: /Revoke/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Revoke" }).click();
  await expect(granted).toHaveCount(0);
});

test("an approver delegates next year's approvals and ends the delegation", async ({ page }) => {
  await signIn(page, "alice"); // so the directory knows alice's name
  await page.goto("/");
  await signIn(page, "erin");
  await page.goto("/delegations");
  await expect(page.getByRole("heading", { level: 1, name: "Delegations" })).toBeVisible();
  await page.getByRole("button", { name: "Delegate my approvals" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox", { name: "To", exact: true }).fill("alice");
  await page.getByRole("option", { name: /alice/ }).first().click();
  await dialog.getByLabel("Starts").fill("2027-03-01");
  await dialog.getByLabel("Ends").fill("2027-03-05");
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Delegate", exact: true }).click();
  const given = page.getByRole("table", { name: "You delegated" }).getByRole("row").filter({ hasText: "Upcoming" });
  await expect(given.first()).toBeVisible();
  const before = await given.count();
  await given.first().getByRole("button", { name: "End it now" }).click();
  await expect(given).toHaveCount(before - 1);
});

test("@smoke an auditor reads the audit log and verifies the chain to its head", async ({ page }) => {
  test.setTimeout(120_000);
  await signIn(page, "dave");
  await page.goto("/");
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("button", { name: "Administration" }).click();
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Audit log" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Audit log" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Events" }).getByRole("row").nth(1)).toBeVisible();
  await expectAccessible(page);
  await page.getByLabel("Action").fill("journal.approve");
  await page.getByRole("button", { name: "Filter" }).click();
  await expect(page.getByRole("table", { name: "Events" })).not.toContainText("journal.submit");
  await page.getByRole("button", { name: "Verify the chain" }).click();
  await expect(page.getByText("The chain is intact")).toBeVisible({ timeout: 90_000 });
  await expectAccessible(page);
});

test("a controller sees the entity's journaling and posting runs", async ({ page }) => {
  await signIn(page, "dave");
  await page.goto("/");
  await page.getByRole("combobox", { name: "Entity" }).first().selectOption("US01");
  await page.goto("/runs");
  await expect(page.getByRole("heading", { level: 1, name: "Journaling and posting runs" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Start a journaling run" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("tab", { name: "Posting" }).click();
  await expect(page.getByRole("button", { name: "Start a posting run" })).toBeVisible();
  await expectAccessible(page);
});
