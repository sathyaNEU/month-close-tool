import { describe, expect, it } from "vitest";

import { parseJson, stringifyJson } from "./json";

describe("exact money in JSON", () => {
  it("reads every digit of an amount past 2**53", () => {
    const big = 2n ** 60n; // 1152921504606846976: JSON.parse would make it 1152921504606846976 only by luck of rounding
    const parsed = parseJson(`{"total_debit_minor": ${big + 1n}, "lines": [{"amount_minor": -7}]}`) as {
      total_debit_minor: bigint;
      lines: { amount_minor: bigint }[];
    };
    expect(parsed.total_debit_minor).toBe(big + 1n);
    expect(parsed.lines[0]?.amount_minor).toBe(-7n);
  });

  it("leaves other numbers alone", () => {
    expect(parseJson('{"number": 16, "risk_score": 20, "up_to_minor": {"USD": 500000}}')).toEqual({
      number: 16,
      risk_score: 20,
      up_to_minor: { USD: 500000 },
    });
  });

  it("refuses an amount that is not an integer", () => {
    expect(() => parseJson('{"amount_minor": 1.5}')).toThrow(SyntaxError);
    expect(() => parseJson('{"amount_minor": 1e3}')).toThrow(SyntaxError);
  });

  it("writes amounts back exactly", () => {
    const text = stringifyJson({ amount_minor: 2n ** 60n + 1n, note: "x" });
    expect(text).toBe('{"amount_minor":1152921504606846977,"note":"x"}');
    expect(parseJson(text)).toEqual({ amount_minor: 2n ** 60n + 1n, note: "x" });
  });
});
