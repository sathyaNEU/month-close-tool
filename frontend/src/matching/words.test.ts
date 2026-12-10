import { describe, expect, it } from "vitest";

import type { Condition, PassRule } from "./spec";
import { conditionInWords, ruleInWords, timingInWords } from "./words";

const a = { col: "a.amount_minor" };
const b = { col: "b.amount_minor" };

describe("a match set's rules in words", () => {
  it("says each kind of condition as a sentence", () => {
    const cases: [Condition, string][] = [
      [
        {
          condition: "key_equals",
          left: { col: "a.reference" },
          right: { col: "b.reference" },
        },
        "a.reference equals b.reference",
      ],
      [
        { condition: "amount", left: a, right: b, mode: "exact" },
        "a.amount_minor equals b.amount_minor, exactly",
      ],
      [
        {
          condition: "amount",
          left: a,
          right: b,
          mode: "absolute",
          absolute_minor: 50,
        },
        "a.amount_minor and b.amount_minor are at most 50 minor units apart",
      ],
      [
        {
          condition: "amount",
          left: a,
          right: b,
          mode: "bps",
          bps: 25,
        },
        "a.amount_minor and b.amount_minor are at most 0.25% apart",
      ],
      [
        {
          condition: "amount",
          left: a,
          right: b,
          mode: "bps_capped",
          bps: 100,
          cap_minor: 500,
        },
        "a.amount_minor and b.amount_minor are at most 1% apart, and never more than 500 minor units",
      ],
      [
        {
          condition: "date_window",
          left: { col: "a.value_date" },
          right: { col: "b.value_date" },
          unit: "business_days",
          before: 1,
          after: 2,
          calendar: "US_FED",
        },
        "b.value_date is from 1 business day before to 2 business days after a.value_date on the US_FED calendar",
      ],
      [
        {
          condition: "date_window",
          left: { col: "a.value_date" },
          right: { col: "b.value_date" },
          unit: "calendar_days",
          before: 0,
          after: 3,
        },
        "b.value_date is from 0 days before to 3 days after a.value_date",
      ],
      [
        { condition: "sign", mode: "opposite" },
        "The sides have opposite signs",
      ],
      [
        { condition: "currency", mode: "equal" },
        "Both sides are in the same currency",
      ],
      [
        {
          condition: "currency",
          mode: "fx_converted",
          tolerance_bps: 50,
        },
        "Amounts are converted to one currency, and agree within 0.5%",
      ],
      [
        {
          condition: "text",
          op: "contains",
          left: { col: "a.description" },
          right: { col: "b.reference" },
          min_needle_length: 6,
        },
        "a.description contains b.reference (of at least 6 characters)",
      ],
      [
        {
          condition: "text",
          op: "fuzzy",
          left: { col: "a.counterparty" },
          right: { col: "b.counterparty" },
          algorithm: "jaro_winkler",
          min_similarity_bps: 9000,
        },
        "a.counterparty is like b.counterparty: a Jaro-Winkler similarity of at least 90%",
      ],
      [
        {
          condition: "expression",
          expr: {
            fn: "eq",
            args: [
              { col: "b.text_2" },
              { lit: "C", type: "string" },
            ],
          },
        },
        "eq(b.text_2, 'C') holds",
      ],
    ];
    for (const [condition, words] of cases)
      expect(conditionInWords(condition)).toBe(words);
  });

  it("says what a rule does and a timing rule's window", () => {
    const rule = {
      kind: "1:M",
      sides: ["a", "b"],
      outcome: "suggested",
    } as unknown as PassRule;
    expect(ruleInWords(rule)).toBe(
      "Suggests 1:M matches, a to b, for a person to confirm.",
    );
    expect(ruleInWords({ ...rule, outcome: "auto" })).toBe(
      "Matches 1:M, a to b, automatically.",
    );
    expect(
      timingInWords({
        rule_id: "settles",
        role: "a",
        when: { lit: true, type: "boolean" },
        expected_clear_business_days: 1,
        calendar: "TARGET2",
      }),
    ).toBe(
      "An open item on side a where true is in transit for 1 business day on the TARGET2 calendar",
    );
  });
});
