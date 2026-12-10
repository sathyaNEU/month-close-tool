/**
 * A match set's rules in words (Stage 15c): what a reader sees on a match set's page, and what the builders show
 * beside each condition. Expressions appear in their text form (`./expr`).
 */
import { t } from "../i18n/i18n";
import { printExpr } from "./expr";
import type { Condition, PassRule, TimingRule } from "./spec";

/** A number of days, business or calendar, with its noun in the right number. */
function days(count: number, unit: string): string {
  const business = unit === "business_days";
  if (count === 1) return t(business ? "matching.unit.businessDay" : "matching.unit.day");
  return t(business ? "matching.unit.businessDays" : "matching.unit.days", { count });
}

function percent(bps: number): string {
  return `${String(bps / 100)}%`;
}

/** One condition of a pass rule, in a sentence. */
export function conditionInWords(c: Condition): string {
  switch (c.condition) {
    case "key_equals":
      return t("matching.words.key", { left: printExpr(c.left), right: printExpr(c.right) });
    case "text": {
      const operands = { left: printExpr(c.left), right: printExpr(c.right) };
      if (c.op === "fuzzy") {
        return t("matching.words.fuzzy", {
          ...operands,
          algorithm: t(`matching.algorithm.${c.algorithm === "jaro_winkler" ? "jaro_winkler" : "levenshtein"}`),
          similarity: percent(c.min_similarity_bps ?? 0),
        });
      }
      if (c.op === "regex_extract_equals") {
        return t("matching.words.regex", { ...operands, pattern: c.pattern ?? "", group: c.group ?? 1 });
      }
      return t(`matching.words.text.${c.op as "equals"}`, { ...operands, length: c.min_needle_length ?? 4 });
    }
    case "date_window": {
      const calendar = c.calendar ? t("matching.words.calendar", { calendar: c.calendar }) : "";
      return t("matching.words.dates", {
        left: printExpr(c.left),
        right: printExpr(c.right),
        before: days(c.before, c.unit),
        after: days(c.after, c.unit),
        calendar,
      });
    }
    case "amount": {
      const operands = { left: printExpr(c.left), right: printExpr(c.right) };
      if (c.mode === "absolute") return t("matching.words.amountAbsolute", { ...operands, minor: c.absolute_minor ?? 0 });
      if (c.mode === "bps") return t("matching.words.amountBps", { ...operands, percent: percent(c.bps ?? 0) });
      if (c.mode === "bps_capped") {
        return t("matching.words.amountCapped", { ...operands, percent: percent(c.bps ?? 0), minor: c.cap_minor ?? 0 });
      }
      return t("matching.words.amountExact", operands);
    }
    case "sign":
      return t(`matching.words.sign.${c.mode === "opposite" ? "opposite" : c.mode === "absolute" ? "absolute" : "same"}`);
    case "currency":
      return c.mode === "fx_converted"
        ? t("matching.words.currencyFx", { percent: percent(c.tolerance_bps ?? 0) })
        : t("matching.words.currencyEqual");
    case "expression":
      return t("matching.words.expression", { expr: printExpr(c.expr) });
  }
}

/** What a pass rule does with what it finds: matches, or suggests for a person to confirm. */
export function ruleInWords(rule: PassRule): string {
  return t(rule.outcome === "auto" ? "matching.words.ruleAuto" : "matching.words.ruleSuggested", {
    kind: rule.kind,
    sides: rule.sides.join(t("matching.words.to")),
  });
}

/** A timing rule, in a sentence. */
export function timingInWords(rule: TimingRule): string {
  return t("matching.words.timing", {
    role: rule.role,
    when: printExpr(rule.when),
    days: days(rule.expected_clear_business_days, "business_days"),
    calendar: rule.calendar,
  });
}
