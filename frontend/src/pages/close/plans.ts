// Stage 17c-1: a required adjustment's action plan, worked out apart from the screens so it is tested.

import type { ReconActionPlan, ReconItem } from "../../api/types";
import { formatDate } from "../../i18n/format";
import { t } from "../../i18n/i18n";

/** The plan an item shows: its open plan, or else the one closed last. */
export function planOf<P extends Pick<ReconActionPlan, "item_id" | "status" | "created_at">>(
  plans: P[],
  itemId: string,
): P | undefined {
  const mine = plans.filter((plan) => plan.item_id === itemId);
  return mine.find((plan) => plan.status === "open") ?? mine.at(-1);
}

/** Whether an item may be given a plan now: an adjustment still listed, not linked to its journal. */
export function plannable(item: Pick<ReconItem, "kind" | "removed" | "journal_id">): boolean {
  return item.kind === "adjustment" && !item.removed && item.journal_id === null;
}

/** Who may mark a plan done: its owner, or the reconciliation's preparer, while it is open. */
export function finishable(plan: Pick<ReconActionPlan, "status" | "owner">, preparer: string, me: string): boolean {
  return plan.status === "open" && (me === plan.owner || me === preparer);
}

/** A plan's state in words: due by a date, overdue since one, or how it was closed. */
export function planState(plan: Pick<ReconActionPlan, "status" | "due_on" | "overdue" | "closed_at">): string {
  if (plan.status === "open") {
    return t(plan.overdue ? "recs.plan.overdueSince" : "recs.plan.dueBy", { date: formatDate(plan.due_on) });
  }
  const on = plan.closed_at === null ? "" : formatDate(plan.closed_at.slice(0, 10));
  return t(`recs.plan.closed.${plan.status}`, { date: on });
}
