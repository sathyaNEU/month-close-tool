// The tie-outs (Stage 9b): the GL against the ERP's trial balance, the ERP's uploads with their problems, and posted
// journals against the Databricks ledger. The test sends its own trial balances, as the ERP's integration client.
import { apiAs, expect, expectAccessible, signIn, test } from "./kit";

const DECEMBER = "2026-12";

test("a controller reads the ERP tie-out, the ERP's uploads and the posting tie-out", async ({ page, request }) => {
  test.setTimeout(180_000); // the GL's balances come through the read path: the first read can take a while
  await apiAs(request, "erp");
  const send = (csv: string) =>
    request.post(`/api/v1/erp/trial-balances?entity_id=US01&period=${DECEMBER}`, {
      headers: { "Content-Type": "text/csv", "Idempotency-Key": crypto.randomUUID() },
      data: csv,
    });
  const accepted = await send("account,balance\n9990,7.00\n9991,-7.00\n"); // accounts only the ERP has
  expect(accepted.status(), await accepted.text()).toBe(201);
  const rejected = await send("account,balance\n9990,7.001\n");
  expect(rejected.status()).toBe(422);
  const version = ((await rejected.json()) as { version: number }).version;

  await signIn(page, "dave");
  await page.goto("/");
  await page.getByRole("combobox", { name: "Entity" }).first().selectOption("US01");
  await page.getByRole("combobox", { name: "Period" }).first().selectOption(DECEMBER);
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Tie-outs" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Tie-outs" })).toBeVisible();

  const erp = page.getByRole("table", { name: "GL against the ERP" });
  await expect(erp.getByRole("row").filter({ hasText: "9990" }).filter({ hasText: "Only in the ERP" })).toHaveCount(1, {
    timeout: 60_000,
  });
  await expect(erp.getByRole("row").filter({ hasText: "9991" })).toContainText("-7.00");
  await expectAccessible(page);

  await page.getByRole("tab", { name: "ERP uploads" }).click();
  const named = new RegExp(`^Version ${String(version)}( |$)`);
  const latest = page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: named }) });
  await expect(latest.getByText("Not accepted")).toBeVisible();
  await expect(latest.getByRole("row").filter({ hasText: "7.001" })).toHaveCount(1);
  await expectAccessible(page);

  await page.getByRole("tab", { name: "Posting" }).click();
  await expect(page.getByRole("table", { name: "Posting" }).or(page.getByText("Nothing has been posted"))).toBeVisible({
    timeout: 60_000,
  });
  await expectAccessible(page);
});

test("a preparer doesn't see the tie-outs", async ({ page }) => {
  await signIn(page, "alice");
  await page.goto("/tie-outs");
  await expect(page.getByText("You can't see US01's tie-outs.", { exact: false })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Tie-outs" })).toHaveCount(0);
});
