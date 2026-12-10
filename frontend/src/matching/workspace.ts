// The matching workspace (Stage 15d): each side's grid as a person sets it, the items query it makes, the columns it
// shows, what a person picked on each side, the view that keeps it, and commands on picked groups.

import type { MatchingItemQuery } from "../api/endpoints";
import type { BatchedCommand, MatchingItem, MemberRef, SideView, ViewSpec } from "../api/types";
import { DEFAULT_WORKSPACE_COLUMNS, type MatchSetSpec, type Role, type WorkspaceField } from "./spec";

export const PAGE_SIZE = 50; // a side's grid, a page at a time

/** A side as it opens: its open and held items, the oldest first, with the match set's columns. */
export function freshSide(role: Role): SideView {
  return { role, statuses: ["open", "held"], sort: "transaction_date", descending: false, columns: [] };
}

/** The columns a side's grid shows, in order: the view's, else the match set's, else the default. */
export function columnsOf(side: SideView, spec: Pick<MatchSetSpec, "workspace_columns"> | undefined): WorkspaceField[] {
  if (side.columns !== undefined && side.columns.length > 0) return [...side.columns];
  const configured = spec?.workspace_columns?.find((c) => c.role === side.role)?.fields;
  return configured !== undefined && configured.length > 0 ? [...configured] : [...DEFAULT_WORKSPACE_COLUMNS];
}

/** The items API's query for a side: its filters and sort, a page at a time. */
export function sideQuery(side: SideView, entityId: string, cursor?: string): MatchingItemQuery {
  return {
    entity_id: entityId,
    role: side.role,
    status: side.statuses ?? ["open", "held"],
    ...(side.currency ? { currency: side.currency } : {}),
    ...(side.from_date ? { from_date: side.from_date } : {}),
    ...(side.to_date ? { to_date: side.to_date } : {}),
    ...(side.min_amount === undefined || side.min_amount === null ? {} : { min_amount: side.min_amount }),
    ...(side.max_amount === undefined || side.max_amount === null ? {} : { max_amount: side.max_amount }),
    ...(side.reference ? { reference: side.reference } : {}),
    sort: side.sort,
    descending: side.descending,
    page_size: PAGE_SIZE,
    ...(cursor === undefined ? {} : { cursor }),
  };
}

/** How many of a side's filters narrow what it lists, beyond the open and held items it opens on. */
export function activeFilters(side: SideView): number {
  const statuses = [...(side.statuses ?? [])].sort().join(",");
  const set = [side.currency, side.from_date, side.to_date, side.reference].filter((v) => v !== undefined && v !== null && v !== "");
  const amounts = [side.min_amount, side.max_amount].filter((v) => v !== undefined && v !== null);
  return set.length + amounts.length + (statuses === "held,open" ? 0 : 1);
}

/** One side's picks: how many, and their total in each currency. */
export interface SidePicks {
  role: string;
  count: number;
  totals: { currency: string; amount: bigint }[];
}

/** What a person picked, side by side, in the match set's order of sides. */
export function picksBySide(
  items: readonly Pick<MatchingItem, "role" | "currency" | "amount_minor">[],
  roles: readonly string[],
): SidePicks[] {
  return roles.map((role) => {
    const mine = items.filter((i) => i.role === role);
    const byCurrency = new Map<string, bigint>();
    for (const item of mine) byCurrency.set(item.currency, (byCurrency.get(item.currency) ?? 0n) + item.amount_minor);
    const totals = [...byCurrency.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([currency, amount]) => ({ currency, amount }));
    return { role, count: mine.length, totals };
  });
}

/** The view that keeps the workspace as it is: each side's filters, sort and columns. */
export function viewOf(sides: readonly SideView[]): ViewSpec {
  return { sides: sides.map((side) => ({ ...side })) };
}

/** The sides a view opens, for the match set's sides: one the view doesn't name opens fresh. */
export function sidesOf(view: ViewSpec | undefined, roles: readonly Role[]): SideView[] {
  return roles.map((role) => view?.sides.find((s) => s.role === role) ?? freshSide(role));
}

export type GroupKind = "confirm" | "reject" | "unmatch";

/** Commands on picked groups, one per group, each naming the group's items as they are now. A group whose items
 * weren't found is left out, and named in ``missing``. */
export function groupCommands(
  kind: GroupKind,
  groupIds: readonly string[],
  members: readonly MemberRef[],
  reason: string,
  comment: string,
): { commands: BatchedCommand[]; missing: string[] } {
  const commands: BatchedCommand[] = [];
  const missing: string[] = [];
  for (const group of groupIds) {
    const items = members.filter((m) => m.group_id === group).map((m) => ({ item_id: m.item_id, item_version: m.item_version }));
    if (items.length === 0) {
      missing.push(group);
      continue;
    }
    commands.push({ kind, group_id: group, items, ...(reason === "" ? {} : { reason_code: reason }), comment });
  }
  return { commands, missing };
}
