// The journaling definitions in words (Stage 16e, ADR-0044): the period each journal books in, an account and a line,
// for the people who build and review the definitions. Expressions appear in their text form (matching/expr).

import type { ChartOfAccounts, JournalingSetup } from "../api/types";
import { t, type MessageKey } from "../i18n/i18n";
import { isExpr, printExpr } from "../matching/expr";
import { type AccountRefSpec, type DefinitionSpec, eventTypesByCode, type LineSpec } from "./journalingSpecs";

/** One source of an event type a definition covers, and the expression that dates its events: the journal's period
 * is that date's month. */
export interface PeriodSource {
  eventType: string;
  sourceId: string;
  table: string;
  date: string;
}

/** Where each journal a definition writes is dated: every source of every event type it covers. The codes that
 * aren't live event types are listed apart. */
export function periodSources(
  definition: Pick<DefinitionSpec, "event_types">,
  setup: JournalingSetup,
): { sources: PeriodSource[]; missing: string[] } {
  const known = eventTypesByCode(setup);
  const sources: PeriodSource[] = [];
  const missing: string[] = [];
  for (const code of definition.event_types) {
    const found = known.get(code);
    if (found === undefined) {
      missing.push(code);
      continue;
    }
    for (const s of found.sources) {
      const date: unknown = s.accounting_date; // an expression the server checked when it saved the event type
      sources.push({ eventType: code, sourceId: s.source_id, table: s.landing_table, date: isExpr(date) ? printExpr(date) : "" });
    }
  }
  return { sources, missing };
}

export function periodSourceWords(source: PeriodSource): string {
  return t("journaling.period.source", { eventType: source.eventType, table: source.table, date: source.date });
}

/** The rule every journal follows, with the period statuses that stop automated entries (the catalog's). */
export function periodRuleWords(stopped: readonly string[]): string {
  const statuses = stopped.map((s) => t(`period.${s}` as MessageKey).toLowerCase());
  return t("journaling.period.rule", { statuses: listWords(statuses) });
}

/** "a", "a or b", "a, b or c". */
function listWords(items: readonly string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} ${t("journaling.or")} ${items.at(-1) ?? ""}`;
}

/** An account and its name in the chart, where it has one. */
export function accountName(code: string, chart: ChartOfAccounts | null | undefined): string {
  const account = chart?.accounts.find((a) => a.code === code);
  return account === undefined ? code : `${code} ${account.name}`;
}

/** A line's account: one from the chart, or one looked up in a mapping by its keys. */
export function accountWords(ref: AccountRefSpec, chart: ChartOfAccounts | null | undefined): string {
  if (ref.mapping === null) return accountName(ref.account ?? "", chart);
  return t("journaling.words.mapped", { mapping: ref.mapping, keys: ref.keys.map((k) => printExpr(k)).join(", ") });
}

/** A line in a sentence: its side, account and amount, and when it is written. */
export function lineWords(line: LineSpec, chart: ChartOfAccounts | null | undefined): string {
  const said = t(line.side === "DR" ? "journaling.words.debit" : "journaling.words.credit", {
    account: accountWords(line.account, chart),
    amount: printExpr(line.amount),
  });
  return line.condition === null ? said : t("journaling.words.when", { line: said, condition: printExpr(line.condition) });
}
