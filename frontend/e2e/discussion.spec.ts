// Stage 16d-1: a journal's comments and links on screen. Its preparer adds a link to the draft, which opens in a new
// tab without the app as its referrer, and a comment; an approver, who may read it, answers with one of their own.
import { expect, expectAccessible, journal, signIn, test, unique } from "./kit";

test("@smoke a link and comments added on a journal's page", async ({ page, request }) => {
  const draft = await journal(request, unique("Carrier invoice with its contract linked"), 45_600);
  await signIn(page, "alice");
  await page.goto(`/journals/${draft.journal_id}`);
  await page.getByRole("textbox", { name: "Address" }).fill("https://contracts.example/carrier-2026");
  await page.getByRole("textbox", { name: "What it is" }).fill("Carrier contract 2026");
  await page.getByRole("button", { name: "Add link" }).click();
  const opened = page.getByRole("link", { name: "Carrier contract 2026 (opens in a new tab)" });
  await expect(opened).toBeVisible();
  await expect(opened).toHaveAttribute("href", "https://contracts.example/carrier-2026");
  await expect(opened).toHaveAttribute("target", "_blank");
  await expect(opened).toHaveAttribute("rel", "noopener noreferrer");

  const asked = unique("Which rate card applies?");
  await page.getByRole("textbox", { name: "Add a comment" }).fill(asked);
  await page.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(page.getByText(asked)).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Add a comment" })).toHaveValue("");
  await expectAccessible(page);

  await signIn(page, "dave"); // an approver in US01: he may read it, so he may comment on it
  await page.goto(`/journals/${draft.journal_id}`);
  await expect(page.getByText(asked)).toBeVisible();
  await expect(page.getByRole("button", { name: "Add link" })).toHaveCount(0); // links are its preparer's
  const answered = unique("The 2026 card, attached to the contract.");
  await page.getByRole("textbox", { name: "Add a comment" }).fill(answered);
  await page.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(page.getByText(answered)).toBeVisible();
  await expectAccessible(page);
});
