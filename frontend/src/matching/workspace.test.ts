import { describe, expect, it } from "vitest";

import type { MemberRef, SideView } from "../api/types";
import { DEFAULT_WORKSPACE_COLUMNS, WORKSPACE_FIELDS } from "./spec";
import { activeFilters, columnsOf, freshSide, groupCommands, PAGE_SIZE, picksBySide, sideQuery, sidesOf, viewOf } from "./workspace";

describe("a side of the workspace (Stage 15d)", () => {
  it("opens on its open and held items, the oldest first", () => {
    expect(sideQuery(freshSide("a"), "US01")).toEqual({
      entity_id: "US01",
      role: "a",
      status: ["open", "held"],
      sort: "transaction_date",
      descending: false,
      page_size: PAGE_SIZE,
    });
  });

  it("asks the server for what its filters say, a page at a time", () => {
    const side: SideView = {
      ...freshSide("b"),
      currency: "USD",
      from_date: "2026-07-01",
      to_date: "",
      min_amount: 0,
      max_amount: null,
      reference: "po_",
      sort: "amount_minor",
      descending: true,
    };
    expect(sideQuery(side, "US01", "next")).toEqual({
      entity_id: "US01",
      role: "b",
      status: ["open", "held"],
      currency: "USD",
      from_date: "2026-07-01",
      min_amount: 0,
      reference: "po_",
      sort: "amount_minor",
      descending: true,
      page_size: PAGE_SIZE,
      cursor: "next",
    });
  });

  it("counts the filters that narrow what it lists", () => {
    expect(activeFilters(freshSide("a"))).toBe(0);
    expect(activeFilters({ ...freshSide("a"), statuses: ["held", "open"] })).toBe(0); // in any order
    expect(activeFilters({ ...freshSide("a"), statuses: ["open"], currency: "USD", min_amount: 0, reference: "" })).toBe(3);
  });

  it("shows the view's columns, else the match set's, else the default", () => {
    const spec = { workspace_columns: [{ role: "b" as const, fields: ["value_date" as const, "amount_minor" as const] }] };
    expect(columnsOf({ ...freshSide("a"), columns: ["reference"] }, spec)).toEqual(["reference"]);
    expect(columnsOf(freshSide("b"), spec)).toEqual(["value_date", "amount_minor"]);
    expect(columnsOf(freshSide("a"), spec)).toEqual([...DEFAULT_WORKSPACE_COLUMNS]);
    expect(columnsOf(freshSide("a"), undefined)).toEqual([...DEFAULT_WORKSPACE_COLUMNS]);
    expect(DEFAULT_WORKSPACE_COLUMNS.every((f) => WORKSPACE_FIELDS.includes(f))).toBe(true);
  });
});

describe("the picks and the views of the workspace", () => {
  it("adds up each side's picks by currency, in the match set's order of sides", () => {
    const picked = [
      { role: "b", currency: "USD", amount_minor: 1_000n },
      { role: "a", currency: "USD", amount_minor: 250n },
      { role: "a", currency: "EUR", amount_minor: 99n },
      { role: "a", currency: "USD", amount_minor: 750n },
    ];
    expect(picksBySide(picked, ["a", "b", "c"])).toEqual([
      { role: "a", count: 3, totals: [{ currency: "EUR", amount: 99n }, { currency: "USD", amount: 1_000n }] },
      { role: "b", count: 1, totals: [{ currency: "USD", amount: 1_000n }] },
      { role: "c", count: 0, totals: [] },
    ]);
  });

  it("keeps each side in a view, and opens a side the view doesn't name fresh", () => {
    const a: SideView = { ...freshSide("a"), currency: "USD", columns: ["reference", "amount_minor"] };
    const view = viewOf([a, freshSide("b")]);
    expect(sidesOf(view, ["a", "b"])).toEqual([a, freshSide("b")]);
    expect(sidesOf({ sides: [a] }, ["a", "b", "c"])).toEqual([a, freshSide("b"), freshSide("c")]);
    expect(sidesOf(undefined, ["b"])).toEqual([freshSide("b")]);
  });
});

describe("commands on picked groups", () => {
  const members: MemberRef[] = [
    { group_id: "g1", item_id: "i1", role: "a", item_version: 1 },
    { group_id: "g1", item_id: "i2", role: "b", item_version: 3 },
    { group_id: "g2", item_id: "i3", role: "a", item_version: 2 },
  ];

  it("names each group's items as they are now, with the reason and the comment", () => {
    expect(groupCommands("confirm", ["g1", "g2"], members, "same_payout", "checked")).toEqual({
      commands: [
        {
          kind: "confirm",
          group_id: "g1",
          items: [
            { item_id: "i1", item_version: 1 },
            { item_id: "i2", item_version: 3 },
          ],
          reason_code: "same_payout",
          comment: "checked",
        },
        { kind: "confirm", group_id: "g2", items: [{ item_id: "i3", item_version: 2 }], reason_code: "same_payout", comment: "checked" },
      ],
      missing: [],
    });
  });

  it("leaves out a group whose items weren't found, and gives no reason when none was chosen", () => {
    const made = groupCommands("unmatch", ["g2", "gone"], members, "", "");
    expect(made.missing).toEqual(["gone"]);
    expect(made.commands).toEqual([{ kind: "unmatch", group_id: "g2", items: [{ item_id: "i3", item_version: 2 }], comment: "" }]);
  });
});
