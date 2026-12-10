import { describe, expect, it } from "vitest";

import { asEventType, asMapping, type EventTypeSpec } from "../../journals/journalingSpecs";
import { newSource, withDeclared } from "./EventTypeBuilder";
import { rowsShown, withKeyAdded, withKeyRemoved } from "./MappingBuilder";

const FEES: EventTypeSpec = asEventType({
  type_id: "fees",
  event_type: "FEES",
  description: "Fees",
  amounts: ["fee", "tax"],
  attributes: ["psp"],
  sources: [
    {
      source_id: "source_1",
      landing_table: "landing.stripe_balance_transactions",
      mapping: {
        entity_id: { col: "entity_id" },
        currency: { col: "currency" },
        accounting_date: { fn: "date_of", args: [{ col: "created" }] },
        amount_fee: { col: "fee" },
        amount_tax: { col: "tax" },
        attr_psp: { lit: "stripe", type: "string" },
      },
    },
  ],
});

describe("the event type builder", () => {
  it("drops a field no longer declared from every source's mapping, and keeps the rest", () => {
    const next = withDeclared(FEES, ["fee"], ["provider"]);
    expect(next.amounts).toEqual(["fee"]);
    expect(next.attributes).toEqual(["provider"]);
    expect(Object.keys(next.sources[0]?.mapping ?? {})).toEqual(["entity_id", "currency", "accounting_date", "amount_fee"]);
    expect(withDeclared(FEES, FEES.amounts, FEES.attributes)).toEqual(FEES);
  });

  it("names a new source with the next free id", () => {
    expect(newSource(FEES)).toEqual({ source_id: "source_2", landing_table: "", lookups: [], filter: null, mapping: {} });
    const taken = { ...FEES, sources: ["source_2", "source_3"].map((id) => ({ ...newSource(FEES), source_id: id })) };
    expect(newSource(taken).source_id).toBe("source_4");
  });
});

describe("the account mapping builder", () => {
  const mapping = asMapping({
    mapping_id: "fees",
    description: "Fees",
    keys: ["Payment provider", "Program"],
    rows: [
      { match: ["stripe", "Marketplace"], account: "5030" },
      { match: ["adyen", "marketplace"], account: "5030" },
      { match: ["adyen", "consignment"], account: "6030" },
    ],
  });

  it("keeps every row's values in step with its keys", () => {
    const added = withKeyAdded(mapping);
    expect(added.keys).toEqual(["Payment provider", "Program", ""]);
    expect(added.rows.map((r) => r.match)).toEqual([
      ["stripe", "Marketplace", ""],
      ["adyen", "marketplace", ""],
      ["adyen", "consignment", ""],
    ]);
    const removed = withKeyRemoved(mapping, 0);
    expect(removed.keys).toEqual(["Program"]);
    expect(removed.rows.map((r) => r.match)).toEqual([["Marketplace"], ["marketplace"], ["consignment"]]);
    expect(withKeyRemoved(withKeyAdded(mapping), 2)).toEqual(mapping);
  });

  it("shows the rows a filter finds in any value or the account, ignoring case", () => {
    expect(rowsShown(mapping.rows, "")).toEqual([0, 1, 2]);
    expect(rowsShown(mapping.rows, "  MARKET ")).toEqual([0, 1]);
    expect(rowsShown(mapping.rows, "6030")).toEqual([2]);
    expect(rowsShown(mapping.rows, "paypal")).toEqual([]);
  });
});
