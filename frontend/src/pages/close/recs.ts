// Account reconciliations (Stage 8c): what the screens work out from a reconciliation, kept apart so it is tested.

import type { ReconItem, ReconRisk, ReconStatus, Reconciliation } from "../../api/types";

export const STATUSES: ReconStatus[] = ["open", "prepared", "reviewed", "certified"];
export const RISKS: ReconRisk[] = ["high", "medium", "low"];
export const AGE_BUCKETS: ReconItem["age_bucket"][] = ["0-30", "31-60", "61-90", "over-90"];

// The theme's colours (Stage 14, brand.ts): certified reads as done, prepared and reviewed as waiting on someone.
export const STATUS_COLOR: Record<ReconStatus, string> = {
  open: "gray",
  prepared: "blue",
  reviewed: "cyan",
  certified: "teal",
};

export const RISK_COLOR: Record<ReconRisk, string> = { high: "red", medium: "orange", low: "gray" };

/** Who the reconciliation waits on now: its preparer, reviewer or approver; nobody once it is certified. */
export function waitingOn(rec: Pick<Reconciliation, "status" | "preparer" | "reviewer" | "approver">): string | null {
  if (rec.status === "open") return rec.preparer;
  if (rec.status === "prepared") return rec.reviewer;
  if (rec.status === "reviewed") return rec.approver;
  return null;
}

/** How the unexplained difference stands: not known until both balances are in, then within the tolerance or not. */
export function differenceState(
  rec: Pick<Reconciliation, "unexplained_minor" | "within_tolerance">,
): "unknown" | "explained" | "within" | "outside" {
  if (rec.unexplained_minor === null || rec.within_tolerance === null) return "unknown";
  if (rec.unexplained_minor === 0n) return "explained";
  return rec.within_tolerance ? "within" : "outside";
}

/** Every account a reconciliation reconciles as one: its own, then its group's (Stage 17d-1). */
export function accountsOf(rec: Pick<Reconciliation, "account" | "group_accounts">): string[] {
  return [rec.account, ...rec.group_accounts];
}

/** The item kinds an entry form offers, with whether each needs the day it is expected to clear. */
export const ITEM_KINDS: { kind: ReconItem["kind"]; needsClearDate: boolean }[] = [
  { kind: "timing", needsClearDate: true },
  { kind: "adjustment", needsClearDate: false },
  { kind: "list_component", needsClearDate: false },
];
