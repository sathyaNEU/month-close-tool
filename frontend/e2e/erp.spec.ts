// Stage 16c-3: the ERP on screen. A journal the stand-in ERP rejected after the GL took it is corrected from its page,
// which makes a reversal and a copy, both drafts. And an extract of US01's posted journals, an entity without a
// connector, is made and downloaded from the ERP file extracts page. Each test sets up what it needs through the API:
// EU01's journal roles are granted by dave and revoked after. Not @smoke: both wait for posting runs and the
// scheduler, so they run in one browser.
import type { APIRequestContext } from "@playwright/test";

import { apiAs, expect, expectAccessible, journal, navigate, signIn, test, unique, workIn } from "./kit";

const EU = "EU01";
const SEPTEMBER = "2026-09"; // EU01's period the stack test books in too
const DECEMBER = "2026-12"; // the browser tests' US01 period (kit.journal)
const GRANTS = [
  ["1001", "journal_preparer"],
  ["1003", "journal_approver_l1"],
  ["1005", "journal_approver_l2"],
  ["1002", "controller"],
] as const;
const key = () => ({ "Idempotency-Key": crypto.randomUUID() });

interface Shown {
  journal_id: string;
  etag: string;
  status: string;
  current_level: number | null;
}

/** EU01's journal roles for the test, granted by dave: alice prepares, carol and erin approve, bob posts. */
async function granted(request: APIRequestContext): Promise<string[]> {
  const dave = await apiAs(request, "dave");
  const made: string[] = [];
  for (const [user_id, role] of GRANTS) {
    const r = await dave.post("/api/v1/role-assignments", { headers: key(), data: { user_id, role, scope: EU } });
    expect([201, 409], await r.text()).toContain(r.status()); // 409: the stack test's, or a run cut short
    if (r.status() === 201) made.push(((await r.json()) as { assignment_id: string }).assignment_id);
  }
  return made;
}

async function revoked(request: APIRequestContext, made: string[]): Promise<void> {
  const dave = await apiAs(request, "dave");
  for (const id of made) await dave.post(`/api/v1/role-assignments/${id}:revoke`, { headers: key() });
}

async function statusOf(request: APIRequestContext, journalId: string): Promise<string> {
  const alice = await apiAs(request, "alice");
  return ((await (await alice.get(`/api/v1/journals/${journalId}`)).json()) as Shown).status;
}

/** An EU01 journal above the stand-in ERP's limit of 30,000.00: approved, posted by bob's run, and then rejected by
 * the ERP when the app sends it. */
async function aRejectedJournal(request: APIRequestContext): Promise<string> {
  const bob = await apiAs(request, "bob");
  if ((await bob.get(`/api/v1/periods/${EU}/${SEPTEMBER}`)).status() === 404) {
    const opened = await bob.post("/api/v1/periods", { headers: key(), data: { entity_id: EU, period: SEPTEMBER } });
    expect(opened.status(), await opened.text()).toBe(201);
  }
  const alice = await apiAs(request, "alice");
  const created = await alice.post("/api/v1/journals", {
    headers: key(),
    data: {
      entity_id: EU,
      template_id: "sample_standard_journal",
      accounting_date: `${SEPTEMBER}-16`,
      description: unique("Freight settlement above the ERP's limit"),
      lines: [
        { account: "5020", side: "DR", amount_minor: 3_200_000 },
        { account: "2410", side: "CR", amount_minor: 3_200_000 },
      ],
    },
  });
  expect(created.status(), await created.text()).toBe(201);
  let j = (await created.json()) as Shown;
  const submitted = await alice.post(`/api/v1/journals/${j.journal_id}:submit`, {
    headers: { ...key(), "If-Match": j.etag },
  });
  expect(submitted.status(), await submitted.text()).toBe(200);
  j = (await submitted.json()) as Shown;
  while (j.status === "pending_approval") {
    const approver = await apiAs(request, j.current_level === 1 ? "carol" : "erin");
    const approved = await approver.post(`/api/v1/journals/${j.journal_id}:approve`, {
      headers: { ...key(), "If-Match": j.etag },
    });
    expect(approved.status(), await approved.text()).toBe(200);
    j = (await approved.json()) as Shown;
  }
  const poster = await apiAs(request, "bob");
  const run = await poster.post("/api/v1/posting/runs", { headers: key(), data: { entity_id: EU } });
  expect(run.status(), await run.text()).toBe(202);
  await expect
    .poll(async () => statusOf(request, j.journal_id), { timeout: 240_000, intervals: [2_000] })
    .toBe("erp_rejected");
  return j.journal_id;
}

