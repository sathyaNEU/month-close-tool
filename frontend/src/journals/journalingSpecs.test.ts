import { describe, expect, it } from "vitest";

import { parseJson } from "../api/json";
import type { ChartOfAccounts, JournalingCatalog, JournalingSetup } from "../api/types";
import { whereInWords } from "../matching/builder";
import { type Expr, isExpr, parseExpr, printExpr } from "../matching/expr";
import {
  asDefinition,
  asEventType,
  asMapping,
  definitionFields,
  definitionProblems,
  eventFields,
  eventTypeProblems,
  lookupInto,
  mappingProblems,
  problemAt,
  sourceColumns,
  UNWRITTEN,
  type DefinitionSpec,
  type EventTypeSpec,
} from "./journalingSpecs";
import { accountWords, lineWords, periodRuleWords, periodSources, periodSourceWords } from "./journalingWords";

// Every journaling definition published as a sample (docs/samples/journaling), as the server keeps them.
const PUBLISHED = import.meta.glob<string>("../../../docs/samples/journaling/*.json", {
  query: "?raw",
  import: "default",
  eager: true,
});
const specs = (kind: string): unknown[] =>
  Object.entries(PUBLISHED)
    .filter(([path]) => path.includes(`-${kind}-`))
    .map(([, raw]) => (parseJson(raw) as { body: { spec: unknown } }).body.spec);

/** An item the test needs to be there. */
function there<T>(item: T | undefined): T {
  if (item === undefined) throw new Error("the test's item isn't there");
  return item;
}

const EVENT_TYPES = specs("event-types");
const DEFINITIONS = specs("auto-journal-definitions");
const MAPPINGS = specs("account-mappings");
const CHART = specs("accounts")[0] as ChartOfAccounts;
const DIMENSIONS = specs("dimensions")[0] as JournalingSetup["dimensions"];

const column = (name: string, type = "string") => ({ name, type, nullable: true });
const table = (name: string, identity: string[], ...columns: string[]) => ({
  table: name,
  identity_key: identity,
  columns: columns.map((c) => column(c)),
});
const TABLES = [
  "landing.orders", "landing.order_events", "landing.stripe_balance_transactions", "landing.adyen_settlement_details",
  "landing.psp_fee_invoices", "landing.stripe_payouts", "landing.payout_items", "landing.payout_funding",
  "landing.shipping_labels", "landing.carrier_invoice_lines", "landing.tax_remittances",
]; // prettier-ignore
const CATALOG = {
  landing_tables: [
    ...TABLES.map((name) => (name === "landing.orders" ? table(name, ["order_id"], "order_id", "placed_at") : table(name, ["id"], "id"))),
    table("landing.disputes", [], "dispute_id"),
  ],
  event_fields: [
    { name: "entity_id", type: "string", required: true },
    { name: "currency", type: "string", required: true },
    { name: "accounting_date", type: "date", required: true },
    { name: "program", type: "string", required: false },
    { name: "order_id", type: "string", required: false },
    { name: "seller_id", type: "string", required: false },
  ],
  amount_type: "bigint",
  attribute_type: "string",
  rule_fields: [
    { name: "event_type", type: "string", required: false },
    { name: "policy_trigger", type: "string", required: false },
  ],
  functions: [],
  sides: ["DR", "CR"],
  limits: { sources: 10, lookups: 4, amounts: 40, attributes: 40, identities: 20, event_types: 20, lines_min: 2, lines_max: 40, keys: 6, rows: 5000, description: 500, name: 200 },
  patterns: { config_id: "", event_code: "", name: "", account: "" },
  automated_statuses: ["open"],
  stopped_statuses: ["soft_closed", "closed", "locked"],
} as unknown as JournalingCatalog; // prettier-ignore

