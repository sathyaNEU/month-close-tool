import { describe, expect, it } from "vitest";

import sources from "../../../libs/contracts/src/close_contracts/schemas/default_data_sources.schema.json";
import templates from "../../../libs/contracts/src/close_contracts/schemas/template_match_sets.schema.json";
import { type Expr, ExprSyntaxError, isExpr, parseExpr, printExpr } from "./expr";

/** Every expression in the contracts' snapshots of the template match sets and the default data sources. */
function corpus(): Expr[] {
  const found: Expr[] = [];
  const walk = (value: unknown): void => {
    if (isExpr(value)) {
      found.push(value);
      return;
    }
    if (Array.isArray(value)) value.forEach(walk);
    else if (typeof value === "object" && value !== null) Object.values(value).forEach(walk);
  };
  walk(templates);
  walk(sources);
  return found;
}

describe("the rule language in words", () => {
  it("round-trips every expression of the templates and the default sources exactly", () => {
    const all = corpus();
    expect(all.length).toBeGreaterThan(200);
    for (const expr of all) expect(parseExpr(printExpr(expr))).toEqual(expr);
  });

  it("reads the common forms as people write them", () => {
    expect(parseExpr("coalesce(b.reference_2, b.reference)")).toEqual({
      fn: "coalesce",
      args: [{ col: "b.reference_2" }, { col: "b.reference" }],
    });
    expect(parseExpr("  upper( description )")).toEqual({ fn: "upper", args: [{ col: "description" }] });
    expect(parseExpr("'it''s'")).toEqual({ lit: "it's", type: "string" });
    expect(parseExpr("-12")).toEqual({ lit: -12, type: "bigint" });
    expect(parseExpr("0.0125")).toEqual({ lit: "0.0125", type: "decimal" });
    expect(parseExpr("true")).toEqual({ lit: true, type: "boolean" });
    expect(parseExpr("'2026-09-30' as date")).toEqual({ lit: "2026-09-30", type: "date" });
    expect(parseExpr("null as decimal")).toEqual({ lit: null, type: "decimal" });
    expect(parseExpr("today()")).toEqual({ fn: "today", args: [] });
    expect(parseExpr('a."null"')).toEqual({ col: "a.null" });
  });

  it("writes every literal so that it reads back the same", () => {
    const literals: Expr[] = [
      { lit: "5", type: "decimal" },
      { lit: 5, type: "decimal" },
      { lit: "x", type: "bigint" },
      { lit: true, type: "string" },
      { lit: null, type: "string" },
      { lit: "2026-09-30T12:00:00Z", type: "timestamp" },
      { col: "true" },
    ];
    for (const expr of literals) expect(parseExpr(printExpr(expr))).toEqual(expr);
    expect(printExpr({ lit: "5", type: "decimal" })).toBe("'5' as decimal");
    expect(printExpr({ col: "true" })).toBe('"true"');
  });

  it("says where a text stops making sense", () => {
    const fails = (text: string, message: RegExp): void => {
      expect(() => parseExpr(text)).toThrow(ExprSyntaxError);
      expect(() => parseExpr(text)).toThrow(message);
    };
    fails("", /an expression is needed/);
    fails("upper(a.description", /expected \)/);
    fails("'open", /never ends/);
    fails("null", /needs its type/);
    fails("'x' as money", /not a type: money/);
    fails("a.amount_minor b", /unexpected text/);
    fails("Upper(x)", /lower case/);
  });
});