test("a journal the ERP rejected is corrected from its page", async ({ page, request }) => {
  test.setTimeout(360_000); // a posting run on the stack, then the scheduler's send
  const made = await granted(request);
  try {
    const journalId = await aRejectedJournal(request);
    await signIn(page, "alice");
    await page.goto(`/journals/${journalId}`);
    const rejected = page.getByRole("alert").filter({ hasText: "Rejected by the ERP" });
    await expect(rejected).toBeVisible();
    await expect(rejected).toContainText("above the ERP's limit");
    await expect(page.getByRole("heading", { name: "The ERP" })).toBeVisible();
    await expectAccessible(page);

    await rejected.getByRole("button", { name: "Correct it" }).click();
    await expect(rejected.getByText(/^A reversal and a copy were made as drafts/)).toBeVisible();
    await expectAccessible(page);
    await rejected.getByRole("link", { name: /^Open the copy/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: /^Journal EU01-\d+$/ })).toBeVisible();
    await expect(page.getByText(/^Copy of EU01-\d+: Freight settlement/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Submit for approval" })).toBeVisible(); // a draft to fix and submit
    await expectAccessible(page);
  } finally {
    await revoked(request, made);
  }
});

test("an extract of an entity's posted journals is made and downloaded", async ({ page, request }) => {
  test.setTimeout(300_000); // a posting run on the stack
  const posted = await journal(request, unique("Carrier accrual for the ERP's file"), 12_345, {
    submit: true,
    date: `${DECEMBER}-15`,
  });
  const dave = await apiAs(request, "dave");
  const approved = await dave.post(`/api/v1/journals/${posted.journal_id}:approve`, {
    headers: { ...key(), "If-Match": posted.etag },
  });
  expect(approved.status(), await approved.text()).toBe(200);
  const run = await dave.post("/api/v1/posting/runs", { headers: key(), data: { entity_id: "US01" } });
  expect(run.status(), await run.text()).toBe(202);
  await expect
    .poll(async () => statusOf(request, posted.journal_id), { timeout: 240_000, intervals: [2_000] })
    .toBe("posted");

  await signIn(page, "dave");
  await page.goto("/");
  await workIn(page, "US01", DECEMBER);
  await navigate(page, "Reporting", "ERP file extracts");
  await expect(page.getByRole("heading", { level: 1, name: "ERP file extracts" })).toBeVisible();
  await expect(page.getByText(/^Waiting for an extract: \d+ posted journals/)).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Make an extract" }).click();
  const made = page.getByRole("alert").filter({ hasText: "Extract made" });
  await expect(made).toBeVisible();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    made.getByRole("link", { name: /^Download the extract made/ }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/^journal-extract-US01-2026-12-[0-9a-f]{8}\.zip$/);
  expect(await download.failure()).toBeNull(); // the app's tests hold its files and manifest to the record
  await expect(page.getByRole("table", { name: "Extracts" }).getByRole("link", { name: /^Download/ }).first()).toBeVisible();
  await expectAccessible(page);

  await signIn(page, "alice");
  await page.goto(`/journals/${posted.journal_id}`);
  await expect(page.getByText("Sent in a file extract")).toBeVisible(); // the journal says so
});
