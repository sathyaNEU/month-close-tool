// Journal imports (Stage 9b): a file of journals is created all together, or not at all with its problems listed by
// line and column, and every import keeps a record.
import { expect, expectAccessible, signIn, test, textFile, unique } from "./kit";

const HEADER = "journal_key,template_id,accounting_date,description,account,side,amount,line_description";

test.describe("journal imports", () => {
  test("a preparer imports a file of journals, all of them together @smoke", async ({ page }) => {
    const description = unique("Imported carrier accrual");
    const csv = [
      HEADER,
      `J1,sample_standard_journal,2026-12-15,${description},6050,DR,1234.50,December labels`,
      "J1,,,,2430,CR,1234.50,",
      `J2,sample_standard_journal,2026-12-16,${description} again,6050,DR,10.00,`,
      "J2,,,,2430,CR,10.00,",
    ].join("\n");
    await signIn(page, "alice");
    await page.goto("/journals");
    await page.getByRole("button", { name: "Import", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Import journals" })).toBeVisible();
    await page.getByLabel("Choose a file").setInputFiles(textFile("december.csv", csv));
    await expect(page.getByText("december.csv, 1 KB, ready to import.")).toBeVisible();
    await expectAccessible(page);

    await page.getByRole("button", { name: "Import", exact: true }).click();
    await expect(page.getByText("Journals created: 2")).toBeVisible();
    await expectAccessible(page);

    await page.getByRole("link", { name: "See this import's record" }).click();
    await expect(page.getByRole("heading", { name: "Journal import" })).toBeVisible();
    const journals = page.getByRole("table", { name: "Journals created" });
    await expect(journals.getByRole("row").filter({ hasText: description })).toHaveCount(2);
    await expectAccessible(page);

    await journals.getByRole("row").filter({ hasText: `${description} again` }).getByRole("link").click();
    await expect(page.getByText("Imported from a file")).toBeVisible();
    await page.getByRole("link", { name: "See the import" }).click();
    await expect(page.getByRole("heading", { name: "Journal import" })).toBeVisible();
  });

  test("a file with problems creates nothing and says where each one is @smoke", async ({ page }) => {
    const description = unique("Rejected on purpose");
    const csv = [
      HEADER,
      `J1,sample_standard_journal,2026-12-15,${description},6050,DR,10.00,`,
      "J1,,,,2430,CR,9.00,",
      `J2,sample_standard_journal,2026-12-15,${description} too,6050,DR,5.001,`,
      "J2,,,,2430,CR,5.00,",
    ].join("\n");
    await signIn(page, "alice");
    await page.goto("/journals/import");
    await page.getByLabel("Choose a file").setInputFiles(textFile("broken.csv", csv));
    await page.getByRole("button", { name: "Import", exact: true }).click();
    await expect(page.getByText("The file was not imported")).toBeVisible();
    const problems = page.getByRole("table", { name: /Problems found/ });
    await expect(problems.getByRole("row").filter({ hasText: /^\s*2\s*lines/ })).toHaveCount(1); // unbalanced
    await expect(problems.getByRole("row").filter({ hasText: /^\s*4\s*amount/ })).toHaveCount(1); // 5.001
    const rows = await problems.getByRole("row").count();
    await expectAccessible(page);

    await page.getByRole("link", { name: "See this import's record" }).click();
    await expect(page.getByText("Not imported", { exact: true })).toBeVisible();
    await expect(page.getByRole("table", { name: /Problems found/ }).getByRole("row")).toHaveCount(rows);
    await expectAccessible(page);
  });
});
