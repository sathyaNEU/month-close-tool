// The match set builder's changes to a draft (Stage 15c): every change leaves a rule the server's validator would read
// the same way the builder shows it.

import { describe, expect, it } from "vitest";

import {
  freeRuleId,
  manySide,
  newRule,
  ownersProblem,
  renameSides,
  slugProblem,
  timingOnSide,
  whereInWords,
  withKind,
  withPolicy,
  withSides,
} from "./builder";
import { calendarProblem, newCondition, withAmountMode, withCurrencyMode, withDateUnit, withTextOp } from "./ConditionEditor";
import type { AmountTolerance, Condition, CurrencyRule, DateWindow, MatchSetSpec, PassRule, TextMatch } from "./spec";

const rule = (over: Partial<PassRule> = {}): PassRule => ({
  ...newRule(1, ["a", "b"], [newCondition("key_equals", "a", "b"), newCondition("amount", "a", "b")]),
  ...over,
});

describe("renaming a side through its expressions", () => {
  it("moves every column of the side, inside calls too, and leaves the rest", () => {
    const expr = { fn: "coalesce", args: [{ col: "b.reference_2" }, { col: "b.reference" }, { lit: "x", type: "string" as const }] };
    expect(renameSides(expr, (r) => (r === "b" ? "c" : r))).toEqual({
      fn: "coalesce",
      args: [{ col: "c.reference_2" }, { col: "c.reference" }, { lit: "x", type: "string" }],
    });
    expect(renameSides({ col: "amount" }, () => "c")).toEqual({ col: "amount" }); // a data source's bare column
  });

  it("reads a call stored without its arguments", () => {
    expect(renameSides({ fn: "today" } as unknown as { fn: string; args: [] }, () => "c")).toEqual({ fn: "today", args: [] });
  });
});

describe("a rule's sides", () => {
  it("swaps both operands of every condition with the sides", () => {
    const swapped = withSides(rule(), ["b", "a"]);
    expect(swapped.sides).toEqual(["b", "a"]);
    expect(swapped.conditions[0]).toEqual({ condition: "key_equals", left: { col: "b.reference" }, right: { col: "a.reference" } });
  });

  it("moves a side to a third source, its grouping keys too", () => {
    const grouped = rule({ kind: "1:M", group_by: [{ col: "b.reference_3" }] });
    const moved = withSides(grouped, ["a", "c"]);
    expect(moved.conditions[1]).toMatchObject({ left: { col: "a.amount_minor" }, right: { col: "c.amount_minor" } });
    expect(moved.group_by).toEqual([{ col: "c.reference_3" }]);
  });
});

describe("a rule's kind", () => {
  it("groups the many side of 1:M and M:1, and nothing else", () => {
    expect(manySide("1:M", ["a", "b"])).toBe("b");
    expect(manySide("M:1", ["a", "b"])).toBe("a");
    expect(manySide("1:1", ["a", "b"])).toBeUndefined();
    expect(withKind(rule(), "1:M", ["a", "b"]).group_by).toEqual([{ col: "b.reference" }]);
    expect(withKind(rule(), "M:1", ["a", "b"]).group_by).toEqual([{ col: "a.reference" }]);
    expect(withKind(rule({ kind: "1:M", group_by: [{ col: "b.text_1" }] }), "1:1", ["a", "b"]).group_by).toEqual([]);
  });

  it("keeps grouping keys while the many side stays", () => {
    const keys = [{ col: "b.text_1" }];
    expect(withKind(rule({ kind: "1:M", group_by: keys }), "1:M", ["a", "b"]).group_by).toBe(keys);
    expect(withKind(rule({ kind: "1:M", group_by: keys }), "M:1", ["a", "b"]).group_by).toEqual([{ col: "a.reference" }]);
  });

  it("nets one side against itself, and gives a second side back after", () => {
    const net = withKind(rule(), "self_net", ["a", "b"]);
    expect(net.sides).toEqual(["a"]);
    expect(net.conditions[0]).toEqual({ condition: "key_equals", left: { col: "a.reference" }, right: { col: "a.reference" } });
    const back = withKind(net, "1:1", ["a", "b", "c"]);
    expect(back.sides).toEqual(["a", "b"]);
    expect(back.conditions[0]).toEqual({ condition: "key_equals", left: { col: "a.reference" }, right: { col: "b.reference" } });
  });
});

describe("a rule's policy", () => {
  it("keeps ambiguous automatic matches only for automatic rules that pair best first", () => {
    const greedy = rule({ ambiguity: "greedy_total_order", allow_ambiguous_auto: true });
    expect(withPolicy(greedy, { outcome: "auto" }).allow_ambiguous_auto).toBe(true);
    expect(withPolicy(greedy, { outcome: "suggested" }).allow_ambiguous_auto).toBe(false);
    expect(withPolicy(greedy, { ambiguity: "unique_only" }).allow_ambiguous_auto).toBe(false);
  });
});

