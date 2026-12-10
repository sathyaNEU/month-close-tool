import { describe, expect, it } from "vitest";

import { matchingEvidenceWords, toleranceWords } from "./ReconciliationPage";

describe("a reconciliation's tolerance and its matching certification, in words (Stage 17a)", () => {
  it("says the amount alone, or the amount and the percentage with the allowance now", () => {
    const rec = { tolerance_minor: 100n, tolerance_bps: 0, allowance_minor: 100n, currency: "USD" };
    expect(toleranceWords(rec, 2)).toMatch(/^\$?1\.00|USD/);
    expect(toleranceWords({ ...rec, tolerance_bps: 100, allowance_minor: 10_000n }, 2)).toMatch(
      /, or 1% of the GL balance if more: .*100\.00 now$/,
    );
  });

  it("says what the matching showed, or nothing for other evidence", () => {
    expect(matchingEvidenceWords({ rule: "matched", oldest_open_days: 25, stale_after_days: 30 })).toBe(
      "The match set's latest run settled after the period ended, and the oldest item still open was 25 days old (the limit is 30).",
    );
    expect(matchingEvidenceWords({ rule: "matched", oldest_open_days: null, stale_after_days: 30 })).toBe(
      "The match set's latest run settled after the period ended, with nothing still open (the limit is 30 days).",
    );
    expect(matchingEvidenceWords({ rule: "zero_balance" })).toBeNull();
  });
});
