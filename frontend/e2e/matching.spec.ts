// Transaction Matching (Stage 15c): the match set library, a match set's rules in words, a run started from its page
// and settled by the stand-in job, its results (Stage 15b), the data sources and the runs; and a match set built on
// screen, through maker-checker by two people, then run. The sample step activates the bank template's data sources
// and match set (tools/ui_sample_data.py); the lake holds the generator's tiny data on the gate's stack.
// Stage 15b-2: people's commands on a match set's results, each applied by the next run and read back: suggestions
// confirmed and rejected, a match by hand that leaves a difference and a group unmatched, both approved by a second
// person on the approvals page.
// Stage 15b-3: the items a match set leaves open past its threshold, as exceptions: one taken, looked into, commented
// on and resolved, which the next run leaves as it is; and a hold that must give one of the match set's reasons.
// Stage 15d: suggestions confirmed and rejected in bulk, each batch applied by the next run; then the workspace, both
// sides side by side, a match by hand picked across them with the difference shown, and a view saved and applied.
// Stage 15e-1: a data source of files people upload, laid out in the builder; a file uploaded on its page, its row
// with a problem rejected and offered as CSV, and its good row landed in the lake.
// Stage 15e-3: a reconciliation whose supporting balance is a match set's items open at the period's end, read on its
// page; and items picked in the workspace handed on to another reconciliation as one item and to a draft journal.
import type { APIRequestContext, Locator, Page } from "@playwright/test";

import { apiAs, choose, expect, expectAccessible, navigate, offered, signIn, test, textFile, unique, workIn } from "./kit";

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

  // The sample's own link: the stack's other suites leave copies of the template under its name.
  await page.getByRole("link", { name: SET }).and(page.locator(`[href="/matching/sets/${TEMPLATE}"]`)).click();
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
  await page.getByRole("textbox", { name: "Description", exact: true }).fill(`Browser test ${source}`); // not "description from"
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
  effective_from: string;
}

