import { describe, expect, it } from "vitest";

import { CsvError, MAX_ROWS, readCsv, rowsFromCsv, rowsToCsv } from "./mappingCsv";

const KEYS = ["PSP", "Program, as the policy names it"];

function problem(read: () => unknown): [string, number] | undefined {
  try {
    read();
  } catch (thrown) {
    if (thrown instanceof CsvError) return [thrown.problem, thrown.line];
    throw thrown;
  }
  return undefined;
}

describe("a mapping's rows as CSV", () => {
  it("are written for a spreadsheet: a header, quoted fields, CRLF, and formulas guarded", () => {
    const text = rowsToCsv(KEYS, [
      { match: ["stripe", "marketplace"], account: "1130" },
      { match: ['say "hi"', "line\nbreak"], account: "1131" },
      { match: ["=HYPERLINK(1)", "-5"], account: "@x" },
      { match: ["'quoted", "+1"], account: "1132" },
    ]);
    expect(text).toBe(
      'PSP,"Program, as the policy names it",account\r\n' +
        "stripe,marketplace,1130\r\n" +
        '"say ""hi""","line\nbreak",1131\r\n' +
        "'=HYPERLINK(1),'-5,'@x\r\n" +
        "''quoted,'+1,1132\r\n",
    );
  });

  it("read back exactly what was written", () => {
    const rows = [
      { match: ["stripe", "marketplace"], account: "1130" },
      { match: ['say "hi", twice', "line\r\nbreak"], account: "1131" },
      { match: ["=SUM(A1)", "-5"], account: "@x" },
      { match: ["'quoted", "\tafter a tab"], account: "1132" },
    ];
    expect(rowsFromCsv(rowsToCsv(KEYS, rows), KEYS)).toEqual(rows);
  });

  it("read a spreadsheet's file: a byte-order mark, LF or CRLF, blank lines and spaces", () => {
    const file = '﻿psp ,"Program, as the policy names it",Account\n\nadyen , resale,  2110 \r\n\r\nstripe,consignment,2111';
    expect(rowsFromCsv(file, KEYS)).toEqual([
      { match: ["adyen", "resale"], account: "2110" },
      { match: ["stripe", "consignment"], account: "2111" },
    ]);
  });

  it("say what is wrong with a file and on which line", () => {
    const header = 'PSP,"Program, as the policy names it",account\r\n';
    expect(problem(() => rowsFromCsv("", KEYS))).toEqual(["empty", 1]);
    expect(problem(() => rowsFromCsv("\r\n\r\n", KEYS))).toEqual(["empty", 1]);
    expect(problem(() => rowsFromCsv("Program,PSP,account\r\n", KEYS))).toEqual(["header", 1]); // swapped columns
    expect(problem(() => rowsFromCsv("PSP,account\r\n", KEYS))).toEqual(["header", 1]);
    expect(problem(() => rowsFromCsv(`${header}stripe,marketplace,1130\r\nadyen,1131\r\n`, KEYS))).toEqual(["cells", 3]);
    expect(problem(() => rowsFromCsv(`${header}"stripe,marketplace,1130\r\n`, KEYS))).toEqual(["unclosedQuote", 2]);
    const many = header + Array.from({ length: MAX_ROWS + 1 }, (_, i) => `p${String(i)},x,1130`).join("\r\n");
    expect(problem(() => rowsFromCsv(many, KEYS))).toEqual(["tooMany", MAX_ROWS + 2]);
  });

  it("count lines inside quoted fields, so later lines are named right", () => {
    expect(readCsv('a,"two\nlines"\nb,c\n').map((r) => [r.cells, r.line])).toEqual([
      [["a", "two\nlines"], 1],
      [["b", "c"], 3],
    ]);
    expect(readCsv("a,").map((r) => r.cells)).toEqual([["a", ""]]);
  });
});
