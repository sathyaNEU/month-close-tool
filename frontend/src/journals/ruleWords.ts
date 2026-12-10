// A journal rule in words (Stage 16b-3): what it reads, the journal it makes, how it is dated and posted, for the
// people who prepare and read the journals it makes.

import type { JournalRule } from "../api/types";
import { formatMoney } from "../i18n/format";
import { t } from "../i18n/i18n";

type Line = JournalRule["amount_line"];

/** The caps of an open-items rule, "USD 10.00, EUR 10.00", in each currency's minor units. The map's values arrive as
 * plain numbers (only fields named *_minor are read as BigInt), so either is taken. */
export function capsWords(caps: Record<string, bigint | number>, exponent: (currency: string) => number): string {
  return Object.entries(caps)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([currency, amount]) => formatMoney(BigInt(amount), currency, exponent(currency)))
    .join(", ");
}

export function sourceWords(rule: JournalRule, exponent: (currency: string) => number): string {
  const source = rule.source;
  switch (source.kind) {
    case "match_differences":
      return t("rules.source.match_differences", { matchSet: source.match_set_id });
    case "match_open_items": {
      const read = t("rules.source.match_open_items", {
        side: source.side,
        matchSet: source.match_set_id,
        days: source.older_than_days,
      });
      const caps = capsWords(source.up_to_minor, exponent);
      return caps === "" ? read : `${read}, ${t("rules.source.caps", { caps })}`;
    }
    case "reconciliation_adjustments":
      return t("rules.source.reconciliation_adjustments", { profile: source.profile_id });
  }
}

export function lineWords(line: Line): string {
  const dimensions = Object.entries(line.dimensions)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([dimension, value]) => `${dimension}: ${value}`)
    .join(", ");
  return dimensions === "" ? line.account : t("rules.lineDimensions", { account: line.account, dimensions });
}

export function linesWords(rule: JournalRule): string {
  return t("rules.lines", {
    template: rule.template_id,
    amount: lineWords(rule.amount_line),
    balancing: lineWords(rule.balancing_line),
  });
}
