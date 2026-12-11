// A daily reconciliation in the browser (Stage 17d-3): a daily bank profile of its own, on an account no other profile
// reconciles, added to the active profile set through the API (alice proposes it, dave approves and activates it, as
// the stack tests do); December's reconciliation of it generated with a day for each business day of US01's calendar;
// its GL balances read; and the first open day explained on screen with the statement's balance for it.
import type { APIRequestContext } from "@playwright/test";

import { apiAs, expect, expectAccessible, signIn, test } from "./kit";

const PERIOD = "2026-12";
const PROFILE = "e2e_daily_bank";
const PROFILES = "/api/v1/reconciliation-profiles";
const key = () => ({ "Idempotency-Key": crypto.randomUUID() });
const DAILY = {
  profile_id: PROFILE,
  name: "Buyer deposits to the escrow account's daily statement",
  account: "2020",
  entities: ["US01"],
  frequency: "daily",
  template: "bank",
  risk: "medium",
  preparer: "1001",
  reviewer: "1004",
};

interface Version {
  config_id: string;
  version: number;
  status: string;
  effective_from: string;
  etag: string;
  spec: { profiles: { profile_id: string }[] };
}

/** The active profile set with the daily profile in it, as its next version if it isn't yet. */
async function dailyActive(request: APIRequestContext): Promise<void> {
  const alice = await apiAs(request, "alice");
  let active: Version | undefined;
  const sets = (await (await alice.get(PROFILES)).json()) as { items: { config_id: string }[] };
  for (const set of sets.items) {
    const versions = (await (await alice.get(`${PROFILES}/${set.config_id}/versions`)).json()) as { items: Version[] };
    const found = versions.items.find((v) => v.status === "active");
    if (found !== undefined) {
      active = (await (await alice.get(`${PROFILES}/${found.config_id}/versions/${String(found.version)}`)).json()) as Version;
    }
  }
  expect(active, "the browser suite's sample data activates a profile set").toBeDefined();
  if (active === undefined || active.spec.profiles.some((p) => p.profile_id === PROFILE)) return;
  const starts = new Date(`${active.effective_from}T00:00:00Z`);
  starts.setUTCDate(starts.getUTCDate() + 1); // a later version starts later
  const spec = { ...active.spec, profiles: [...active.spec.profiles, DAILY] };
  const made = await alice.post(PROFILES, {
    headers: key(),
    data: { effective_from: starts.toISOString().slice(0, 10), spec },
  });
  expect(made.status(), await made.text()).toBe(201);
  let v = (await made.json()) as Version;
  for (const [verb, who] of [["submit", "alice"], ["approve", "dave"], ["activate", "dave"]] as const) {
    const as = await apiAs(request, who);
    const r = await as.post(`${PROFILES}/${v.config_id}/versions/${String(v.version)}:${verb}`, {
      headers: { ...key(), "If-Match": v.etag },
    });
    expect(r.status(), await r.text()).toBe(200);
    v = (await r.json()) as Version;
  }
}

/** December's daily reconciliation generated, if an earlier generation left it out. */
async function dailyGenerated(request: APIRequestContext): Promise<void> {
  const dave = await apiAs(request, "dave");
  if ((await dave.get(`/api/v1/reconciliations/US01/${PERIOD}/${PROFILE}`)).status() === 404) {
    const made = await dave.post("/api/v1/reconciliations", { headers: key(), data: { entity_id: "US01", period: PERIOD } });
    expect([201, 409], await made.text()).toContain(made.status());
  }
}

test("a daily reconciliation's day is explained by its preparer with the statement's balance", async ({
  page,
  request,
}) => {
  test.setTimeout(240_000);
  await dailyActive(request);
  await dailyGenerated(request);
  await signIn(page, "alice");
  await page.goto(`/reconciliations/US01/${PERIOD}/${PROFILE}`);
  await expect(page.getByRole("heading", { level: 1, name: /^2020 Buyer deposits/ })).toBeVisible();
  await page.getByRole("button", { name: "Refresh the GL balance" }).click();
  await expect(page.getByText("The GL balance was read again.")).toBeVisible({ timeout: 90_000 });
  const days = page.getByRole("table", { name: "Business days" });
  await expect(days).toBeVisible();
  const summary = page.getByRole("status").filter({ hasText: /days done/ });
  const before = /(\d+) of (\d+) days done/.exec(await summary.innerText());
  expect(before).not.toBeNull();
  const [done, total] = [Number(before?.[1]), Number(before?.[2])];
  expect(total).toBeGreaterThanOrEqual(20); // December's business days on US_FED
  await expect(page.getByRole("button", { name: "Mark prepared" })).toHaveCount(0); // the month waits for its days
  await days.getByRole("button", { name: /^Explain / }).first().click();
  const dialog = page.getByRole("dialog", { name: /^Explain / });
  await dialog.getByLabel("The statement's closing balance for the day (USD)").fill("0.00");
  await dialog.getByLabel("Why the day stands as it does").fill("The escrow account's statement for the day.");
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Save the explanation" }).click();
  await expect(dialog).toBeHidden();
  await expect(summary).toContainText(`${String(done + 1)} of ${String(total)} days done`);
  await expect(days.getByText("Explained").first()).toBeVisible();
  await expectAccessible(page);
});
