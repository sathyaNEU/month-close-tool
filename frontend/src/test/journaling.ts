// The journaling samples and a catalog and setup made from them (Stage 16e), for the journaling tests.

import { parseJson } from "../api/json";
import type { ChartOfAccounts, JournalingCatalog, JournalingSetup } from "../api/types";
import { asDefinition, asEventType, asMapping, eventFields } from "../journals/journalingSpecs";

// Every journaling definition published as a sample (docs/samples/journaling), as the server keeps them.
const PUBLISHED = import.meta.glob<string>("../../../docs/samples/journaling/*.json", {
  query: "?raw",
  import: "default",
  eager: true,
});
export const specs = (kind: string): unknown[] =>
  Object.entries(PUBLISHED)
    .filter(([path]) => path.includes(`-${kind}-`))
    .map(([, raw]) => (parseJson(raw) as { body: { spec: unknown } }).body.spec);

/** An item the test needs to be there. */
export function there<T>(item: T | undefined): T {
  if (item === undefined) throw new Error("the test's item isn't there");
  return item;
}

export const EVENT_TYPES = specs("event-types");
export const DEFINITIONS = specs("auto-journal-definitions");
export const MAPPINGS = specs("account-mappings");
export const CHART = specs("accounts")[0] as ChartOfAccounts;
export const DIMENSIONS = specs("dimensions")[0] as JournalingSetup["dimensions"];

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
export const CATALOG = {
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

export function setupOf(): JournalingSetup {
  const types = EVENT_TYPES.map(asEventType);
  return {
    event_types: types.map((e) => ({
      type_id: e.type_id,
      version: 1,
      status: "active" as const,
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
      mapping_id: m.mapping_id, version: 1, status: "active" as const, description: m.description, keys: m.keys,
      rows: m.rows.length, default_account: m.default_account,
    })), // prettier-ignore
    mappings_total: MAPPINGS.length,
    definitions: DEFINITIONS.map(asDefinition).map((d) => ({
      definition_id: d.definition_id,
      version: 1,
      status: "active" as const,
      name: d.name,
      event_types: d.event_types,
      lines: d.lines.length,
      mappings: [...new Set(d.lines.flatMap((l) => (l.account.mapping === null ? [] : [l.account.mapping])))].sort(),
      accounts: [...new Set(d.lines.flatMap((l) => (l.account.account === null ? [] : [l.account.account])))].sort(),
    })),
    definitions_total: DEFINITIONS.length,
    chart: CHART,
    dimensions: DIMENSIONS,
  };
}
