import { describe, expect, it } from "vitest";

import { caseIsValid, tokensIn } from "./PersonalDataPage";

const a = `pii_${"a".repeat(32)}`;
const b = `pii_${"0123456789abcdef".repeat(2)}`;

describe("the personal-data page (Stage 11d)", () => {
  it("picks each token out of pasted text once, in order", () => {
    expect(tokensIn(`STRIPE ${b}\n${a}, ${b}; ${a.toUpperCase()}`)).toEqual([b, a]);
    expect(tokensIn("no tokens here")).toEqual([]);
    expect(tokensIn(`pii_${"a".repeat(31)}`)).toEqual([]); // too short to be one
  });

  it("takes a case or ticket reference, never free text about a person", () => {
    expect(caseIsValid("DSR-2026-0042")).toBe(true);
    expect(caseIsValid("Ticket #1234 (payout)")).toBe(true);
    expect(caseIsValid("x")).toBe(false);
    expect(caseIsValid("Jane Doe, 12 High Street")).toBe(false); // a comma: not a reference
    expect(caseIsValid("a".repeat(81))).toBe(false);
  });
});
