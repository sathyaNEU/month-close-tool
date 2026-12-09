// Journal batches (Stage 9b): a preparer gathers drafts into a batch and submits them together, and an approver
// approves the batch as one.
import { expect, expectAccessible, journal, signIn, test, unique } from "./kit";

test.describe("journal batches", () => {
  test("a preparer batches two drafts and an approver approves them together", async ({ page, request }) => {
    test.setTimeout(120_000);
    const first = await journal(request, unique("Batched carrier accrual"), 1_500);
    const second = await journal(request, unique("Batched label fees"), 2_500);
    const description = unique("December carrier accruals");

    await signIn(page, "alice");
    await page.goto("/journals");
    await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Batches" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Batches" })).toBeVisible();
    await expectAccessible(page);
    await page.getByRole("button", { name: "New batch" }).click();
    await page.getByLabel("Description").fill(description);
    await expectAccessible(page);
    await page.getByRole("button", { name: "Create batch" }).click();
    await expect(page.getByRole("heading", { level: 1, name: `Batch: ${description}` })).toBeVisible();

    for (const j of [first, second]) {
      await page.getByRole("button", { name: `Add US01-${String(j.number)}`, exact: true }).click();
      await expect(page.getByText("Added to the batch.")).toBeVisible();
      await page.getByRole("button", { name: "Close notification" }).click();
    }
    const members = page.getByRole("table", { name: "Journals in the batch" });
    await expect(members.getByRole("row")).toHaveCount(3); // the header and two journals
    await page.getByRole("button", { name: `Remove US01-${String(second.number)}`, exact: true }).click();
    await expect(members.getByRole("row")).toHaveCount(2);
    await page.getByRole("button", { name: `Add US01-${String(second.number)}`, exact: true }).click();
    await expect(members.getByRole("row")).toHaveCount(3);
    await expectAccessible(page);

    await page.getByRole("button", { name: "Submit the batch" }).click();
    await expect(page.getByText("Submitted for approval, every journal together.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Recall" })).toBeVisible();
    const url = page.url();

    await signIn(page, "dave");
    await page.goto(url);
    await expect(page.getByRole("button", { name: "Approve the batch" })).toBeVisible();
    await expectAccessible(page);
    await page.getByRole("button", { name: "Approve the batch" }).click();
    await expect(page.getByText("Approved.", { exact: true })).toBeVisible();
    await expect(members.getByRole("row").filter({ hasText: "Approved" })).toHaveCount(2);

    await members.getByRole("link", { name: `US01-${String(first.number)}`, exact: true }).click();
    await expect(page.getByRole("link", { name: "Open its batch" })).toBeVisible();
  });

  test("a rejected batch sends every journal back as a draft", async ({ page, request }) => {
    test.setTimeout(120_000);
    const only = await journal(request, unique("Batched and rejected"), 900);
    await signIn(page, "alice");
    await page.goto("/batches");
    await page.getByRole("button", { name: "New batch" }).click();
    await page.getByLabel("Description").fill(unique("To be rejected"));
    await page.getByRole("button", { name: "Create batch" }).click();
    await page.getByRole("button", { name: `Add US01-${String(only.number)}`, exact: true }).click();
    await expect(page.getByRole("table", { name: "Journals in the batch" }).getByRole("row")).toHaveCount(2);
    await page.getByRole("button", { name: "Submit the batch" }).click();
    await expect(page.getByRole("button", { name: "Recall" })).toBeVisible();
    const url = page.url();

    await signIn(page, "dave");
    await page.goto(url);
    await page.getByRole("button", { name: "Reject" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Reason").fill("Split the carrier charges by program.");
    await expectAccessible(page);
    await dialog.getByRole("button", { name: "Reject" }).click();
    await expect(page.getByText("Sent back: every journal is a draft again.")).toBeVisible();
    const members = page.getByRole("table", { name: "Journals in the batch" });
    await expect(members.getByRole("row").filter({ hasText: "Draft" })).toHaveCount(1);
  });
});
