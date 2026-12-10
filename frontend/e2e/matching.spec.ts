// Transaction Matching (Stage 15c): the match set library, a match set's rules in words, a run started from its page
// and settled by the stand-in job, its results (Stage 15b), the data sources and the runs; and a match set built on
// screen, through maker-checker by two people, then run. The sample step activates the bank template's data sources
// and match set (tools/ui_sample_data.py); the lake holds the generator's tiny data on the gate's stack.
// Stage 15b-2: people's commands on a match set's results, each applied by the next run and read back: suggestions
// confirmed and rejected, a match by hand that leaves a difference and a group unmatched, both approved by a second
// person on the approvals page.
import type { APIRequestContext, Locator, Page } from "@playwright/test";

import { apiAs, choose, expect, expectAccessible, navigate, signIn, test, unique, workIn } from "./kit";

const SET = "Template 3: Stripe payouts to bai2 bank credits (US01)";
const TEMPLATE = "t3_stripe_bank_bai2_us01";

test("a match preparer reads a match set's rules in words and runs it", async ({ page }) => {
  test.setTimeout(300_000); // the run is a job on the stack: a Spark session starts for it
  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await navigate(page, "Transaction Matching", "Match sets");
  await expect(page.getByRole("heading", { level: 1, name: "Match sets" })).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("link", { name: SET }).click();
  await expect(page.getByRole("heading", { level: 1, name: SET })).toBeVisible();
  await expect(page.getByRole("heading", { level: 3, name: "1. Payout credited on time" })).toBeVisible();
  await expect(page.getByText("Both sides are in the same currency").first()).toBeVisible();
  await expect(
    page.getByText("b.value_date is from 1 business day before to 2 business days after a.value_date on the US_FED calendar"),
  ).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Run now" }).click();
  const newest = page.getByRole("region", { name: "Runs in US01" }).getByRole("row").nth(1); // newest first
  await expect(newest).toContainText("Running", { timeout: 30_000 });
  await expect(newest).toContainText("Succeeded", { timeout: 240_000 }); // the page refreshes while it runs
  await expectAccessible(page);

  // Stage 15b: the run's results through the read path: its matches, a group's members, and an item's moves.
  const results = page.getByRole("region", { name: "Results in US01" });
  await results.getByRole("tab", { name: "Matches" }).click();
  const matches = page.getByRole("table", { name: "Matches" });
  await expect(matches.getByRole("row").nth(1)).toBeVisible({ timeout: 30_000 });
  await expectAccessible(page);
  await matches.getByRole("row").nth(1).getByRole("link").first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Match group" })).toBeVisible();
  const members = page.getByRole("table", { name: "Its items" });
  await expect(members.getByRole("row").nth(2)).toBeVisible(); // a match holds two items or more
  await expectAccessible(page);
  await members.getByRole("row").nth(1).getByRole("link").click();
  await expect(page.getByRole("table", { name: "What the runs did with it" })).toContainText("Matched by a rule");
  await expectAccessible(page);

  await navigate(page, "Transaction Matching", "Data sources");
  await page.getByRole("link", { name: "bank_bai2" }).click();
  await expect(page.getByRole("table", { name: "Mapping" }).getByRole("row").filter({ hasText: "amount_minor" })).toHaveCount(1);
  await expectAccessible(page);

  await navigate(page, "Transaction Matching", "Matching runs");
  await expect(page.getByRole("region", { name: "Matching runs" }).getByRole("row").nth(1)).toContainText("Succeeded");
  await expectAccessible(page);
});

/** The active version's specification of a configuration, read through the API. */
async function activeSpec(request: APIRequestContext, resource: string, id: string): Promise<Record<string, unknown>> {
  const versions = (await (await request.get(`/api/v1/${resource}/${id}/versions`)).json()) as {
    items: { version: number; status: string }[];
  };
  const active = versions.items.find((v) => v.status === "active");
  expect(active).toBeDefined();
  const found = (await (await request.get(`/api/v1/${resource}/${id}/versions/${String(active?.version)}`)).json()) as {
    spec: Record<string, unknown>;
  };
  return found.spec;
}

/** A second person approves and activates the version at ``url``: the author can do neither. */
async function approveAndActivate(page: Page, url: string): Promise<void> {
  await signIn(page, "dave");
  await page.goto(url);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("Approved. It is activated next.")).toBeVisible();
  await page.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText("Active. The version it replaces is retired.")).toBeVisible();
}

