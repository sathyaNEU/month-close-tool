// Stage 16e: the journaling definitions built on screen. 16e-2: an account mapping whose rows come from a CSV file, an
// account that isn't in the chart told as it is typed; and an event type with a source, a lookup and its mapping.
// Each is a new configuration, saved as a draft: nothing a journaling run reads changes.
import { choose, expect, expectAccessible, signIn, test, textFile, unique } from "./kit";

const slug = (text: string): string => unique(text).replace(/[^a-z0-9_]/gi, "_").toLowerCase();

/** The JSON tab's specification, as the draft will be saved. */
async function json(page: import("@playwright/test").Page): Promise<string> {
  await page.getByRole("tab", { name: "JSON" }).click();
  const text = await page.getByRole("textbox", { name: "The specification as JSON" }).inputValue();
  await page.getByRole("tab", { name: "Forms" }).click();
  return text;
}

test("@smoke an account mapping built on screen, its rows from a CSV file", async ({ page }) => {
  const id = slug("ui_map");
  await signIn(page, "alice");
  await page.goto("/admin/configurations/account-mappings/new");
  await expect(page.getByRole("heading", { level: 1, name: "New account mapping" })).toBeVisible();
  await page.getByRole("textbox", { name: "Mapping id" }).fill(id);
  await page.getByRole("textbox", { name: "What it maps" }).fill("Processing fees by payment provider and program");
  await page.getByRole("textbox", { name: "Key 1" }).fill("Payment provider");
  await page.getByRole("button", { name: "Add a key" }).click();
  await page.getByRole("textbox", { name: "Key 2" }).fill("Program");
  await choose(page.getByRole("combobox", { name: "Default account" }), { value: "6030" });

  const rows = "Payment provider,Program,account\r\nstripe,marketplace,5030\r\nadyen,marketplace,5030\r\nadyen,consignment,6O30\r\n";
  await page.locator("#mapping-import").setInputFiles(textFile("fees.csv", rows));
  await expect(page.getByText("Rows imported: 3.")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Row 3, Program" })).toHaveValue("consignment");
  await expect(page.getByText("This account isn't in the chart.")).toBeVisible(); // 6O30: a letter O
  await page.getByRole("combobox", { name: "Row 3, account" }).fill("6030");
  await expect(page.getByText("This account isn't in the chart.")).toHaveCount(0);
  await expectAccessible(page);

  const spec = await json(page);
  expect(spec).toContain(`"mapping_id": "${id}"`);
  expect(spec).toContain('"default_account": "6030"');
  expect(JSON.parse(spec)).toMatchObject({ keys: ["Payment provider", "Program"], rows: [{}, {}, { account: "6030" }] });
  await page.getByRole("button", { name: "Save as a draft" }).click();
  await expect(page.getByRole("heading", { level: 1, name: `Account mappings: ${id}` })).toBeVisible();
});

test("an event type built on screen, with a source, a lookup and its mapping", async ({ page }) => {
  const id = slug("ui_evt");
  const code = `UI_${id.slice(-10).toUpperCase()}`;
  await signIn(page, "alice");
  await page.goto("/admin/configurations/event-types/new");
  await expect(page.getByRole("heading", { level: 1, name: "New event type" })).toBeVisible();
  await page.getByRole("textbox", { name: "Event type id" }).fill(id);
  await page.getByRole("textbox", { name: "Code" }).fill(code);
  await page.getByRole("textbox", { name: "What it is" }).fill("A payment provider's processing fee, from the browser test");
  const amounts = page.getByRole("combobox", { name: "Amounts" });
  await amounts.fill("fee");
  await amounts.press("Enter");
  const attributes = page.getByRole("combobox", { name: "Attributes" });
  await attributes.fill("psp");
  await attributes.press("Enter");

  const source = page.getByRole("region", { name: /^Source 1:/ });
  await source.getByRole("textbox", { name: "Source id" }).fill("stripe_charges");
  await choose(source.getByRole("combobox", { name: "Landing table" }), { value: "landing.stripe_balance_transactions" });
  await source.getByRole("textbox", { name: "Rows it keeps" }).fill("and(eq(type, 'charge'), gt(fee, 0))");
  await source.getByRole("button", { name: "Add a lookup" }).click();
  await source.getByRole("textbox", { name: "Alias" }).fill("order");
  await choose(source.getByRole("combobox", { name: "Table", exact: true }), { value: "landing.orders" });
  await source.getByRole("textbox", { name: "landing.orders.order_id is" }).fill("order_ref");
  const mapping: [string, string][] = [
    ["entity_id", "regex_extract(account_id, '^acct_1Platform([A-Z0-9]+)', 1)"],
    ["currency", "upper(currency)"],
    ["accounting_date", "date_of(created)"],
    ["program", "order_program"],
    ["order_id", "order_ref"],
    ["amount_fee", "fee"],
    ["attr_psp", "'stripe'"],
  ];
  for (const [field, expr] of mapping) await source.getByRole("textbox", { name: `${field} from` }).fill(expr);
  await expect(source.getByText("Every source maps this field.")).toHaveCount(0);
  await expectAccessible(page);

  const spec = await json(page);
  expect(JSON.parse(spec)).toMatchObject({
    event_type: code,
    amounts: ["fee"],
    attributes: ["psp"],
    sources: [{ source_id: "stripe_charges", lookups: [{ alias: "order", table: "landing.orders", on: { order_id: { col: "order_ref" } } }] }],
  });
  await page.getByRole("button", { name: "Save as a draft" }).click(); // the server checks every expression's types
  await expect(page.getByRole("heading", { level: 1, name: `Event types: ${id}` })).toBeVisible();
});

// 16e-3: a definition built on screen, one line's account found by a mapping and the other's from the chart; the
// period each journal books in said in words, in the builder and on its page; and it listed on the Definitions page.
test("@smoke a definition built on screen, its period in words", async ({ page }) => {
  const id = slug("ui_def");
  const name = `Fees from the browser test ${id.slice(-6)}`;
  await signIn(page, "alice");
  await page.goto("/admin/configurations/auto-journal-definitions/new");
  await expect(page.getByRole("heading", { level: 1, name: "New automated journal definition" })).toBeVisible();
  await page.getByRole("textbox", { name: "Definition id" }).fill(id);
  await page.getByRole("textbox", { name: "Name", exact: true }).fill(name);
  const eventTypes = page.getByRole("combobox", { name: "Event types" });
  await eventTypes.fill("PSP_FEE");
  await page.getByRole("listbox").getByRole("option", { name: "PSP_FEE", exact: true }).click();
  await eventTypes.press("Escape");

  const fee = page.getByRole("region", { name: "Line 1: line_1" });
  await fee.getByRole("textbox", { name: "Line id" }).fill("fee");
  const feeLine = page.getByRole("region", { name: "Line 1: fee" });
  await feeLine.getByText("From a mapping").click();
  await choose(feeLine.getByRole("combobox", { name: "Account mapping" }), { value: "sample_processing_fee_account" });
  await feeLine.getByRole("textbox", { name: "Key 1: presentation of processing fees" }).fill("policy_processing_fees");
  await feeLine.getByRole("textbox", { name: "Amount" }).fill("amount_fee");
  const payable = page.getByRole("region", { name: "Line 2: line_2" });
  await choose(payable.getByRole("combobox", { name: "Account" }), { value: "2430" });
  await payable.getByRole("textbox", { name: "Amount" }).fill("amount_fee");

  const words = page.getByRole("region", { name: "In words" });
  await expect(words.getByText("PSP_FEE from landing.stripe_balance_transactions books in the month of date_of(created).")).toBeVisible();
  await expect(words.getByText(/^When that month takes no more automated entries \(soft-closed, closed or locked\)/)).toBeVisible();
  await expect(words).toContainText("Credit 2430 Payment provider fees payable with amount_fee");
  await expectAccessible(page);

  const spec = JSON.parse(await json(page)) as unknown;
  expect(spec).toMatchObject({
    definition_id: id,
    event_types: ["PSP_FEE"],
    lines: [
      { line_id: "fee", side: "DR", account: { mapping: "sample_processing_fee_account", keys: [{ col: "policy_processing_fees" }] } },
      { line_id: "line_2", side: "CR", account: { account: "2430", mapping: null, keys: [] } },
    ],
  });
  await page.getByRole("button", { name: "Save as a draft" }).click(); // the server checks it against PSP_FEE
  await expect(page.getByRole("heading", { level: 1, name: `Automatic journal definitions: ${id}` })).toBeVisible();
  await expect(page.getByRole("region", { name: "In words" }).getByText(/^PSP_FEE from landing\.adyen_settlement_details/)).toBeVisible();

  await page.goto("/journaling");
  await expect(page.getByRole("heading", { level: 1, name: "Journaling definitions" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Automated journal definitions" }).getByRole("link", { name })).toBeVisible();
  await expectAccessible(page);
});
