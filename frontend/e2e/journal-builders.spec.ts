// Stage 16a: a journal template built on screen, with a header column; the approval matrix's next version built on
// screen too, with a routing rule on that column for that template only (so no other test's journals route
// differently); each through maker-checker by two people. And configuration exported to a file, then checked against
// this install by an import's dry run: nothing in it differs, and a file that isn't a bundle is refused.
import type { Page } from "@playwright/test";

import { expect, expectAccessible, signIn, test, textFile, unique } from "./kit";

/** The draft on its configuration page, submitted by its author, approved and activated by dave. */
async function throughMakerChecker(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByText("Submitted. Someone else approves it.")).toBeVisible();
  const url = page.url();
  await signIn(page, "dave");
  await page.goto(url);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Approved. It is activated next.")).toBeVisible();
  await page.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText("Active. The version it replaces is retired.")).toBeVisible();
}

test("a template and an approval matrix rule built on screen, each through maker-checker", async ({ page }) => {
  test.setTimeout(240_000);
  const id = unique("ui_tpl").replace(/[^a-z0-9_]/g, "_").toLowerCase();

  // alice builds a template with a department in its header
  await signIn(page, "alice");
  await page.goto("/admin/configurations/journal-templates/new");
  await expect(page.getByRole("heading", { level: 1, name: "New journal template" })).toBeVisible();
  await page.getByRole("textbox", { name: "Template id" }).fill(id);
  await page.getByRole("textbox", { name: "Name", exact: true }).fill(`Browser test ${id}`);
  await page.getByRole("button", { name: "Add a header column" }).click();
  const column = page.getByRole("region", { name: /^Column 1:/ });
  await column.getByRole("textbox", { name: "Column id" }).fill("Department"); // not an id the contract takes
  await expect(column.getByText("Lower-case letters, digits and underscores, starting with a letter: 41 characters at most.")).toBeVisible();
  await column.getByRole("textbox", { name: "Column id" }).fill("department");
  await column.getByRole("textbox", { name: "Label" }).fill("Department");
  const values = column.getByRole("combobox", { name: "Allowed values" });
  await values.fill("it");
  await values.press("Enter");
  await values.fill("finance");
  await values.press("Enter");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save as a draft" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `Journal templates: ${id}` })).toBeVisible();
  await throughMakerChecker(page);

  // alice starts the matrix's next version and adds a rule: three levels for that template's IT journals
  await signIn(page, "alice");
  await page.goto("/admin/configurations?kind=approval-matrices");
  const matrices = page.getByRole("table").getByRole("link");
  await expect(matrices.first()).toBeVisible(); // the end-to-end suite activates the sample matrix before this runs
  await matrices.first().click();
  await page.getByRole("button", { name: "Start the next version" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^Next version of / })).toBeVisible();
  await page.getByRole("button", { name: "Add a rule" }).click();
  const rule = page.getByRole("region", { name: /^Rule \d+:/ }).last();
  const ruleId = `ui_dept_${id.slice(-6)}`;
  await rule.getByRole("textbox", { name: "Rule id" }).fill(ruleId);
  const templates = rule.getByRole("combobox", { name: "Templates" });
  await templates.fill(id);
  await templates.press("Enter");
  await rule.getByRole("radiogroup", { name: "Levels at least" }).getByText("3", { exact: true }).click();
  await rule.getByRole("button", { name: "Add a header condition" }).click();
  await rule.getByRole("textbox", { name: "Header column 1" }).fill("department");
  const it = rule.getByRole("combobox", { name: "Its values 1" });
  await it.fill("it");
  await it.press("Enter");
  await expectAccessible(page);
  await page.getByRole("tab", { name: "JSON" }).click(); // the forms' specification, as it will be saved
  await expect(page.getByRole("textbox", { name: "The specification as JSON" })).toHaveValue(new RegExp(`"rule_id": "${ruleId}"`));
  await page.getByRole("tab", { name: "Forms" }).click();
  await page.getByRole("button", { name: "Save as a draft" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^Approval matrices: / })).toBeVisible();
  await throughMakerChecker(page);
});

test("configuration exported to a file, and an import of it checked against this install", async ({ page }, testInfo) => {
  await signIn(page, "alice");
  await page.goto("/admin/configurations");
  await page.getByRole("link", { name: "Export or import" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Move configuration" })).toBeVisible();
  await expectAccessible(page);
  const kinds = page.getByRole("group", { name: "Kinds" });
  for (const box of await kinds.getByRole("checkbox").all()) await box.uncheck();
  await kinds.getByRole("checkbox", { name: "Journal templates" }).check();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download the bundle" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^closewise-configuration-\d{4}-\d{2}-\d{2}\.json$/);
  const saved = testInfo.outputPath("templates.json");
  await download.saveAs(saved);
  const notice = page.getByText(/^Exported \d+ versions\.$/);
  await expect(notice).toBeVisible();
  const exported = Number(/\d+/.exec((await notice.textContent()) ?? "")?.[0]);

  // The same file back: checked first, every item a journal template, and nothing in it differs from what is here
  await page.getByLabel("Choose a bundle (.json)").setInputFiles(saved);
  const outcomes = page.getByRole("table", { name: "What importing templates.json would make here" });
  await expect(outcomes).toBeVisible();
  const items = outcomes.getByRole("row").filter({ hasNot: page.getByRole("columnheader") });
  await expect(items).toHaveCount(exported);
  await expect(items.filter({ hasText: "Journal templates" })).toHaveCount(exported);
  await expect(page.getByText("Nothing in the bundle differs from what is here.")).toBeVisible();
  await expectAccessible(page);
  await page.getByLabel("Choose a bundle (.json)").setInputFiles(textFile("notes.json", '{"hello": 1}', "application/json"));
  await expect(page.getByText("This file isn't a configuration bundle.")).toBeVisible();
});
