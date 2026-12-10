import { describe, expect, it } from "vitest";

import type { MatchingTable } from "../api/types";
import { asCatalogTable, isRegistered, isTableName, readableCount } from "./tables";

const TABLE: MatchingTable = {
  table_name: "finance.bank.statement_lines",
  column_count: 4,
  columns: [
    { name: "line_id", type: "bigint", nullable: false, dsl_type: "bigint" },
    { name: "amount", type: "decimal(18,2)", nullable: true, dsl_type: "decimal" },
    { name: "rate", type: "double", nullable: true, dsl_type: null },
    { name: "tags", type: "array<string>", nullable: true, dsl_type: null },
  ],
  registered_by: "admin",
  registered_at: "2026-12-10T10:00:00+00:00",
  refreshed_by: null,
  refreshed_at: null,
  row_version: 1,
  etag: '"1.1"',
};

describe("registered tables", () => {
  it("takes a three-part name in lower case and nothing else", () => {
    expect(isTableName("finance.bank.statement_lines")).toBe(true);
    for (const name of ["finance.bank", "Finance.bank.lines", "finance.bank.lines.x", "finance.bank.lines;", "1a.b.c", ""]) {
      expect(isTableName(name)).toBe(false);
    }
    expect(isTableName(`a${"b".repeat(62)}.s.t`)).toBe(true);
    expect(isTableName(`a${"b".repeat(63)}.s.t`)).toBe(false); // 64 characters
  });

  it("tells a registered table from a landing table by its parts", () => {
    expect(isRegistered("finance.bank.statement_lines")).toBe(true);
    expect(isRegistered("landing.orders")).toBe(false);
  });

  it("offers only the columns the rules read, with the rules' types", () => {
    expect(asCatalogTable(TABLE)).toEqual({
      table: "finance.bank.statement_lines",
      columns: [
        { name: "line_id", type: "bigint", nullable: false },
        { name: "amount", type: "decimal", nullable: true },
      ],
      identity_hint: [],
    });
    expect(readableCount(TABLE)).toBe(2);
  });
});
