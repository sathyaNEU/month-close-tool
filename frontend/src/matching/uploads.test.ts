import { describe, expect, it } from "vitest";

import type { DataSourceSpec, FileColumnSpec } from "./spec";
import { layoutProblems, nameFor, readable, uploadTable, withColumns, withKind } from "./uploads";

const column = (name: string, header: string, type: FileColumnSpec["type"] = "text", required = false): FileColumnSpec => ({
  name,
  header,
  type,
  required,
});

const tableSource: DataSourceSpec = {
  source_id: "bank_lines",
  description: "",
  landing_table: "landing.bank_statement_lines",
  identity_key: ["statement_id", "line_id"],
  mapping: { currency: { col: "currency" } },
  filter: null,
  sign: "as_is",
  incremental: { mode: "column", column: "booking_date", lookback_days: 3 },
};

describe("an upload data source (Stage 15e-1)", () => {
  it("reads the upload's entity and its file's columns, typed as the expressions need them", () => {
    const table = uploadTable({ file_columns: [column("settlement_id", "Settlement ID", "text", true), column("amount", "Amount", "amount")] });
    expect(table.table).toBe("landing.matching_uploads");
    expect(table.columns).toEqual([
      { name: "entity_id", type: "string", nullable: false },
      { name: "settlement_id", type: "string", nullable: false },
      { name: "amount", type: "decimal", nullable: true },
    ]);
  });

  it("offers each column whose name reads once, while the layout is being edited", () => {
    const editing = [column("settlement_id", "Settlement ID"), column("settlement_id", "Settlement ID"), column("", ""), column("memo", "Memo")];
    expect(readable(editing).map((c) => c.name)).toEqual(["settlement_id", "memo"]);
    expect(uploadTable({ file_columns: editing }).columns.map((c) => c.name)).toEqual(["entity_id", "settlement_id", "memo"]);
  });

  it("names a column from its header", () => {
    expect(nameFor(" Settlement ID ")).toBe("settlement_id");
    expect(nameFor("Amount (USD)")).toBe("amount_usd");
    expect(nameFor("2nd reference")).toBe("c_2nd_reference");
    expect(nameFor("***")).toBe("column");
  });

  it("drops what no longer fits when it switches between a landing table and uploads", () => {
    const upload = withKind(tableSource, "upload");
    expect(upload).toMatchObject({
      kind: "upload",
      landing_table: "landing.matching_uploads",
      file_columns: [],
      identity_key: [],
      mapping: { entity_id: { col: "entity_id" } },
      incremental: { mode: "cdf", column: null },
    });
    const laidOut = withColumns(upload, [column("settlement_id", "Settlement ID")]);
    expect(withColumns({ ...laidOut, identity_key: ["settlement_id"] }, []).identity_key).toEqual([]);
    expect(withKind(laidOut, "upload").file_columns).toHaveLength(1); // already one: kept
    expect(withKind(laidOut, "table")).toMatchObject({ kind: "table", landing_table: "", file_columns: [], mapping: {} });
    expect(withKind(tableSource, "table")).toEqual({ ...tableSource, kind: "table" });
  });

  it("finds a layout's problems as the server would", () => {
    const problems = layoutProblems([
      column("settlement_id", "Settlement ID"),
      column("settlement_id", "Other"),
      column("Bad Name", "Bad"),
      column("entity_id", "Entity"),
      column("memo", " settlement id "),
      column("blank", ""),
    ]);
    expect([...problems.entries()]).toEqual([
      [1, "nameTwice"],
      [2, "name"],
      [3, "name"],
      [4, "headerTwice"],
      [5, "header"],
    ]);
  });
});
