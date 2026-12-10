// Personal data (Stage 11d): the landing data's personal values are tokens. Erin may reveal US01's people; dave is the
// privacy officer, who also erases. The stack's sample data was tokenized with the stack's own key as it landed.
import { choose, expect, expectAccessible, signIn, test, unique } from "./kit";

const TOKEN = /^pii_[0-9a-f]{32}$/;

test("a personal-data viewer finds a seller's tokens by part of the id and reveals one", async ({ page }) => {
  await signIn(page, "erin");
  await page.goto("/admin/personal-data");
  await expect(page.getByRole("heading", { level: 1, name: "Personal data" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Erase people" })).toHaveCount(0); // erasing is the officer's
  await expectAccessible(page);

  const search = page.getByRole("region", { name: "Find tokens by value" });
  await search.getByLabel("Part of a value").fill("SUS01");
  await search.getByLabel("Case").fill(unique("E2E-SEARCH").replace(" ", "-"));
  await search.getByRole("button", { name: "Find" }).click();
  const found = search.getByRole("table", { name: "Find tokens by value" });
  // a search reads the whole vault through the read path: under a gate's load (another worker's Spark job) it has
  // taken more than the default 10 s
  await expect(found.getByRole("row").nth(1)).toBeVisible({ timeout: 60_000 });
  const token = (await found.getByRole("row").nth(1).getByRole("cell").first().textContent()) ?? "";
  expect(token).toMatch(TOKEN);
  const value = (await found.getByRole("row").nth(1).getByRole("cell").nth(2).textContent()) ?? "";
  expect(value).toContain("SUS01"); // the seller's id, or a payout reference that carries it

  const reveal = page.getByRole("region", { name: "Reveal tokens" });
  await reveal.getByLabel("Tokens").fill(`seen in a payout: ${token}`);
  await expect(reveal.getByText("1 tokens found in the text")).toBeVisible();
  await reveal.getByLabel("Case").fill(unique("E2E-REVEAL").replace(" ", "-"));
  await reveal.getByRole("button", { name: "Reveal" }).click();
  const revealed = reveal.getByRole("table", { name: "Reveal tokens" });
  await expect(revealed.getByRole("cell", { name: value, exact: true })).toBeVisible({ timeout: 60_000 });
  await expectAccessible(page);
  await reveal.getByRole("button", { name: "Hide the values" }).click();
  await expect(revealed).toHaveCount(0);
});

test("a privacy officer erases a bank line's text from the vault", async ({ page }) => {
  test.setTimeout(300_000); // the erase job runs on the stack's Spark, and the test waits up to 240 s for it
  await signIn(page, "dave");
  await page.goto("/admin/personal-data");
  const search = page.getByRole("region", { name: "Find tokens by value" });
  await choose(search.getByRole("combobox", { name: "Scope" }), { value: "GLOBAL" });
  await search.getByLabel("Part of a value").fill("FUNDING"); // a payout provider's funding line: of no entity
  await search.getByLabel("Case").fill(unique("E2E-ERASE").replace(" ", "-"));
  await search.getByRole("button", { name: "Find" }).click();
  const found = search.getByRole("table", { name: "Find tokens by value" });
  // a search reads the whole vault through the read path: under a gate's load (another worker's Spark job) it has
  // taken more than the default 10 s
  await expect(found.getByRole("row").nth(1)).toBeVisible({ timeout: 60_000 });
  const token = (await found.getByRole("row").nth(1).getByRole("cell").first().textContent()) ?? "";
  expect(token).toMatch(TOKEN);

  const erasures = page.getByRole("region", { name: "Erasures" });
  await erasures.getByRole("button", { name: "Erase people" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Tokens").fill(token);
  await dialog.getByLabel("Case").fill(unique("E2E-ERASE").replace(" ", "-"));
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Erase" }).click();
  await expect(dialog).toBeHidden();
  const row = erasures.getByRole("row").nth(1);
  await expect(row.getByText(/Running|Erased/)).toBeVisible();
  await expect(row.getByText("Erased")).toBeVisible({ timeout: 240_000 }); // the erase job runs on the stack's Spark

  const reveal = page.getByRole("region", { name: "Reveal tokens" });
  await choose(reveal.getByRole("combobox", { name: "Scope" }), { value: "GLOBAL" });
  await reveal.getByLabel("Tokens").fill(token);
  await reveal.getByLabel("Case").fill(unique("E2E-ERASE").replace(" ", "-"));
  await reveal.getByRole("button", { name: "Reveal" }).click();
  await expect(reveal.getByText(/Not revealed in GLOBAL/)).toBeVisible({ timeout: 60_000 }); // the token stays; its value is gone
});
