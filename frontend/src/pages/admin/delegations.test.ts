import { describe, expect, it } from "vitest";

import type { Delegation } from "../../api/types";
import { stateOf } from "./DelegationsPage";

const base: Delegation = {
  delegation_id: "d1",
  delegator: "1005",
  delegate: "1001",
  entity_ids: ["US01"],
  starts_on: "2026-12-01",
  ends_on: "2026-12-31",
  created_by: "1005",
  created_at: "2026-11-30T09:00:00+00:00",
  revoked_by: null,
  revoked_at: null,
};

describe("a delegation's state", () => {
  it("follows its dates, inclusive at both ends, and an early end", () => {
    expect(stateOf(base, "2026-11-30")).toBe("upcoming");
    expect(stateOf(base, "2026-12-01")).toBe("active");
    expect(stateOf(base, "2026-12-31")).toBe("active");
    expect(stateOf(base, "2027-01-01")).toBe("ended");
    expect(stateOf({ ...base, revoked_by: "1005", revoked_at: "2026-12-02T10:00:00+00:00" }, "2026-12-15")).toBe(
      "revoked",
    );
  });
});
