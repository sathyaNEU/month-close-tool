// A daily reconciliation's days (Stage 17d-3): what each day shows, and whether its preparer may explain it now.

import type { ReconDay } from "../../api/types";

/** What a day shows: done by the matched rule or by its preparer, open, not read yet, or read before it ended. */
export type DayState = "certified" | "explained" | "open" | "unread" | "notEnded";

export const DAY_STATES: readonly DayState[] = ["certified", "explained", "open", "notEnded", "unread"];

export function dayState(day: ReconDay): DayState {
  if (day.status === "certified") return "certified";
  if (day.status === "explained") return "explained";
  if (day.gl_minor === null) return "unread";
  return day.reached ? "open" : "notEnded";
}

/** The days counted by what they show. */
export function dayCounts(days: readonly ReconDay[]): Record<DayState, number> {
  const out: Record<DayState, number> = { certified: 0, explained: 0, open: 0, unread: 0, notEnded: 0 };
  for (const day of days) out[dayState(day)] += 1;
  return out;
}

/** Whether the preparer may explain the day now: an open day read after it ended, while the reconciliation takes
 * changes; a match set's day once its items were read (a bank day's statement balance comes with the explanation). */
export function explainable(day: ReconDay, editable: boolean, bank: boolean): boolean {
  return (
    editable &&
    day.status === "open" &&
    day.reached &&
    day.gl_minor !== null &&
    (bank || day.supporting_minor !== null)
  );
}

/** Why the matched rule left an open day open, when it said. */
export function ruleReason(day: ReconDay): string | null {
  const evidence: Record<string, unknown> | null = day.evidence;
  const reason = evidence?.reason;
  return day.status === "open" && typeof reason === "string" ? reason : null;
}
