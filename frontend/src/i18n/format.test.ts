import { afterEach, describe, expect, it, vi } from "vitest";

import {
  amountInput,
  currencyExponent,
  formatAgo,
  formatAmount,
  formatDate,
  formatMoney,
  formatPeriod,
  minorToDecimal,
  parseAmount,
} from "./format";

function inLocale(tag: string): void {
  vi.spyOn(navigator, "language", "get").mockReturnValue(tag);
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("money", () => {
  it("knows each currency's minor unit, and takes two for a code it doesn't know", () => {
    expect([currencyExponent("USD"), currencyExponent("JPY"), currencyExponent("KWD")]).toEqual([2, 0, 3]);
    expect(currencyExponent("XXX")).toBe(2);
    expect(currencyExponent("not a code")).toBe(2);
  });

  it("turns minor units into an exact decimal", () => {
    expect(minorToDecimal(123456n, 2)).toBe("1234.56");
    expect(minorToDecimal(5n, 2)).toBe("0.05");
    expect(minorToDecimal(-5n, 3)).toBe("-0.005");
    expect(minorToDecimal(42n, 0)).toBe("42");
  });

  it("formats every digit of an amount past 2**53", () => {
    inLocale("en-US");
    expect(formatAmount(2n ** 60n, 2)).toBe("11,529,215,046,068,469.76");
    expect(formatMoney(843001500n, "USD", 2)).toBe("$8,430,015.00");
    expect(formatMoney(1234n, "JPY", 0)).toBe("¥1,234");
  });

  it("follows the reader's locale", () => {
    inLocale("de-DE");
    expect(formatAmount(123456789n, 2)).toBe("1.234.567,89");
    expect(amountInput(123456n, 2)).toBe("1234,56");
    expect(parseAmount("1.234,5", 2)).toBe(123450n);
  });

  it("reads what people type", () => {
    inLocale("en-US");
    expect(parseAmount("1,234.56", 2)).toBe(123456n);
    expect(parseAmount(" 1234 ", 2)).toBe(123400n);
    expect(parseAmount(".5", 2)).toBe(50n);
    expect(parseAmount("11529215046068469.76", 2)).toBe(2n ** 60n);
    for (const bad of ["", "1.234", "abc", "1.2.3", "-5", "1e5"]) expect(parseAmount(bad, 2)).toBeNull();
    expect(parseAmount("7", 0)).toBe(7n);
    expect(parseAmount("7.1", 0)).toBeNull();
  });
});

describe("dates", () => {
  it("shows calendar dates and periods the same everywhere", () => {
    inLocale("en-US");
    expect(formatDate("2026-12-09")).toBe("Dec 9, 2026");
    expect(formatPeriod("2026-12")).toBe("December 2026");
  });

  it("says how long ago", () => {
    inLocale("en-US");
    const now = new Date("2026-12-09T12:00:00Z");
    expect(formatAgo("2026-12-09T09:00:00Z", now)).toBe("3 hours ago");
    expect(formatAgo("2026-12-07T12:00:00Z", now)).toBe("2 days ago");
    expect(formatAgo("2026-12-09T11:59:30Z", now)).toBe("this minute");
  });
});
