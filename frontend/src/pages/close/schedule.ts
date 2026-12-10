// Stage 17b: a reconciliation's schedule and the bank reconciliation's layout, worked out apart from the screens so
// they are tested. The server computes each line's remainder and state; this module only says them and adds up the
// bank layout from the reconciliation's balances and live items.

import type { ReconItem, ReconScheduleLine, ReconciliationDetail } from "../../api/types";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";

/** A schedule line's months in words: a prepaid line's term, or where an accrual stands. */
export function lineWords(line: ReconScheduleLine): string {
  if (line.kind === "prepaid") {
    const months = line.months ?? 1;
    return t(months === 1 ? "recs.line.prepaidOne" : "recs.line.prepaidWords", {
      months,
      starts: formatPeriod(line.starts),
      ends: formatPeriod(line.ends ?? line.starts),
    });
  }
  const accrued = formatPeriod(line.starts);
  if (line.settled_in !== null) return t("recs.line.settledWords", { accrued, settled: formatPeriod(line.settled_in) });
  const expected = formatPeriod(line.expected_by ?? line.starts);
  return t(line.overdue ? "recs.line.overdueWords" : "recs.line.openWords", { accrued, expected });
}

/** Where an accrual stands at the period's end, for its badge; null for a prepaid line. */
export function accrualState(line: ReconScheduleLine): "open" | "overdue" | "settled" | null {
  if (line.kind !== "accrual") return null;
  if (line.overdue) return "overdue";
  return line.open === true ? "open" : "settled";
}

/** The months a new line may name: from five years before the period to five after, as YYYY-MM. */
export function monthBounds(period: string): { min: string; max: string } {
  const year = Number(period.slice(0, 4));
  const month = period.slice(5, 7);
  return { min: `${String(year - 5)}-${month}`, max: `${String(year + 5)}-${month}` };
}

/** The classic bank reconciliation, from the statement's balance (the supporting balance) and the live items. */
export interface BankLayout {
  statement: bigint;
  inTransit: bigint; // timing items the books have and the bank doesn't yet: deposits in transit
  outstanding: bigint; // timing items the other way: payments not yet cleared, negative
  other: bigint; // list components, on the bank's side
  adjustedBank: bigint;
  books: bigint;
  notBooked: bigint; // adjustments: what the bank shows and the books don't yet
  adjustedBooks: bigint;
  difference: bigint; // the adjusted books less the adjusted bank: the unexplained difference
}

export function bankLayout(
  rec: Pick<ReconciliationDetail, "supporting_minor" | "gl_minor"> & { items: Pick<ReconItem, "kind" | "amount_minor" | "removed">[] },
): BankLayout | null {
  if (rec.supporting_minor === null || rec.gl_minor === null) return null;
  const live = rec.items.filter((item) => !item.removed);
  const sum = (keep: (item: Pick<ReconItem, "kind" | "amount_minor">) => boolean) =>
    live.filter(keep).reduce((total, item) => total + item.amount_minor, 0n);
  const inTransit = sum((item) => item.kind === "timing" && item.amount_minor > 0n);
  const outstanding = sum((item) => item.kind === "timing" && item.amount_minor < 0n);
  const other = sum((item) => item.kind === "list_component");
  const notBooked = sum((item) => item.kind === "adjustment");
  const adjustedBank = rec.supporting_minor + inTransit + outstanding + other;
  const adjustedBooks = rec.gl_minor - notBooked;
  return {
    statement: rec.supporting_minor,
    inTransit,
    outstanding,
    other,
    adjustedBank,
    books: rec.gl_minor,
    notBooked,
    adjustedBooks,
    difference: adjustedBooks - adjustedBank,
  };
}
