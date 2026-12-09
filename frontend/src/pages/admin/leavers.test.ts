import { describe, expect, it } from "vitest";

import { formatDate } from "../../i18n/format";
import { leaverLabel } from "./Leavers";

describe("a grantee who has left (Stage 13c)", () => {
  it("says how the workspace lists them, or since when they haven't signed in", () => {
    expect(leaverLabel({ leaver: "gone", gone_reason: "inactive" })).toBe("Inactive in the workspace");
    expect(leaverLabel({ leaver: "gone", gone_reason: "unknown" })).toBe("Not in the workspace");
    expect(leaverLabel({ leaver: "dormant", last_seen_on: "2026-10-01" })).toBe(
      `Not seen since ${formatDate("2026-10-01")}`,
    );
    expect(leaverLabel({ leaver: "dormant", last_seen_on: null })).toBe("Never signed in");
  });

  it("says nothing of someone still here", () => {
    expect(leaverLabel({ leaver: null, last_seen_on: "2026-12-09" })).toBeNull();
    expect(leaverLabel({})).toBeNull();
  });
});