function setupOf(): JournalingSetup {
  const types = EVENT_TYPES.map(asEventType);
  return {
    event_types: types.map((e) => ({
      type_id: e.type_id,
      version: 1,
      status: "active",
      event_type: e.event_type,
      description: e.description,
      fields: eventFields(e).map((name) => ({
        name,
        type: name.startsWith("amount_") ? "bigint" : name === "accounting_date" ? "date" : "string",
        required: ["entity_id", "currency", "accounting_date"].includes(name),
      })),
      sources: e.sources.map((s) => ({
        source_id: s.source_id,
        landing_table: s.landing_table,
        accounting_date: s.mapping.accounting_date as never,
      })),
    })),
    event_types_total: types.length,
    mappings: MAPPINGS.map(asMapping).map((m) => ({
      mapping_id: m.mapping_id, version: 1, status: "active", description: m.description, keys: m.keys,
      rows: m.rows.length, default_account: m.default_account,
    })), // prettier-ignore
    mappings_total: MAPPINGS.length,
    definitions: [],
    definitions_total: 0,
    chart: CHART,
    dimensions: DIMENSIONS,
  };
}

/** Every expression of an event type or a definition. */
function expressions(spec: EventTypeSpec | DefinitionSpec): Expr[] {
  if ("sources" in spec) {
    return [
      ...spec.sources.flatMap((s) => [
        ...Object.values(s.mapping),
        ...(s.filter === null ? [] : [s.filter]),
        ...s.lookups.flatMap((lk) => Object.values(lk.on)),
      ]),
      ...spec.identities.map((i) => i.expr),
    ];
  }
  return [
    ...(spec.condition === null ? [] : [spec.condition]),
    ...spec.lines.flatMap((l) => [
      l.amount,
      ...l.account.keys,
      ...Object.values(l.dimensions),
      ...(l.condition === null ? [] : [l.condition]),
      ...(l.description === null ? [] : [l.description]),
    ]),
  ];
}

