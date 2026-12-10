import { describe, expect, it } from "vitest";

import type { MatchingItem } from "../../api/types";
import { periodEnd, picksTotal } from "./handoff";

const item = (amount: bigint, currency = "USD") => ({ amount_minor: amount, currency }) as MatchingItem;

describe("handing picked items on", () => {
  it("dates a journal at the period's last day", () => {
    expect(periodEnd("2026-09")).toBe("2026-09-30");
    expect(periodEnd("2026-02")).toBe("2026-02-28");
    expect(periodEnd("2028-02")).toBe("2028-02-29");
    expect(periodEnd("2026-12")).toBe("2026-12-31");
  });

  it("totals picks in one currency, and refuses a total across currencies", () => {
    expect(picksTotal([item(1000n), item(-250n)])).toEqual({ currency: "USD", amount: 750n });
    expect(picksTotal([item(1000n), item(5n, "EUR")])).toBeUndefined();
    expect(picksTotal([])).toBeUndefined();
  });
});
