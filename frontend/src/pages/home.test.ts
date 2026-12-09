import { describe, expect, it } from "vitest";

import { accessSources } from "./Home";

describe("where a person's roles come from (Stage 13a)", () => {
  it("names the person's own grant, each group a role comes through, or both", () => {
    const me = {
      roles: [
        ["auditor", "US01"],
        ["journal_preparer", "US01"],
        ["controller", "EU01"],
      ] as [string, string][],
      own_roles: [
        ["journal_preparer", "US01"],
        ["controller", "EU01"],
      ] as [string, string][],
      via_groups: [
        ["journal_preparer", "US01", "Finance US"],
        ["auditor", "US01", "Close Reviewers"],
        ["auditor", "US01", "Auditors"],
      ] as [string, string, string][],
    };
    expect(accessSources(me)).toEqual([
      { role: "auditor", scope: "US01", own: false, groups: ["Auditors", "Close Reviewers"] },
      { role: "journal_preparer", scope: "US01", own: true, groups: ["Finance US"] },
      { role: "controller", scope: "EU01", own: true, groups: [] },
    ]);
  });

  it("is empty for someone who holds nothing", () => {
    expect(accessSources({ roles: [], own_roles: [], via_groups: [] })).toEqual([]);
  });
});