describe("the journaling definitions' builders", () => {
  it("read every published sample back as it is: the forms write what the server keeps", () => {
    expect([EVENT_TYPES.length, DEFINITIONS.length, MAPPINGS.length]).toEqual([13, 16, 5]);
    for (const spec of EVENT_TYPES) expect(asEventType(spec)).toEqual(spec);
    for (const spec of DEFINITIONS) expect(asDefinition(spec)).toEqual(spec);
    for (const spec of MAPPINGS) expect(asMapping(spec)).toEqual(spec);
  });

  it("print every sample's expressions and read them back the same", () => {
    const all = [...EVENT_TYPES.map(asEventType), ...DEFINITIONS.map(asDefinition)].flatMap(expressions);
    expect(all.length).toBeGreaterThan(200);
    for (const e of all) {
      expect(isExpr(e)).toBe(true);
      expect(parseExpr(printExpr(e))).toEqual(e);
    }
  });

  it("find no problem in any sample", () => {
    const setup = setupOf();
    for (const spec of EVENT_TYPES) expect(eventTypeProblems(asEventType(spec), CATALOG)).toEqual([]);
    for (const spec of DEFINITIONS) expect(definitionProblems(asDefinition(spec), setup)).toEqual([]);
    for (const spec of MAPPINGS) expect(mappingProblems(asMapping(spec), CHART)).toEqual([]);
  });

  it("fill out a new version with the contract's defaults", () => {
    expect(asEventType({})).toEqual({
      type_id: "", event_type: "", description: "", amounts: [], attributes: [], identities: [], sources: [],
    }); // prettier-ignore
    expect(asDefinition({ lines: [{ side: "CR", account: { account: "6110" } }] })).toEqual({
      definition_id: "",
      name: "",
      event_types: [],
      condition: null,
      lines: [
        {
          line_id: "",
          condition: null,
          side: "CR",
          account: { account: "6110", mapping: null, keys: [] },
          amount: UNWRITTEN,
          dimensions: {},
          description: null,
        },
      ],
    });
    expect(asMapping({ keys: ["psp"] })).toEqual({ mapping_id: "", description: "", keys: ["psp"], rows: [], default_account: null });
  });

  it("tell an event type's problems where they are", () => {
    const spec = asEventType(EVENT_TYPES.find((e) => (e as { event_type: string }).event_type === "PSP_FEE"));
    const broken: EventTypeSpec = {
      ...spec,
      type_id: "Fees",
      event_type: "fee",
      amounts: ["fee", "fee"],
      attributes: ["Bad"],
      sources: [
        { ...there(spec.sources[0]), landing_table: "landing.matching_uploads", mapping: { amount_tip: { col: "x" } } },
        { ...there(spec.sources[1]), source_id: there(spec.sources[0]).source_id, lookups: [{ alias: "o", table: "landing.disputes", on: {} }] },
        { ...there(spec.sources[1]), source_id: "third", lookups: [{ alias: "o", table: "landing.orders", on: { id: { col: "x" } } }] },
      ],
      identities: [
        { name: "same", expr: { lit: true, type: "boolean" } },
        { name: "same", expr: { lit: true, type: "boolean" } },
      ],
    };
    const problems = eventTypeProblems(broken, CATALOG);
    const at = (path: string) => problemAt(problems, path);
    expect([at("/type_id"), at("/event_type"), at("/amounts/1"), at("/attributes/0")]).toEqual(["id", "code", "twice", "name"]);
    expect([at("/sources/0/landing_table"), at("/sources/0/mapping/currency"), at("/sources/0/mapping/amount_tip")]).toEqual([
      "notEvents",
      "unmapped",
      "undeclared",
    ]);
    expect([at("/sources/1/source_id"), at("/sources/1/lookups/0/table"), at("/sources/2/lookups/0/on")]).toEqual([
      "twice",
      "notLookedUp",
      "lookupKey",
    ]);
    expect(at("/identities/1/name")).toBe("twice");
    expect(eventTypeProblems({ ...broken, amounts: [], sources: [] }, CATALOG).filter((p) => p.path.length < 9)).toContainEqual({
      path: "/sources",
      key: "noSources",
    });
  });

  it("tell a definition's problems where they are", () => {
    const setup = setupOf();
    const spec = asDefinition(DEFINITIONS[0]);
    const line = there(spec.lines[0]);
    const broken: DefinitionSpec = {
      ...spec,
      event_types: ["NO_SUCH_EVENT", "bad"],
      lines: [
        { ...line, line_id: "a", account: { account: "no.such", mapping: null, keys: [] } },
        { ...line, line_id: "a", account: { account: null, mapping: "nowhere", keys: [] } },
        { ...line, line_id: "c", account: { account: null, mapping: there(MAPPINGS.map(asMapping)[0]).mapping_id, keys: [] } },
        { ...line, line_id: "d", account: { account: "", mapping: null, keys: [] }, dimensions: { nope: { col: "x" } } },
      ],
    };
    const problems = definitionProblems(broken, setup);
    const at = (path: string) => problemAt(problems, path);
    expect([at("/event_types/0"), at("/event_types/1")]).toEqual(["unknownEventType", "code"]);
    expect([at("/lines/0/account/account"), at("/lines/1/line_id"), at("/lines/1/account/mapping")]).toEqual([
      "notInChart",
      "twice",
      "unknownMapping",
    ]);
    expect([at("/lines/2/account/keys"), at("/lines/3/account/account"), at("/lines/3/dimensions/nope")]).toEqual([
      "keyCount",
      "required",
      "unknownDimension",
    ]);
    expect(problemAt(definitionProblems({ ...spec, lines: [line] }, setup), "/lines")).toBe("fewLines");
    const header = there(CHART.accounts[0]); // a heading that takes no postings, in a chart that has one
    const chart = { ...CHART, accounts: CHART.accounts.map((a) => (a === header ? { ...a, postable: false } : a)) };
    const notPosting = { ...spec, lines: [{ ...line, account: { account: header.code, mapping: null, keys: [] } }, line] };
    expect(problemAt(definitionProblems(notPosting, { ...setup, chart }), "/lines/0/account/account")).toBe("notPostable");
  });

  it("tell a mapping's problems where they are", () => {
    const spec = asMapping(MAPPINGS[0]);
    const row = there(spec.rows[0]);
    const problems = mappingProblems(
      {
        ...spec,
        keys: [...spec.keys, ""],
        rows: [{ ...row, match: [...row.match, "x"] }, { ...row, match: [...row.match, "x"] }, { match: ["only"], account: "-=" }],
        default_account: "0000",
      },
      CHART,
    );
    const at = (path: string) => problemAt(problems, path);
    expect([at(`/keys/${String(spec.keys.length)}`), at("/rows/1/match"), at("/rows/2/match"), at("/rows/2/account")]).toEqual([
      "required",
      "rowTwice",
      "valueCount",
      "account",
    ]);
    expect(at("/default_account")).toBe("notInChart");
    expect(problemAt(mappingProblems({ ...spec, keys: [], rows: [] }, null), "/rows")).toBe("noRows");
  });

  it("offer each source the columns of its table and its lookups, and a lookup its table's identity key", () => {
    const fee = asEventType(EVENT_TYPES.find((e) => (e as { event_type: string }).event_type === "PSP_FEE"));
    expect(eventFields(fee)).toEqual([
      "entity_id", "currency", "accounting_date", "program", "order_id", "seller_id", "amount_fee", "attr_psp",
    ]); // prettier-ignore
    expect(sourceColumns(there(fee.sources[0]), CATALOG)).toEqual(["id", "order_order_id", "order_placed_at"]);
    expect(lookupInto("landing.orders", "order", CATALOG)).toEqual({ alias: "order", table: "landing.orders", on: { order_id: { col: "order_id" } } });
  });

  it("offer a definition the fields every chosen event type has, then the rule fields", () => {
    const setup = setupOf();
    const names = (codes: string[]) => definitionFields(codes, setup, CATALOG).map((f) => f.name);
    expect(names(["PSP_FEE"])).toContain("amount_fee");
    const both = names(["PSP_FEE", "PSP_FEE_BILLED"]);
    expect(both).toContain("amount_fee");
    expect(both).not.toContain("attr_provider");
    expect(names(["PSP_FEE", "SHIPPING_LABEL"])).not.toContain("amount_fee");
    expect(names([]).slice(-2)).toEqual(["event_type", "policy_trigger"]);
  });

  it("say a definition's period, accounts and lines in words", () => {
    const setup = setupOf();
    const fee = asDefinition(DEFINITIONS.find((d) => (d as { event_types: string[] }).event_types.includes("PSP_FEE")));
    const { sources, missing } = periodSources({ event_types: [...fee.event_types, "GONE_TYPE"] }, setup);
    expect(missing).toEqual(["GONE_TYPE"]);
    expect(sources.map((s) => s.table)).toEqual(["landing.stripe_balance_transactions", "landing.adyen_settlement_details"]);
    expect(periodSourceWords(there(sources[0]))).toBe(
      `PSP_FEE from landing.stripe_balance_transactions books in the month of ${there(sources[0]).date}.`,
    );
    expect(there(sources[0]).date).toMatch(/created/);
    expect(periodRuleWords(CATALOG.stopped_statuses)).toBe(
      "When that month takes no more automated entries (soft-closed, closed or locked), the journal books in the first " +
        "open period after it, as a prior-period adjustment that keeps its own period.",
    );
    const account = there(CHART.accounts.find((a) => a.postable));
    expect(accountWords({ account: account.code, mapping: null, keys: [] }, CHART)).toBe(`${account.code} ${account.name}`);
    expect(accountWords({ account: null, mapping: "fees", keys: [{ col: "attr_psp" }] }, CHART)).toBe(
      "the account fees maps attr_psp to",
    );
    const line = {
      line_id: "fee", side: "CR" as const, account: { account: account.code, mapping: null, keys: [] },
      amount: { col: "amount_fee" }, dimensions: {}, description: null,
      condition: { fn: "gt", args: [{ col: "amount_fee" }, { lit: 0, type: "bigint" as const }] },
    }; // prettier-ignore
    expect(lineWords(line, CHART)).toBe(`Credit ${account.code} ${account.name} with amount_fee, when gt(amount_fee, 0)`);
    expect(lineWords({ ...line, side: "DR", condition: null }, null)).toBe(`Debit ${account.code} with amount_fee`);
  });

  it("say where the server's journaling problems are", () => {
    expect(whereInWords("/sources/0/lookups/1/on/order_id")).toBe("Source 1, lookup 2, on, order id");
    expect(whereInWords("/lines/2/account/keys/0 (for PSP_FEE)")).toBe("Line 3, account, key 1 (for PSP_FEE)");
    expect(whereInWords("/lines/0/amount (for PSP_FEE)")).toBe("Line 1, amount (for PSP_FEE)");
    expect(whereInWords("/identities/1/expr")).toBe("Identity 2, expr");
    expect(whereInWords("/rows/41/account")).toBe("Row 42, account");
    expect(whereInWords("/event_types/0")).toBe("Event type 1");
  });
});