/** Retire the active version at ``url``, so the library reads as it did before the test. */
async function retire(page: Page, url: string): Promise<void> {
  await signIn(page, "dave");
  await page.goto(url);
  await page.getByRole("button", { name: "Retire" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Retire" }).click();
  await expect(page.getByText("Retired.", { exact: true })).toBeVisible();
}

test("a data source and a match set built on screen, approved and activated by a second person, and run", async ({
  page,
  request,
}) => {
  test.setTimeout(480_000); // the run is a job on the stack
  await apiAs(request, "alice");
  const bank = await activeSpec(request, "data-sources", "bank_bai2");
  const template = await activeSpec(request, "match-sets", TEMPLATE);
  const source = unique("e2e_src").replace(/[^a-z0-9_]/g, "_").toLowerCase();
  const id = unique("e2e_set").replace(/[^a-z0-9_]/g, "_").toLowerCase();
  const name = `Browser test ${id}`;

  // The author builds a data source: the bank's statement lines under another name, described on the form.
  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await navigate(page, "Transaction Matching", "Data sources");
  await page.getByRole("link", { name: "New data source" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "New data source" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("tab", { name: "JSON" }).click();
  await page.getByRole("textbox", { name: "The specification as JSON" }).fill(JSON.stringify({ ...bank, source_id: source }, null, 2));
  await page.getByRole("button", { name: "Use this JSON in the forms" }).click();
  await expect(page.getByRole("table", { name: "Mapping" }).getByRole("textbox", { name: "amount_minor from" })).not.toHaveValue("");
  await page.getByRole("textbox", { name: "Description" }).fill(`Browser test ${source}`);
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save as a draft" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `Data sources: ${source}` })).toBeVisible();
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByText("Submitted. Someone else approves it.")).toBeVisible();
  const sourceUrl = page.url();
  await approveAndActivate(page, sourceUrl);

  // The author builds a match set. Saved half built, it comes back with what the server found, each where it is.
  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await navigate(page, "Transaction Matching", "Match sets");
  await page.getByRole("button", { name: "New match set" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "New match set" })).toBeVisible();
  await expectAccessible(page);
  const general = page.getByRole("region", { name: "General" });
  await general.getByRole("textbox", { name: "Id" }).fill(id);
  await general.getByRole("textbox", { name: "Name" }).fill(name);
  await page.getByRole("button", { name: "Save as a draft" }).click();
  const problems = page.getByRole("alert").filter({ hasText: "Problems found" });
  await expect(problems).toBeVisible();
  await expect(problems.getByRole("listitem").filter({ hasText: /^Source 1, source id: / })).toHaveCount(1);
  await expectAccessible(page);

  // The template's specification, given on the JSON tab, fills the forms; side b reads the new data source.
  await page.getByRole("tab", { name: "JSON" }).click();
  await page
    .getByRole("textbox", { name: "The specification as JSON" })
    .fill(JSON.stringify({ ...template, match_set_id: id, name }, null, 2));
  await page.getByRole("button", { name: "Use this JSON in the forms" }).click();
  const rules = page.getByRole("region", { name: "Pass rules, in the order they run" });
  const first = rules.getByRole("region", { name: "1. Payout credited on time" });
  await expect(first).toBeVisible();
  await expect(first.getByText("Both sides are in the same currency")).toBeVisible(); // each condition in words
  await choose(page.getByRole("combobox", { name: "Data source for side b" }), source);

  // An expression that doesn't read holds saving up until it does.
  const scope = page.getByRole("textbox", { name: "Which items of side b" });
  const kept = await scope.inputValue();
  await scope.fill("and(");
  await expect(page.getByText("One expression doesn't read yet: saving waits for it.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save as a draft" })).toBeDisabled();
  await scope.fill(kept);
  await expect(page.getByRole("button", { name: "Save as a draft" })).toBeEnabled();
  await first.getByRole("textbox", { name: "Name" }).fill("Payout credited on time, built on screen");
  await expect(rules.getByRole("region", { name: "1. Payout credited on time, built on screen" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save as a draft" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `Match sets: ${id}` })).toBeVisible();
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByText("Submitted. Someone else approves it.")).toBeVisible();
  const setUrl = page.url();
  await approveAndActivate(page, setUrl);

  // A match preparer runs it; the run's totals show.
  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await page.goto(`/matching/sets/${id}`);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
  await expect(page.getByRole("heading", { level: 3, name: "1. Payout credited on time, built on screen" })).toBeVisible();
  await expect(page.getByRole("link", { name: source, exact: true })).toBeVisible(); // side b's source
  await expect(page.getByRole("link", { name: "Start the next version" })).toBeVisible(); // to the builder
  await page.getByRole("button", { name: "Run now" }).click();
  const newest = page.getByRole("region", { name: "Runs in US01" }).getByRole("row").nth(1);
  await expect(newest).toContainText("Running", { timeout: 30_000 });
  await expect(newest).toContainText("Succeeded", { timeout: 300_000 });
  await expect(newest.getByRole("cell").nth(3)).toHaveText(/^[1-9]\d*$/); // items read: status, asked, by, items
  await expectAccessible(page);

  await retire(page, setUrl);
  await retire(page, sourceUrl);
});

interface Version {
  config_id: string;
  version: number;
  etag: string;
  status: string;
}

/** A configuration made by alice and approved and activated by dave, through the API. */
async function activated(request: APIRequestContext, resource: string, spec: Record<string, unknown>): Promise<void> {
  await apiAs(request, "alice");
  const made = await request.post(`/api/v1/${resource}`, {
    headers: { "Idempotency-Key": crypto.randomUUID() },
    data: { effective_from: "2026-10-01", spec },
  });
  expect(made.status(), await made.text()).toBe(201);
  let version = (await made.json()) as Version;
  for (const [verb, who] of [["submit", "alice"], ["approve", "dave"], ["activate", "dave"]] as const) {
    await apiAs(request, who);
    const moved = await request.post(`/api/v1/${resource}/${version.config_id}/versions/${String(version.version)}:${verb}`, {
      headers: { "Idempotency-Key": crypto.randomUUID(), "If-Match": version.etag },
    });
    expect(moved.status(), await moved.text()).toBe(200);
    version = (await moved.json()) as Version;
  }
  expect(version.status).toBe("active");
}

/** A run of the match set in US01 by alice, through the API, waited for until it settles. */
async function settledRun(request: APIRequestContext, matchSetId: string): Promise<void> {
  await apiAs(request, "alice");
  const started = await request.post("/api/v1/matching/runs", {
    headers: { "Idempotency-Key": crypto.randomUUID() },
    data: { match_set_id: matchSetId, entity_id: "US01" },
  });
  expect(started.status(), await started.text()).toBe(202);
  const runId = ((await started.json()) as { run_id: string }).run_id;
  await expect
    .poll(async () => ((await (await request.get(`/api/v1/matching/runs/${runId}`)).json()) as { status: string }).status, {
      timeout: 300_000,
      intervals: [2_000],
    })
    .toBe("succeeded");
}

/** Wait until no command of the match set waits for a run, as its Commands tab shows it. */
async function allApplied(page: Page, results: Locator): Promise<void> {
  await results.getByRole("tab", { name: "Commands" }).click();
  await expect(results.getByText("No command is waiting.")).toBeVisible({ timeout: 400_000 }); // it refreshes meanwhile
}

test("people's commands on the results are applied by the next run: confirm, reject, match by hand, unmatch", async ({
  page,
  request,
}) => {
  test.setTimeout(900_000); // five runs of the stand-in job on the stack
  // A copy of the bank template whose first rule suggests its matches, so each pair waits for a person.
  await apiAs(request, "alice");
  const template = await activeSpec(request, "match-sets", TEMPLATE);
  const id = `t3_cmd_${Date.now().toString(36)}`;
  const name = unique("Bank credits by hand");
  const rules = (template.pass_rules as Record<string, unknown>[]).map((r, i) => (i === 0 ? { ...r, outcome: "suggested" } : r));
  await activated(request, "match-sets", {
    ...template,
    match_set_id: id,
    name,
    pass_rules: rules,
    manual_match: { max_difference_minor: 100_000_000, one_currency: true, second_person: "with_difference" },
  });
  await settledRun(request, id);

  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await page.goto(`/matching/sets/${id}`);
  const results = page.getByRole("region", { name: "Results in US01" });
  const suggestions = page.getByRole("table", { name: "Suggestions" });
  await expect(suggestions.getByRole("row")).toHaveCount(4); // the header and three pairs
  await expectAccessible(page);

  // One suggestion confirmed, two rejected, each on its own page (the list changes as the runs apply them); the
  // first starts a run, and the others wait for the next.
  const pages = await suggestions.getByRole("link").evaluateAll((links) => links.map((a) => a.getAttribute("href") ?? ""));
  expect(pages).toHaveLength(3);
  for (const [i, href] of pages.entries()) {
    await page.goto(href);
    await expect(page.getByRole("heading", { level: 1, name: "Match group" })).toBeVisible();
    const verb = i === 0 ? "Confirm" : "Reject";
    await page.getByRole("button", { name: verb }).click();
    const dialog = page.getByRole("dialog", { name: `${verb} this suggestion` });
    if (i === 0) await dialog.getByLabel("Reason code").fill("same_payout");
    else await dialog.getByLabel("Comment").fill("not the same payout");
    await expectAccessible(page);
    await dialog.getByRole("button", { name: "Send" }).click();
    await expect(dialog).toBeHidden();
  }
  await page.goto(`/matching/sets/${id}`);
  await allApplied(page, results);
  await results.getByRole("tab", { name: "Done" }).click();
  await expect(page.getByRole("table", { name: "Done" }).getByRole("row").filter({ hasText: "Applied" })).toHaveCount(3);
  await expectAccessible(page);
  await results.getByRole("tab", { name: "Matches" }).click();
  await expect(page.getByRole("table", { name: "Matches" }).getByRole("row").filter({ hasText: "Confirmed" })).toHaveCount(1);

  // Across by hand: a payout and another pair's bank line, which leaves a difference.
  await results.getByRole("tab", { name: "Held" }).click();
  const held = page.getByRole("table", { name: "Held" });
  await expect(held.getByRole("row")).toHaveCount(5);
  const payout = held.getByRole("row").filter({ hasText: "Side a" }).first();
  const amount = await payout.getByRole("cell").nth(5).textContent();
  const line = held.getByRole("row").filter({ hasText: "Side b" }).filter({ hasNotText: amount ?? "" }).first();
  await payout.getByRole("checkbox").check();
  await line.getByRole("checkbox").check();
  await results.getByRole("button", { name: "Match by hand" }).click();
  const byHand = page.getByRole("dialog", { name: "Match 2 items by hand" });
  await expect(byHand.getByText("A second person approves it first.")).toBeVisible();
  await expectAccessible(page);
  await byHand.getByLabel("Reason code").fill("timing_difference");
  await byHand.getByRole("button", { name: "Send" }).click();
  await expect(byHand).toBeHidden();

  // The confirmed group unmatched: a confirmed group waits for a second person too.
  await results.getByRole("tab", { name: "Matches" }).click();
  await page.getByRole("table", { name: "Matches" }).getByRole("row").filter({ hasText: "Confirmed" }).getByRole("button", { name: "Unmatch" }).click();
  const unmatch = page.getByRole("dialog", { name: "Unmatch this group" });
  await expect(unmatch.getByText("A second person approves it first.")).toBeVisible();
  await unmatch.getByRole("button", { name: "Send" }).click();
  await expect(unmatch).toBeHidden();
  await results.getByRole("tab", { name: "Commands" }).click();
  await expect(page.getByRole("table", { name: "Waiting" }).getByRole("row").filter({ hasText: "Waiting for approval" })).toHaveCount(2);
  await expectAccessible(page);

  // dave approves both on the approvals page; alice could not.
  await signIn(page, "dave");
  await page.goto("/approvals");
  await workIn(page, "US01");
  const waiting = page.getByRole("table", { name: "Matching commands waiting for a second person" });
  await expect(waiting.getByRole("row").filter({ hasText: id })).toHaveCount(2);
  await expectAccessible(page);
  for (let i = 0; i < 2; i += 1) {
    await waiting.getByRole("row").filter({ hasText: id }).first().getByRole("button", { name: "Approve" }).click();
    const approve = page.getByRole("dialog", { name: "Approve this command" });
    await approve.getByLabel("Comment").fill("agreed with treasury");
    await approve.getByRole("button", { name: "Approve" }).click();
    await expect(approve).toBeHidden();
  }
  await expect(waiting.getByRole("row").filter({ hasText: id })).toHaveCount(0);

  // Applied by the next runs and read back: a group matched by hand, and the unmatched pair's items held.
  await signIn(page, "alice");
  await page.goto(`/matching/sets/${id}`);
  await allApplied(page, results);
  await results.getByRole("tab", { name: "Matches" }).click();
  const matches = page.getByRole("table", { name: "Matches" });
  await expect(matches.getByRole("row")).toHaveCount(2); // the header, and the one group left: matched by hand
  await expect(matches.getByRole("row").nth(1)).toContainText("By hand");
  await expect(matches.getByRole("row").nth(1)).toContainText("Confirmed");
  await results.getByRole("tab", { name: "Held" }).click();
  await expect(page.getByRole("table", { name: "Held" }).getByRole("row")).toHaveCount(5); // two left, two unmatched
  await expectAccessible(page);
});
