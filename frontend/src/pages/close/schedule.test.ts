import { describe, expect, it } from "vitest";

import { itemOf, lineOf } from "../../test/reconciliation";
import { accrualState, bankLayout, lineWords, monthBounds } from "./schedule";

describe("a schedule line in words (Stage 17b)", () => {
  it("says a prepaid line's term and months, and a one-month line as its month", () => {
    expect(lineWords(lineOf())).toBe("Over 12 months, July 2026 to June 2027");
    expect(lineWords(lineOf({ months: 1, starts: "2026-12", ends: "2026-12" }))).toBe("All in December 2026");
  });

  it("says where an accrual stands: open, overdue or settled", () => {
    const accrual = lineOf({ kind: "accrual", months: null, ends: null, starts: "2026-08", expected_by: "2026-10" });
    expect(lineWords({ ...accrual, open: true })).toBe("Accrued in August 2026, expected to settle in October 2026");
    expect(lineWords({ ...accrual, open: true, overdue: true })).toBe(
      "Accrued in August 2026, expected to settle in October 2026: overdue",
    );
    expect(lineWords({ ...accrual, open: false, settled_in: "2026-09" })).toBe("Accrued in August 2026, settled in September 2026");
    expect(accrualState({ ...accrual, open: true })).toBe("open");
    expect(accrualState({ ...accrual, open: true, overdue: true })).toBe("overdue");
    expect(accrualState({ ...accrual, open: false, settled_in: "2026-09" })).toBe("settled");
    expect(accrualState(lineOf())).toBeNull();
  });

  it("bounds the months a new line may name around the period", () => {
    expect(monthBounds("2026-09")).toEqual({ min: "2021-09", max: "2031-09" });
  });
});

describe("the bank reconciliation's layout (Stage 17b)", () => {
  it("adjusts the statement by the items in transit and the books by what isn't booked, to the unexplained", () => {
    const items = [
      itemOf({ amount_minor: 5_000n }), // a deposit the bank hasn't credited yet
      itemOf({ item_id: "b", amount_minor: -2_000n, description: "Cheque not yet cleared" }),
      itemOf({ item_id: "c", kind: "adjustment", amount_minor: 300n, description: "Bank fee not yet booked" }),
      itemOf({ item_id: "d", amount_minor: 9_999n, removed: true }), // removed: not counted
    ];
    const layout = bankLayout({ supporting_minor: 100_000n, gl_minor: 103_300n, items });
    expect(layout).toEqual({
      statement: 100_000n,
      inTransit: 5_000n,
      outstanding: -2_000n,
      other: 0n,
      adjustedBank: 103_000n,
      books: 103_300n,
      notBooked: 300n,
      adjustedBooks: 103_000n,
      difference: 0n,
    });
    // the difference is the reconciliation's unexplained: the GL, less the statement, less every live item
    const unexplained = 103_300n - 100_000n - (5_000n - 2_000n + 300n);
    expect(layout?.difference).toBe(unexplained);
  });

  it("puts list components on the bank's side, and waits for both balances", () => {
    const items = [itemOf({ kind: "list_component", amount_minor: 700n })];
    expect(bankLayout({ supporting_minor: 1_000n, gl_minor: 2_000n, items })?.difference).toBe(300n);
    expect(bankLayout({ supporting_minor: null, gl_minor: 2_000n, items })).toBeNull();
    expect(bankLayout({ supporting_minor: 1_000n, gl_minor: null, items })).toBeNull();
  });
});
