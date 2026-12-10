import { describe, expect, it } from "vitest";

import { parseJson, stringifyJson } from "../api/json";
import type { JournalRule } from "../api/types";
import { asRuleSpec, ruleSpecProblems, sourceOf, type RuleSpec } from "./ruleSpecs";
import { capsWords, linesWords, sourceWords } from "./ruleWords";

// Every journal rule published as a sample (docs/samples/journaling), as the server sends them.
const PUBLISHED = import.meta.glob<string>("../../../docs/samples/journaling/*-journal-rules-*.json", {
  query: "?raw",
  import: "default",
  eager: true,
});
const samples = (): unknown[] =>
  Object.values(PUBLISHED).map((raw) => (parseJson(raw) as { body: { spec: unknown } }).body.spec);

const OPEN_ITEMS = parseJson(`{
  "rule_id": "aged_orders", "name": "Aged orders", "entity_id": "US01", "owner": "1001",
  "template_id": "sample_standard_journal", "description": "Order written off unmatched", "header": {},
  "source": {"kind": "match_open_items", "match_set_id": "t1_orders_stripe", "side": "a", "older_than_days": 30,
    "up_to_minor": {"USD": 1000, "JPY": 500}},
  "amount_line": {"account": "9999", "dimensions": {}, "values": {}},
  "balancing_line": {"account": "1110", "dimensions": {"psp": "stripe"}, "values": {}},
  "period": "first_open", "posting": "review"
}`);
const exponent = (currency: string) => (currency === "JPY" ? 0 : 2);

describe("a journal rule's builder", () => {
  it("reads every published rule back as it is, and writes it as the server keeps it", () => {
    const published = samples();
    expect(published).toHaveLength(2);
    for (const spec of published) {
      expect(asRuleSpec(spec)).toEqual(spec);
      expect(ruleSpecProblems(asRuleSpec(spec))).toEqual([]);
    }
    expect(asRuleSpec(OPEN_ITEMS)).toEqual(OPEN_ITEMS);
    expect(stringifyJson(asRuleSpec(OPEN_ITEMS))).toBe(stringifyJson(OPEN_ITEMS));
  });

  it("fills out a new rule with the contract's defaults, a source of the first kind", () => {
    const blank = asRuleSpec({});
    expect([blank.period, blank.posting, blank.source]).toEqual([
      "source_date",
      "review",
      { kind: "match_differences", match_set_id: "" },
    ]);
    expect(ruleSpecProblems(blank)).toEqual(["noSource", "noAccount"]);
  });

  it("keeps only a kind's own fields when the source changes, and the match set between the two matching kinds", () => {
    const open = sourceOf("match_open_items", { kind: "match_differences", match_set_id: "t1" });
    expect(open).toEqual({ kind: "match_open_items", match_set_id: "t1", side: "a", older_than_days: 90, up_to_minor: {} });
    expect(sourceOf("match_differences", open)).toEqual({ kind: "match_differences", match_set_id: "t1" });
    expect(sourceOf("reconciliation_adjustments", open)).toEqual({ kind: "reconciliation_adjustments", profile_id: "" });
  });

  it("tells what the contract would refuse before saving", () => {
    const rule = asRuleSpec(OPEN_ITEMS);
    const open = rule.source.kind === "match_open_items" ? rule.source : undefined;
    if (open === undefined) throw new Error("an open-items rule");
    const broken: RuleSpec = {
      ...rule,
      source: { ...open, older_than_days: 0, up_to_minor: { usd: 0 } },
      period: "reconciliation_period",
      balancing_line: { ...rule.amount_line },
    };
    expect(ruleSpecProblems(broken)).toEqual(["days", "capCurrency", "capAmount", "periodNeedsAdjustments", "sameLine"]);
    // the same account with other dimensions is a reclass, and allowed
    const reclass = { ...rule, balancing_line: { account: "9999", dimensions: { psp: "stripe" }, values: {} } };
    expect(ruleSpecProblems(reclass)).toEqual([]);
  });

  it("says in words what a rule reads and the journal it makes", () => {
    const rule = OPEN_ITEMS as JournalRule;
    expect(sourceWords(rule, exponent)).toBe(
      "Items on side a of t1_orders_stripe still open 30 days after their date, " +
        "up to ¥500, $10.00 each; larger ones are left for a person",
    );
    expect(linesWords(rule)).toBe("sample_standard_journal: the amount to 9999, balanced against 1110 (psp: stripe)");
    expect(capsWords({ USD: 1000n }, exponent)).toBe("$10.00");
  });
});