describe("a condition's mode", () => {
  const amount = newCondition("amount", "a", "b") as AmountTolerance;

  it("gives each amount tolerance only its own fields", () => {
    expect(withAmountMode(amount, "absolute")).toMatchObject({ absolute_minor: 100, bps: 0, cap_minor: 0 });
    expect(withAmountMode(amount, "bps")).toMatchObject({ absolute_minor: 0, bps: 50, cap_minor: 0 });
    expect(withAmountMode(amount, "bps_capped")).toMatchObject({ absolute_minor: 0, bps: 50, cap_minor: 1000 });
    const capped = withAmountMode({ ...amount, mode: "bps_capped", bps: 75, cap_minor: 500 }, "exact");
    expect(capped).toMatchObject({ mode: "exact", absolute_minor: 0, bps: 0, cap_minor: 0 });
    expect(withAmountMode({ ...amount, mode: "bps", bps: 75 }, "bps_capped")).toMatchObject({ bps: 75, cap_minor: 1000 });
  });

  it("gives a pattern to regex_extract_equals and a measure to fuzzy, and takes them away after", () => {
    const text = newCondition("text", "a", "b") as TextMatch;
    expect(withTextOp(text, "regex_extract_equals")).toMatchObject({ pattern: "([0-9]+)", group: 1, algorithm: null });
    expect(withTextOp(text, "fuzzy")).toMatchObject({ pattern: null, algorithm: "levenshtein", min_similarity_bps: 9000 });
    expect(withTextOp(withTextOp(text, "fuzzy"), "equals")).toMatchObject({ algorithm: null, min_similarity_bps: null });
  });

  it("gives a calendar to business days only", () => {
    const window = newCondition("date_window", "a", "b") as DateWindow;
    expect(window).toMatchObject({ unit: "calendar_days", calendar: null });
    expect(withDateUnit({ ...window, unit: "business_days", calendar: "US_FED" }, "calendar_days").calendar).toBeNull();
    expect(withDateUnit({ ...window, calendar: "US_FED" }, "business_days").calendar).toBe("US_FED");
  });

  it("takes an FX tolerance only for converted amounts", () => {
    const currency = newCondition("currency", "a", "b") as CurrencyRule;
    expect(withCurrencyMode(currency, "fx_converted").tolerance_bps).toBe(50);
    expect(withCurrencyMode({ ...currency, mode: "fx_converted", tolerance_bps: 20 }, "equal").tolerance_bps).toBe(0);
  });

  it("starts each kind of condition from a form the server reads", () => {
    const kinds = ["key_equals", "text", "date_window", "amount", "sign", "currency", "expression"];
    const made: Condition[] = kinds.map((kind) => newCondition(kind, "a", "c"));
    expect(made.map((c) => c.condition)).toEqual(kinds);
    expect(made[0]).toEqual({ condition: "key_equals", left: { col: "a.reference" }, right: { col: "c.reference" } });
  });
});

describe("what the builder says before the server does", () => {
  it("says what is wrong with an id, a calendar and the owners", () => {
    expect(slugProblem("")).toBeUndefined();
    expect(slugProblem("bank_to_psp")).toBeUndefined();
    expect(slugProblem("Bank")).toBeDefined();
    expect(slugProblem("ab")).toBeDefined();
    const pattern = "^[A-Z][A-Z0-9_]{1,31}$";
    expect(calendarProblem("US_FED", pattern)).toBeUndefined();
    expect(calendarProblem(null, pattern)).toBe("Business days need a calendar, like US_FED.");
    expect(calendarProblem("1US", pattern)).toBeDefined();
    expect(ownersProblem("ana", "ana").reviewer).toBe("The preparer and the reviewer must be different people.");
    expect(ownersProblem("ana", "ben")).toEqual({});
    expect(ownersProblem("an a", "")).toHaveProperty("preparer");
  });

  it("numbers a new rule after the ids already taken", () => {
    const spec = {
      pass_rules: [rule({ rule_id: "rule_1" }), rule({ rule_id: "rule_2" })],
      timing_rules: [{ rule_id: "in_transit_1", role: "a", when: { lit: true, type: "boolean" }, expected_clear_business_days: 3, calendar: "US_FED" }],
    } as unknown as MatchSetSpec;
    expect(freeRuleId(spec, "rule")).toBe("rule_3");
    expect(freeRuleId(spec, "in_transit")).toBe("in_transit_2");
  });

  it("moves a timing rule's condition with its side", () => {
    const timing = { rule_id: "t", role: "a" as const, when: { fn: "is_null", args: [{ col: "a.value_date" }] }, expected_clear_business_days: 2, calendar: "US_FED" };
    expect(timingOnSide(timing, "b").when).toEqual({ fn: "is_null", args: [{ col: "b.value_date" }] });
  });
});

describe("where a problem the server found is", () => {
  it("names a rule, a condition and its operand, and not the kind the server read the condition as", () => {
    expect(whereInWords("/pass_rules/1/conditions/0/left")).toBe("Pass rule 2, condition 1, left");
    expect(whereInWords("/pass_rules/0/conditions/2/date_window/calendar")).toBe("Pass rule 1, condition 3, calendar");
    expect(whereInWords("/pass_rules/0/group_by/0")).toBe("Pass rule 1, grouping key 1");
    expect(whereInWords("/timing_rules/0/when/args/1")).toBe("Timing rule 1, when, argument 2");
    expect(whereInWords("/owners")).toBe("owners");
    expect(whereInWords("/match_set_id")).toBe("match set id");
    expect(whereInWords("/mapping/amount_minor")).toBe("mapping, amount minor");
    expect(whereInWords("")).toBe("The whole specification");
    expect(whereInWords("/")).toBe("The whole specification");
  });
});
