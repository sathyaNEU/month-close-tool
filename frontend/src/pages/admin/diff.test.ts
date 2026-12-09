import { describe, expect, it } from "vitest";

import { diff, identityOf, shortly } from "./diff";

describe("a configuration's changes", () => {
  it("are listed path by path: added, removed and changed", () => {
    const before = { name: "Chart", accounts: [{ code: "5020", name: "Labels" }], limits: { max: 3 } };
    const after = { name: "Chart", accounts: [{ code: "5020", name: "Carrier labels" }], limits: { max: 4, min: 1 } };
    expect(diff(before, after)).toEqual([
      { path: "/accounts/5020/name", kind: "changed", before: "Labels", after: "Carrier labels" },
      { path: "/limits/max", kind: "changed", before: 3, after: 4 },
      { path: "/limits/min", kind: "added", after: 1 },
    ]);
  });

  it("match a list's records by the field that names them, so one more account is one addition", () => {
    const accounts = [{ code: "1110" }, { code: "2410" }, { code: "5020" }];
    const after = [{ code: "1110" }, { code: "1200" }, { code: "2410" }, { code: "5020" }];
    expect(diff({ accounts }, { accounts: after })).toEqual([
      { path: "/accounts/1200", kind: "added", after: { code: "1200" } },
    ]);
    expect(identityOf([{ code: "1" }, { code: "1" }])).toBeUndefined(); // not unique: matched by position
    expect(identityOf([{ template_id: "a", name: "x" }, { template_id: "b", name: "x" }])).toBe("template_id");
    expect(diff({ t: [] }, { t: [{ code: "1" }] })).toEqual([{ path: "/t/1", kind: "added", after: { code: "1" } }]);
  });

  it("compare plain lists by position, and escape a pointer's special characters", () => {
    expect(diff({ tags: ["a", "b"] }, { tags: ["a"] })).toEqual([{ path: "/tags/1", kind: "removed", before: "b" }]);
    expect(diff({ "a/b": 1 }, { "a/b": 2 })).toEqual([{ path: "/a~1b", kind: "changed", before: 1, after: 2 }]);
    expect(diff({ same: [1, 2] }, { same: [1, 2] })).toEqual([]);
  });

  it("compare and show amounts, which are BigInts, exactly", () => {
    const before = { attachment_required_from_minor: 2n ** 60n };
    const after = { attachment_required_from_minor: 2n ** 60n + 1n };
    expect(diff(before, before)).toEqual([]);
    const [change] = diff(before, after);
    expect(shortly(change?.after)).toBe("1152921504606846977");
  });

  it("show a value on one short line", () => {
    expect(shortly({ a: 1 })).toBe('{"a":1}');
    expect(shortly("x".repeat(200), 10)).toHaveLength(10);
  });
});
