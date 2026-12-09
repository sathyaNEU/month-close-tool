import { describe, expect, it } from "vitest";

import type { JournalSetup, JournalTemplate } from "../../api/types";
import { columnsFor, inFileOrder, placeOf, sameFile, startingFile } from "./importModel";

describe("an import's issues", () => {
  it("say the file's line and column, or the whole file", () => {
    expect(placeOf("/rows/12/amount")).toEqual({ line: 12, column: "amount" });
    expect(placeOf("/rows/3/dim:program")).toEqual({ line: 3, column: "dim:program" });
    expect(placeOf("/rows/1")).toEqual({ line: 1, column: null });
    expect(placeOf("/")).toEqual({ line: null, column: null });
  });

  it("are listed in the file's order, keeping the server's order on one line", () => {
    const issues = [
      { code: "b", path: "/rows/8/amount", message: "" },
      { code: "a", path: "/rows/2/lines", message: "" },
      { code: "c", path: "/rows/8/lines", message: "" },
      { code: "z", path: "/", message: "" },
    ];
    expect(inFileOrder(issues).map((i) => i.code)).toEqual(["z", "a", "b", "c"]);
  });
});

describe("a starting file", () => {
  const column = (column_id: string, read_only = false) =>
    ({ column_id, read_only }) as JournalTemplate["header_columns"][number];
  const template = {
    header_columns: [column("reference"), column("computed", true)],
    line_columns: [column("reason_code")],
  } as JournalTemplate;
  const setup = { dimensions: { dimensions: [{ code: "program" }] } } as unknown as JournalSetup;

  it("has the required, optional, header, dimension and value columns, and nothing to import", () => {
    const columns = columnsFor(template, setup);
    expect(columns).toEqual([
      "journal_key",
      "template_id",
      "accounting_date",
      "description",
      "account",
      "side",
      "amount",
      "currency",
      "line_description",
      "header:reference",
      "dim:program",
      "value:reason_code",
    ]);
    expect(startingFile(columns).split("\r\n")).toEqual([columns.join(","), ""]);
  });

  it("knows a file chosen again", () => {
    const a = new File(["x"], "march.csv", { lastModified: 1 });
    expect(sameFile(a, new File(["y"], "march.csv", { lastModified: 1 }))).toBe(true);
    expect(sameFile(a, new File(["y"], "march.csv", { lastModified: 2 }))).toBe(false);
  });
});