/** A configuration made by alice and approved and activated by dave, through the API. */
async function activated(
  request: APIRequestContext,
  resource: string,
  spec: Record<string, unknown>,
  effectiveFrom = "2026-10-01",
): Promise<void> {
  await apiAs(request, "alice");
  const made = await request.post(`/api/v1/${resource}`, {
    headers: { "Idempotency-Key": crypto.randomUUID() },
    data: { effective_from: effectiveFrom, spec },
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
async function allApplied(results: Locator): Promise<void> {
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
  await allApplied(results);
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
  await allApplied(results);
  await results.getByRole("tab", { name: "Matches" }).click();
  const matches = page.getByRole("table", { name: "Matches" });
  await expect(matches.getByRole("row")).toHaveCount(2); // the header, and the one group left: matched by hand
  await expect(matches.getByRole("row").nth(1)).toContainText("By hand");
  await expect(matches.getByRole("row").nth(1)).toContainText("Confirmed");
  await results.getByRole("tab", { name: "Held" }).click();
  await expect(page.getByRole("table", { name: "Held" }).getByRole("row")).toHaveCount(5); // two left, two unmatched
  await expectAccessible(page);
});

test("exceptions past the threshold: one taken, looked into, commented on and resolved; a hold gives a reason", async ({
  page,
  request,
}) => {
  test.setTimeout(720_000); // two runs of the stand-in job on the stack
  // A copy of the bank template whose bank side reads no line, so its three payouts stay open: tiny's are months old,
  // past a day's threshold. A hold must give the match set's one reason for it.
  await apiAs(request, "alice");
  const template = await activeSpec(request, "match-sets", TEMPLATE);
  const id = `t3_exc_${Date.now().toString(36)}`;
  const nothing = { fn: "eq", args: [{ col: "b.text_2" }, { lit: "no such line", type: "string" }] };
  const sources = (template.sources as Record<string, unknown>[]).map((s) => (s.role === "b" ? { ...s, scope: nothing } : s));
  await activated(request, "match-sets", {
    ...template,
    match_set_id: id,
    name: unique("Payouts left open"),
    sources,
    reason_codes: [{ code: "chasing_the_bank", label: "Waiting on the bank", kinds: ["hold"] }],
    reason_required: ["hold"],
    exception_after_days: 1,
  });
  await settledRun(request, id);

  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await page.goto(`/matching/sets/${id}`);
  await expect(page.getByText("Waiting on the bank (chasing_the_bank)")).toBeVisible();
  const results = page.getByRole("region", { name: "Results in US01" });
  await results.getByRole("tab", { name: "Exceptions" }).click();
  const exceptions = page.getByRole("table", { name: "Exceptions" });
  await expect(exceptions.getByRole("row")).toHaveCount(4); // the header and the three payouts, the oldest first
  await expectAccessible(page);

  // alice takes the oldest here, then finds it among her own on the Exceptions page and looks into it.
  const oldest = exceptions.getByRole("row").nth(1);
  const reference = ((await oldest.getByRole("link").textContent()) ?? "").trim();
  const itemPage = (await oldest.getByRole("link").getAttribute("href")) ?? "";
  expect(reference).not.toBe("");
  await oldest.getByRole("button", { name: "Take it" }).click();
  await expect(oldest.getByRole("button", { name: "Take it" })).toBeHidden();
  await navigate(page, "Transaction Matching", "Exceptions");
  await expect(page.getByRole("heading", { level: 1, name: "Exceptions" })).toBeVisible();
  const mine = page.getByRole("table", { name: "Yours" }).getByRole("row").filter({ hasText: id });
  await expect(mine).toHaveCount(1);
  await expect(mine).toContainText(reference);
  await mine.getByRole("button", { name: "Look into it" }).click();
  await expect(mine).toContainText("Being looked into");
  await expectAccessible(page);

  // What she found, as a comment on the item's page; then the exception resolved, which leaves her open ones.
  await page.goto(itemPage);
  const comments = page.getByRole("region", { name: "Comments" });
  await comments.getByLabel("Add a comment").fill("Asked Stripe whether the payout was reversed.");
  await comments.getByRole("button", { name: "Add the comment" }).click();
  await expect(comments.getByRole("listitem").filter({ hasText: "Asked Stripe whether the payout was reversed." })).toHaveCount(1);
  await expectAccessible(page);
  await page.goto("/matching/exceptions");
  await mine.getByRole("button", { name: "Resolve" }).click();
  const resolve = page.getByRole("dialog", { name: "Resolve this exception" });
  await expect(resolve.getByRole("button", { name: "Resolve" })).toBeDisabled();
  await resolve.getByLabel("Resolution").fill("A payout Stripe reversed; written off");
  await expectAccessible(page);
  await resolve.getByRole("button", { name: "Resolve" }).click();
  await expect(resolve).toBeHidden();
  await expect(mine).toHaveCount(0);

  // A hold on another payout must give the match set's reason: Send waits for one. The run it starts applies it.
  await page.goto(`/matching/sets/${id}`);
  await results.getByRole("tab", { name: "Open items" }).click();
  const open = page.getByRole("table", { name: "Open items" });
  await expect(open.getByRole("row")).toHaveCount(4);
  await open.getByRole("row").filter({ hasText: "Side a" }).filter({ hasNotText: reference }).first().getByRole("checkbox").check();
  await results.getByRole("button", { name: "Hold" }).click();
  const hold = page.getByRole("dialog", { name: "Hold 1 items" });
  await expect(hold.getByText("This match set asks for a reason for this command.")).toBeVisible();
  await expect(hold.getByRole("button", { name: "Send" })).toBeDisabled();
  await choose(hold.getByRole("combobox", { name: "Reason code" }), "Waiting on the bank");
  await expect(hold.getByRole("button", { name: "Send" })).toBeEnabled();
  await expectAccessible(page);
  await hold.getByRole("button", { name: "Send" }).click();
  await expect(hold).toBeHidden();
  await allApplied(results);
  await results.getByRole("tab", { name: "Held" }).click();
  await expect(page.getByRole("table", { name: "Held" }).getByRole("row")).toHaveCount(2); // the header and the payout

  // That run found the resolved payout still open, and left a person's resolution as it was.
  await results.getByRole("tab", { name: "Exceptions" }).click();
  await results.getByText("Resolved", { exact: true }).click();
  await expect(exceptions.getByRole("row").filter({ hasText: reference })).toContainText("A payout Stripe reversed; written off");
  await expectAccessible(page);
});

test("the workspace: suggestions worked in bulk, a match by hand across both grids, and a view saved and applied", async ({
  page,
  request,
}) => {
  test.setTimeout(900_000); // three runs of the stand-in job on the stack
  // A copy of the bank template whose first rule suggests its matches, so three pairs wait; side b shows its own columns.
  await apiAs(request, "alice");
  const template = await activeSpec(request, "match-sets", TEMPLATE);
  const id = `t3_ws_${Date.now().toString(36)}`;
  const rules = (template.pass_rules as Record<string, unknown>[]).map((r, i) => (i === 0 ? { ...r, outcome: "suggested" } : r));
  await activated(request, "match-sets", {
    ...template,
    match_set_id: id,
    name: unique("Bank credits in the workspace"),
    pass_rules: rules,
    workspace_columns: [{ role: "b", fields: ["value_date", "reference", "description", "amount_minor", "status"] }],
  });
  await settledRun(request, id);

  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await navigate(page, "Transaction Matching", "Match sets");
  // What waits for people: the run's suggested items, two to each of the three pairs.
  await expect(page.getByRole("row").filter({ hasText: id })).toContainText("Suggested items: 6");
  await expectAccessible(page);

  // Two suggestions confirmed together, then the third rejected: each batch is applied by the run it starts.
  await page.goto(`/matching/sets/${id}`);
  const results = page.getByRole("region", { name: "Results in US01" });
  const suggestions = page.getByRole("table", { name: "Suggestions" });
  await expect(suggestions.getByRole("row")).toHaveCount(4); // the header and three pairs
  const boxes = suggestions.getByRole("checkbox", { name: /^Select group / });
  await boxes.nth(0).check();
  await boxes.nth(1).check();
  const picked = results.getByRole("group", { name: "Picked groups" });
  await expect(picked).toContainText("2 picked");
  await picked.getByRole("button", { name: "Confirm" }).click();
  const confirm = page.getByRole("dialog", { name: "Confirm 2 suggestions" });
  await confirm.getByLabel("Comment").fill("the same payouts");
  await expectAccessible(page);
  await confirm.getByRole("button", { name: "Send" }).click();
  await expect(confirm).toBeHidden();
  await allApplied(results);
  await results.getByRole("tab", { name: "Suggestions" }).click();
  await expect(suggestions.getByRole("row")).toHaveCount(2);
  await suggestions.getByRole("checkbox", { name: "Select every group on this page" }).check();
  await picked.getByRole("button", { name: "Reject" }).click();
  const reject = page.getByRole("dialog", { name: "Reject 1 suggestions" });
  await reject.getByRole("button", { name: "Send" }).click();
  await expect(reject).toBeHidden();
  await allApplied(results);
  await results.getByRole("tab", { name: "Matches" }).click();
  await expect(page.getByRole("table", { name: "Matches" }).getByRole("row").filter({ hasText: "Confirmed" })).toHaveCount(2);

  // In the workspace, the rejected pair's items are held, one on each side: picked across the grids, matched by hand.
  await page.getByRole("link", { name: "Open the workspace" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Matching workspace" })).toBeVisible();
  const a = page.getByRole("region", { name: "Side a" });
  const b = page.getByRole("region", { name: "Side b" });
  await expect(b.getByRole("columnheader", { name: "Value date" })).toBeVisible(); // the match set's columns for b
  await expect(a.getByRole("grid", { name: "Side a items" }).getByRole("checkbox")).toHaveCount(1);
  await expect(b.getByRole("grid", { name: "Side b items" }).getByRole("checkbox")).toHaveCount(1);
  await expectAccessible(page);
  await a.getByRole("grid").getByRole("checkbox").check();
  await b.getByRole("grid").getByRole("checkbox").check();
  const picks = page.getByRole("group", { name: "Picked" });
  await expect(picks).toContainText("Side a: 1 picked");
  await expect(picks).toContainText("Side b: 1 picked");
  await expect(page.getByText("Difference")).toBeVisible();
  await page.getByRole("button", { name: "Match by hand" }).click();
  const byHand = page.getByRole("dialog", { name: "Match 2 items by hand" });
  await expectAccessible(page);
  await byHand.getByRole("button", { name: "Send" }).click();
  await expect(byHand).toBeHidden();

  // A view of side b's filters, saved, shared and applied again.
  await b.getByRole("button", { name: "Filters" }).click();
  await b.getByLabel("Reference starts with").fill("STRIPE");
  await b.getByLabel("Reference starts with").press("Enter");
  await expect(b.getByRole("button", { name: "Filters (1)" })).toBeVisible();
  await page.getByRole("button", { name: "Save as a view" }).click();
  const save = page.getByRole("dialog", { name: "Save the workspace as a view" });
  const view = unique("Stripe lines");
  await save.getByLabel("Name").fill(view);
  await save.getByLabel("Share it with everyone who reads this match set's results here").check();
  await save.getByRole("button", { name: "Save the view" }).click();
  await expect(save).toBeHidden();
  await page.getByRole("combobox", { name: "View" }).click();
  await page.getByRole("option", { name: view }).click(); // it is listed; applied again, it opens side b filtered
  await expect(b.getByRole("button", { name: "Filters (1)" })).toBeVisible();
  await expectAccessible(page);

  // The match by hand applied by the run it started: the two items matched, so neither grid lists them now.
  await page.goto(`/matching/sets/${id}`);
  await allApplied(results);
  await results.getByRole("tab", { name: "Matches" }).click();
  await expect(page.getByRole("table", { name: "Matches" }).getByRole("row").filter({ hasText: "By hand" })).toHaveCount(1);
  await expectAccessible(page);
});

test("an upload data source laid out in the builder, and a file uploaded with a rejected row", async ({ page }) => {
  test.setTimeout(480_000); // the rows land through a job on the stack
  const source = unique("e2e_up").replace(/[^a-z0-9_]/g, "_").toLowerCase();
  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await navigate(page, "Transaction Matching", "Data sources");
  await page.getByRole("link", { name: "New data source" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "New data source" })).toBeVisible();

  // Files people upload: the layout starts empty, and a column's name comes from its header.
  await page.getByRole("radiogroup", { name: "Reads from" }).getByText("Files people upload").click();
  const layout = page.getByRole("region", { name: "File layout" });
  await expect(layout).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Table", exact: true })).toHaveCount(0);
  await layout.getByRole("button", { name: "Add a column" }).click();
  await layout.getByRole("textbox", { name: "Header in the file, column 1" }).fill("Settlement ID");
  await expect(layout.getByRole("textbox", { name: "Name, column 1" })).toHaveValue("settlement_id");
  await expectAccessible(page);

  // The rest of the layout and the mapping, given on the JSON tab, fill the forms.
  const spec = {
    source_id: source,
    description: `Browser test ${source}`,
    kind: "upload",
    landing_table: "landing.matching_uploads",
    file_columns: [
      { name: "settlement_id", header: "Settlement ID", type: "text", required: true },
      { name: "settled_on", header: "Settled on", type: "date", required: true },
      { name: "amount", header: "Amount", type: "amount", required: true },
      { name: "currency", header: "Currency", type: "text", required: true },
    ],
    identity_key: ["settlement_id"],
    mapping: {
      entity_id: { col: "entity_id" },
      currency: { col: "currency" },
      amount_minor: { fn: "to_minor_units", args: [{ col: "amount" }, { col: "currency" }] },
      transaction_date: { col: "settled_on" },
      reference: { col: "settlement_id" },
    },
    filter: null,
    sign: "as_is",
    incremental: { mode: "cdf", column: null, lookback_days: 0 },
  };
  await page.getByRole("tab", { name: "JSON" }).click();
  await page.getByRole("textbox", { name: "The specification as JSON" }).fill(JSON.stringify(spec, null, 2));
  await page.getByRole("button", { name: "Use this JSON in the forms" }).click();
  await expect(layout.getByRole("textbox", { name: "Header in the file, column 4" })).toHaveValue("Currency");
  await expect(layout.getByRole("combobox", { name: "Type, column 3" })).toHaveValue("Amount");
  await expect(page.getByRole("table", { name: "Mapping" }).getByRole("textbox", { name: "amount_minor from" })).toHaveValue(
    "to_minor_units(amount, currency)",
  );
  await expectAccessible(page);
  await page.getByRole("button", { name: "Save as a draft" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `Data sources: ${source}` })).toBeVisible();
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByText("Submitted. Someone else approves it.")).toBeVisible();
  const sourceUrl = page.url();
  await approveAndActivate(page, sourceUrl);

  // A match preparer uploads a file on the source's page: one row is good, one has an amount that isn't one.
  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await page.goto(`/matching/data-sources/${source}`);
  await expect(page.getByRole("table", { name: "File layout" })).toContainText("Settled on");
  const uploads = page.getByRole("region", { name: "Uploads in US01" });
  await expect(uploads.getByText("No file uploaded here yet.")).toBeVisible();
  const file = ["Settlement ID,Settled on,Amount,Currency", "S-1,2026-11-02,1250.00,USD", "S-2,2026-11-03,abc,USD"].join("\n");
  await uploads.getByLabel("Choose a file").setInputFiles(textFile("settlements.csv", file));
  await expect(uploads.getByText("settlements.csv, 1 KB, ready to upload.")).toBeVisible();
  await uploads.getByRole("button", { name: "Upload", exact: true }).click();
  await expect(uploads.getByText("settlements.csv was uploaded: 1 rows accepted and 1 rejected.", { exact: false })).toBeVisible();
  const row = uploads.getByRole("row").filter({ hasText: "settlements.csv" });
  await expect(row).toContainText("Landed", { timeout: 300_000 }); // the upload_ref job has written its row
  await expect(row.getByRole("link", { name: "1 rejected" })).toHaveAttribute("href", /\/rejects\.csv$/);
  await expectAccessible(page);

  // A file whose header lacks a required column is refused whole, with why.
  await uploads.getByLabel("Choose a file").setInputFiles(textFile("short.csv", "Settlement ID,Amount\nS-9,1.00"));
  await uploads.getByRole("button", { name: "Upload", exact: true }).click();
  const refused = uploads.getByRole("alert").filter({ hasText: "The file was not uploaded" });
  await expect(refused).toContainText("the header has no column 'Settled on', 'Currency'");
  await expectAccessible(page);

  await retire(page, sourceUrl);
});

test("a table already in Databricks: registered by an administrator, offered in the builder with its columns, removed", async ({
  page,
  request,
}) => {
  const table = "sample_ext.bank.statement_lines"; // tools/ui_sample_data.py writes it to the stack's lake
  const api = await apiAs(request, "dave");
  const listed = (await (await api.get("/api/v1/matching/tables")).json()) as { items: { table_name: string; etag: string }[] };
  const earlier = listed.items.find((t) => t.table_name === table);
  if (earlier !== undefined) {
    // a run before this one stopped before removing it
    const removed = await api.post(`/api/v1/matching/tables/${table}:remove`, {
      headers: { "If-Match": earlier.etag, "Idempotency-Key": unique("e2e-remove") },
    });
    expect(removed.ok()).toBe(true);
  }

  // dave, a platform administrator, registers it by its name; a name that isn't one is refused before it is sent.
  await signIn(page, "dave");
  await page.goto("/");
  await navigate(page, "Transaction Matching", "Registered tables");
  await expect(page.getByRole("heading", { level: 1, name: "Registered tables" })).toBeVisible();
  const register = page.getByRole("region", { name: "Register a table" });
  const name = register.getByRole("textbox", { name: "Table name" });
  await name.fill("sample_ext.bank");
  await expect(register.getByText("Three names joined by dots", { exact: false })).toBeVisible();
  await expect(register.getByRole("button", { name: "Register" })).toBeDisabled();
  await name.fill("sample_ext.bank.not_there");
  await register.getByRole("button", { name: "Register" }).click();
  await expect(register.getByRole("alert")).toBeVisible(); // no Delta table there the app may read
  await expectAccessible(page);
  await name.fill(table);
  await register.getByRole("button", { name: "Register" }).click();
  await expect(page.getByText(`${table} was registered with its 7 columns.`)).toBeVisible();
  const columns = page.getByRole("region", { name: `Columns of ${table}` });
  await expect(columns.getByText("The matching rules read 6 of its 7 columns.", { exact: false })).toBeVisible();
  await expect(columns.getByRole("row").filter({ hasText: "rate" })).toContainText("Not read");
  await expect(columns.getByRole("row").filter({ hasText: "amount" })).toContainText("decimal");
  await expectAccessible(page);

  // alice, who authors configuration, finds it in the builder beside the landing tables, and its columns with it.
  await signIn(page, "alice");
  await page.goto("/");
  await workIn(page, "US01");
  await navigate(page, "Transaction Matching", "Data sources");
  await page.getByRole("link", { name: "New data source" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "New data source" })).toBeVisible();
  const tableField = page.getByRole("combobox", { name: "Table", exact: true });
  await choose(tableField, table);
  await expect(tableField).toHaveValue(table);
  const identity = page.getByRole("combobox", { name: "A row is identified by" });
  const keys = await offered(identity);
  expect(keys).toEqual(expect.arrayContaining(["line_id", "payout", "credited_on"]));
  expect(keys).not.toContain("rate"); // floating point: the rules don't read it
  await expectAccessible(page);

  // dave removes it again: no data source names it.
  await signIn(page, "dave");
  await page.goto("/matching/tables");
  await page.getByRole("button", { name: `Remove ${table}` }).click();
  const dialog = page.getByRole("dialog", { name: `Remove ${table}?` });
  await dialog.getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText(`${table} was removed.`)).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: table })).toHaveCount(0); // the stack suite's tables stay
});

