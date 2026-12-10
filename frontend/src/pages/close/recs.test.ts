import { describe, expect, it } from "vitest";

import { ITEM_KINDS, accountsOf, differenceState, waitingOn } from "./recs";

describe("a reconciliation's state", () => {
  const people = { preparer: "1001", reviewer: "1004", approver: "1005" };

  it("waits on its preparer, then its reviewer, then its approver", () => {
    expect(waitingOn({ ...people, status: "open" })).toBe("1001");
    expect(waitingOn({ ...people, status: "prepared" })).toBe("1004");
    expect(waitingOn({ ...people, status: "reviewed" })).toBe("1005");
    expect(waitingOn({ ...people, status: "certified" })).toBeNull();
  });

  it("knows its difference only once both balances are in", () => {
    expect(differenceState({ unexplained_minor: null, within_tolerance: null })).toBe("unknown");
    expect(differenceState({ unexplained_minor: 0n, within_tolerance: true })).toBe("explained");
    expect(differenceState({ unexplained_minor: -55n, within_tolerance: true })).toBe("within");
    expect(differenceState({ unexplained_minor: 2_400n, within_tolerance: false })).toBe("outside");
  });

  it("asks a timing item, and only a timing item, for the day it clears", () => {
    expect(ITEM_KINDS.filter((k) => k.needsClearDate).map((k) => k.kind)).toEqual(["timing"]);
  });
});

describe("an account group (Stage 17d-1)", () => {
  it("lists its own account, then its group's", () => {
    expect(accountsOf({ account: "1110", group_accounts: ["1120", "1130"] })).toEqual(["1110", "1120", "1130"]);
    expect(accountsOf({ account: "1010", group_accounts: [] })).toEqual(["1010"]);
  });
});
