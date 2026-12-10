// Governance and administration (Stage 9c): a configuration through maker-checker by two people, roles granted and
// revoked, a delegation, the audit log with the chain's verification, and the runs. Each test leaves the stack as
// other tests read it: the template it adds is retired, the role revoked, the delegation ended.
import { apiAs, choose, expect, expectAccessible, introduce, navigate, signIn, test, unique, workIn } from "./kit";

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
  // Stage 16a: a template has a builder of its own now, with the specification as JSON on its second tab
  await expect(page.getByRole("heading", { level: 1, name: "New journal template" })).toBeVisible();
  await page.getByRole("tab", { name: "JSON" }).click();
  const json = page.getByRole("textbox", { name: "The specification as JSON" });
  await json.fill("{ not json");
  await page.getByRole("button", { name: "Use this JSON in the forms" }).click();
  await expect(json).toHaveAttribute("aria-invalid", "true"); // not read
  await json.fill(JSON.stringify(spec, null, 2));
  await page.getByRole("button", { name: "Use this JSON in the forms" }).click();
  await expect(page.getByRole("textbox", { name: "Template id" })).toHaveValue(id); // the forms took it
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save as a draft" }).click();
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
  await introduce(page, "bob"); // so the directory knows bob's name
  await signIn(page, "dave");
  await page.goto("/admin/access");
  await expect(page.getByRole("heading", { level: 1, name: "Roles and access" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Grant a role", exact: true }).click(); // not "… to a group" (13a)
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("combobox", { name: "To", exact: true }).fill("bob");
  await page.getByRole("option", { name: /bob/ }).first().click();
  await choose(dialog.getByRole("combobox", { name: "Role" }), "config_author"); // a role bob holds nowhere
  await dialog.getByRole("combobox", { name: "Where" }).fill("US01");
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Grant a role" }).click();
  const granted = page.getByRole("row").filter({ hasText: "1002" }).filter({ hasText: "config_author" });
  await expect(granted).toHaveCount(1);
  await granted.getByRole("button", { name: /Revoke/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Revoke" }).click();
  await expect(granted).toHaveCount(0);
});

test("an administrator grants a role to a group, a member acts with it, and the grant is revoked", async ({
  page,
  request,
}) => {
  // Stage 13a: carol holds nothing of her own, and is in Close Reviewers (the jobs emulator's identity endpoint).
  // A run cut short can leave the group's grant behind: take it away first, so the grant below is the only one.
  await apiAs(request, "dave");
  const left = (await (await request.get("/api/v1/group-role-assignments?q=Close%20Reviewers")).json()) as {
    items: { assignment_id: string; group: string; role: string }[];
  };
  for (const g of left.items.filter((g) => g.group === "Close Reviewers" && g.role === "config_author")) {
    const revoked = await request.post(`/api/v1/group-role-assignments/${g.assignment_id}:revoke`, {
      headers: { "Idempotency-Key": crypto.randomUUID() },
    });
    expect(revoked.status(), await revoked.text()).toBe(200);
  }

  await signIn(page, "dave");
  await page.goto("/admin/access");
  await expect(page.getByRole("heading", { level: 2, name: "Roles granted to groups" })).toBeVisible();
  await page.getByRole("button", { name: "Grant a role to a group" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Group", { exact: true }).fill("Close Reviewers");
  await choose(dialog.getByRole("combobox", { name: "Role" }), "config_author"); // reads and drafts configurations, not journals
  await dialog.getByRole("combobox", { name: "Where" }).fill("GLOBAL");
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Grant a role" }).click();
  await expect(dialog).toBeHidden();
  const granted = page
    .getByRole("row")
    .filter({ hasText: "Close Reviewers" })
    .filter({ hasText: "config_author" });
  await expect(granted).toHaveCount(1);

  await signIn(page, "carol"); // her groups are read with her sign-in's token
  await page.goto("/");
  const access = page.getByRole("table", { name: "Your access" });
  await expect(access.getByRole("row").filter({ hasText: "config_author" })).toContainText("Through Close Reviewers");
  await expectAccessible(page);
  await page.goto("/admin/configurations?kind=journal-templates");
  await expect(page.getByRole("heading", { level: 1, name: "Configurations" })).toBeVisible();
  await expect(page.getByRole("button", { name: "New configuration" })).toBeVisible(); // acting with the role

  await signIn(page, "dave");
  await page.goto("/admin/access");
  await granted.getByRole("button", { name: /Revoke/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Revoke" }).click();
  await expect(granted).toHaveCount(0);

  await signIn(page, "carol");
  await page.goto("/");
  await expect(page.getByText("You hold no role yet.", { exact: false })).toBeVisible(); // gone at her next request
});

test("a person the workspace deactivated is marked on the access page, and their grant revoked", async ({
  page,
  request,
}) => {
  test.setTimeout(150_000);
  // Stage 13c: frank signs in once and holds a role; then the workspace (the jobs emulator) deactivates him, and the
  // app's scan of the workspace's users (every 15 s on this stack) marks him gone.
  await introduce(page, "frank");
  await apiAs(request, "dave");
  const franks = async () =>
    ((await (await request.get("/api/v1/role-assignments?user_id=1007")).json()) as {
      items: { assignment_id: string; leaver: string | null }[];
    }).items;
  for (const left of await franks()) {
    await request.post(`/api/v1/role-assignments/${left.assignment_id}:revoke`, {
      headers: { "Idempotency-Key": crypto.randomUUID() },
    });
  }
  const made = await request.post("/api/v1/role-assignments", {
    headers: { "Idempotency-Key": crypto.randomUUID() },
    data: { user_id: "1007", role: "auditor", scope: "EU01" },
  });
  expect(made.status(), await made.text()).toBe(201);
  const leaver = "http://jobs:8080/__emulator/leaver"; // the emulator's test switch, on the stack's network
  try {
    expect((await request.post(leaver, { data: { user: "frank", as: "inactive" } })).ok()).toBe(true);
    await expect.poll(async () => (await franks())[0]?.leaver, { timeout: 90_000, intervals: [2_000] }).toBe("gone");
    await signIn(page, "dave");
    await page.goto("/admin/access");
    const row = page.getByRole("row").filter({ hasText: "1007" }).filter({ hasText: "auditor" });
    await expect(row.getByText("Inactive in the workspace")).toBeVisible();
    await expectAccessible(page);
    await row.getByRole("button", { name: /Revoke/ }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Revoke" }).click();
    await expect(row).toHaveCount(0);
  } finally {
    await request.post(leaver, { data: { user: "frank", as: "active" } });
  }
});

test("an administrator opens an access review, and US01's controller keeps a colleague's role, never their own", async ({
  page,
}) => {
  await introduce(page, "alice"); // so the directory knows alice's name
  await signIn(page, "dave"); // a platform administrator, and US01's controller
  await page.goto("/admin/access-reviews");
  await expect(page.getByRole("heading", { level: 1, name: "Access reviews" })).toBeVisible();
  // the list first: whether a review is open already decides whether there is a button to open one
  await expect(page.getByRole("table", { name: "Access reviews" }).or(page.getByText("No access review yet."))).toBeVisible();
  const open = page.getByRole("button", { name: "Open a review" });
  if (await open.isVisible()) {
    await open.click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("checkbox", { name: "Global roles" }).uncheck({ force: true });
    for (const other of await dialog.getByRole("checkbox").all()) {
      if ((await other.getAttribute("id")) !== "scope-US01") await other.uncheck({ force: true });
    }
    await dialog.getByLabel("Due on").fill("2026-12-31");
    await expectAccessible(page);
    await dialog.getByRole("button", { name: "Open a review" }).click();
    await expect(dialog).toBeHidden();
  }
  await page.getByRole("row", { name: /Open/ }).getByRole("link").first().click();
  await expect(page.getByRole("heading", { level: 1, name: /Access review of/ })).toBeVisible();
  const mine = page.getByRole("row").filter({ hasText: "1004" }).filter({ hasText: "controller" });
  await expect(mine.getByRole("button", { name: /Keep/ })).toHaveCount(0); // nobody reviews their own access
  const alices = page.getByRole("row").filter({ hasText: "1001" }).filter({ hasText: "journal_preparer" });
  await alices.getByRole("button", { name: /Keep/ }).click();
  await expect(alices.getByText("Keep", { exact: true })).toBeVisible();
  await expectAccessible(page);
});

test("an approver delegates next year's approvals and ends the delegation", async ({ page }) => {
  await introduce(page, "alice"); // so the directory knows alice's name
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
  await navigate(page, "Administration", "Audit log");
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
  await workIn(page, "US01");
  await page.goto("/runs");
  await expect(page.getByRole("heading", { level: 1, name: "Journaling and posting runs" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Start a journaling run" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("tab", { name: "Posting" }).click();
  await expect(page.getByRole("button", { name: "Start a posting run" })).toBeVisible();
  await expectAccessible(page);
});