/** The active reconciliation profiles with `profile` in place of an earlier run's, as their next version, a day after
 * the active one: one set is active at a time, and the sample data activates it. */
async function profilesWith(request: APIRequestContext, profile: Record<string, unknown>): Promise<void> {
  await apiAs(request, "alice");
  const base = "/api/v1/reconciliation-profiles";
  const [config] = ((await (await request.get(base)).json()) as { items: Version[] }).items;
  if (config === undefined) throw new Error("the sample data activates the reconciliation profiles");
  const versions = ((await (await request.get(`${base}/${config.config_id}/versions`)).json()) as { items: Version[] }).items;
  const active = versions.find((v) => v.status === "active");
  if (active === undefined) throw new Error(`no version of ${config.config_id} is active`);
  const found = await request.get(`${base}/${config.config_id}/versions/${String(active.version)}`);
  const spec = ((await found.json()) as { spec: { profiles: { profile_id: string }[] } }).spec;
  const day = new Date(`${active.effective_from}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + 1);
  spec.profiles = [...spec.profiles.filter((p) => !p.profile_id.startsWith("ui_ms_")), profile as { profile_id: string }];
  await activated(request, "reconciliation-profiles", spec, day.toISOString().slice(0, 10));
}

const NOVEMBER = "2026-11"; // opened by the sample data, and left alone by the other tests' reconciliations

test("a reconciliation reads a match set's open items; picked items become a reconciling item and a draft journal", async ({
  page,
  request,
}) => {
  test.setTimeout(600_000); // a run of the stand-in job on the stack
  // A copy of the bank template whose side b reads no credits: tiny's three payouts stay open on side a.
  await apiAs(request, "alice");
  const template = await activeSpec(request, "match-sets", TEMPLATE);
  const stamp = Date.now().toString(36);
  const id = `t3_ho_${stamp}`;
  const none = { fn: "eq", args: [{ col: "b.text_2" }, { lit: "none", type: "string" }] };
  const sources = (template.sources as Record<string, unknown>[]).map((s) => (s.role === "b" ? { ...s, scope: none } : s));
  await activated(request, "match-sets", { ...template, match_set_id: id, name: unique("Payouts not yet in the bank"), sources });
  await settledRun(request, id);
  // A reconciliation of November supported by its payouts open at the month's end, generated by the controller.
  const profile = `ui_ms_${stamp}`;
  await profilesWith(request, {
    profile_id: profile, name: "Stripe payouts not yet in the bank", account: "1130", entities: ["US01"],
    frequency: "monthly", risk: "medium", preparer: "1001", reviewer: "1004", approver: null, auto_certify: null,
    supporting: "match_set", tolerance_minor: {}, instructions: "", matching: { match_set_id: id, side: "a", negate: false },
  });
  await apiAs(request, "dave");
  const made = await request.post("/api/v1/reconciliations", {
    headers: { "Idempotency-Key": crypto.randomUUID() },
    data: { entity_id: "US01", period: NOVEMBER },
  });
  expect(made.status(), await made.text()).toBe(201);

  // Its preparer reads the match set's items open at November's end: the three payouts, none cleared since.
  await signIn(page, "alice");
  await page.goto(`/reconciliations/US01/${NOVEMBER}/${profile}`);
  await expect(page.getByRole("heading", { level: 1, name: /^1130 Stripe payouts not yet in the bank/ })).toBeVisible();
  const heading = page.getByRole("heading", { level: 2, name: /^The match set's items open at / });
  const items = page.locator("section").filter({ has: heading }); // its table's scroll region has the same name
  await expect(items).toContainText("Refresh the reconciliation to read");
  await page.getByRole("button", { name: "Refresh the GL balance and the match set's items" }).click();
  await expect(page.getByText("The GL balance and the match set's items were read again.")).toBeVisible({ timeout: 90_000 });
  await expect(items).toContainText("3 still unmatched then, and 0 matched");
  await expect(items.getByRole("row")).toHaveCount(4); // the header and three payouts
  await expectAccessible(page);
  await items.getByText("Cleared after the period's end").click();
  await expect(items.getByText("None.")).toBeVisible();

  // In the workspace, two payouts picked become one timing item on November's cash reconciliation; the one that
  // counts them already isn't offered.
  await page.goto(`/matching/sets/${id}/workspace`);
  await workIn(page, "US01", NOVEMBER);
  await expect(page.getByRole("heading", { level: 1, name: "Matching workspace" })).toBeVisible();
  const grid = page.getByRole("region", { name: "Side a" }).getByRole("grid", { name: "Side a items" });
  await expect(grid.getByRole("checkbox")).toHaveCount(3);
  await grid.getByRole("checkbox").nth(0).check();
  await grid.getByRole("checkbox").nth(1).check();
  const picks = page.getByRole("group", { name: "Picked" });
  await expect(picks).toContainText("Side a: 2 picked");
  await page.getByRole("button", { name: "Add to a reconciliation" }).click();
  const toRecon = page.getByRole("dialog", { name: "Add 2 items to a reconciliation" });
  const which = toRecon.getByRole("combobox", { name: "Reconciliation" });
  const choices = await offered(which);
  expect(choices).toContain("cash_operating");
  expect(choices).not.toContain(profile);
  await choose(which, { value: "cash_operating" });
  await toRecon.getByLabel("Description").fill("Stripe payouts not yet in the bank at the month's end");
  await toRecon.getByLabel("Expected to clear on").fill("2026-12-03");
  await expectAccessible(page);
  await toRecon.getByRole("button", { name: "Add the item" }).click();
  await expect(toRecon.getByText(/^Added to 1010 Operating cash/)).toBeVisible();
  await toRecon.getByRole("link", { name: "Open the reconciliation" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^1010 Operating cash/ })).toBeVisible();
  await expect(page.getByRole("table", { name: "Reconciling items" })).toContainText("po_US01");

  // The third, a payout Stripe returned, to a draft journal from the standard template; its page says so.
  await page.goto(`/matching/sets/${id}/workspace`);
  await expect(grid.getByRole("checkbox")).toHaveCount(3); // handed on, the items are still open
  await grid.getByRole("checkbox").nth(2).check();
  await page.getByRole("button", { name: "Draft a journal" }).click();
  const toJournal = page.getByRole("dialog", { name: "Draft a journal of 1 items" });
  await choose(toJournal.getByRole("combobox", { name: "Journal template" }), "Standard journal");
  await choose(toJournal.getByRole("combobox", { name: "Account for the items" }), { value: "9999" });
  await choose(toJournal.getByRole("combobox", { name: "Balancing account" }), { value: "1130" });
  await toJournal.getByLabel("Description").fill("A payout Stripe returned, in suspense until it is paid again");
  await expectAccessible(page);
  await toJournal.getByRole("button", { name: "Draft the journal" }).click();
  await expect(page.getByText("Drafted from matching items")).toBeVisible();
  await expect(page.getByText("A payout Stripe returned, in suspense until it is paid again")).toBeVisible();
  await expectAccessible(page);
});
