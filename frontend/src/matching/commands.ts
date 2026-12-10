// People's commands on a match set's results (Stage 15b-2): what a selection of items allows, and what a match by
// hand would leave, figured as the server and the run figure it (close_contracts.matching_commands).

import type { MatchingCommandKind, MatchingItem } from "../api/types";
import type { CommandName, ManualMatchSpec, MatchSetSpec, ReasonCodeSpec } from "./spec";

export const NO_CURRENCY = "XXX"; // ISO 4217's code for no currency: a group across currencies

type Priced = Pick<MatchingItem, "role" | "amount_minor" | "currency">;
type ItemKind = Extract<MatchingCommandKind, "manual_match" | "hold" | "release">;

/** The statuses of the items each command on items takes. */
export const ITEM_TAKES: Record<ItemKind, readonly MatchingItem["status"][]> = {
  manual_match: ["open", "held", "in_transit"],
  hold: ["open", "in_transit"],
  release: ["held"],
};

const abs = (n: bigint) => (n < 0n ? -n : n);

/** A group matched by hand: the first side's total less the others', each as an absolute amount; within one side,
 * what its amounts net to. */
export function manualDifference(items: readonly Pick<Priced, "role" | "amount_minor">[]): bigint {
  const roles = [...new Set(items.map((i) => i.role))].sort();
  const total = (pick: (role: string) => boolean) =>
    items.filter((i) => pick(i.role)).reduce((sum, i) => sum + i.amount_minor, 0n);
  if (roles.length <= 1) return total(() => true);
  return abs(total((r) => r === roles[0])) - abs(total((r) => r !== roles[0]));
}

export interface ByHand {
  currency: string;
  currencies: string[];
  difference: bigint;
  refusal: "oneCurrency" | "beyond" | null; // why the match set's limits refuse it
  secondPerson: boolean; // a second person approves it first
}

/** What matching ``items`` by hand would leave, held to the match set's limits. */
export function byHand(items: readonly Priced[], limits: ManualMatchSpec): ByHand {
  const currencies = [...new Set(items.map((i) => i.currency))].sort();
  if (currencies.length > 1) {
    return {
      currency: NO_CURRENCY,
      currencies,
      difference: 0n,
      refusal: limits.one_currency ? "oneCurrency" : null,
      secondPerson: true, // its difference can't be figured: a second person looks at it
    };
  }
  const difference = manualDifference(items);
  return {
    currency: currencies[0] ?? NO_CURRENCY,
    currencies,
    difference,
    refusal: abs(difference) > BigInt(limits.max_difference_minor) ? "beyond" : null,
    secondPerson: difference !== 0n || limits.second_person === "always",
  };
}

/** Whether a command on items takes every one of ``items``: two or more for a match by hand. */
export function allows(kind: ItemKind, items: readonly Pick<MatchingItem, "status">[]): boolean {
  const least = kind === "manual_match" ? 2 : 1;
  return items.length >= least && items.length <= 200 && items.every((i) => ITEM_TAKES[kind].includes(i.status));
}

/** A reason code as the server takes one: a slug, or nothing. */
export function reasonProblem(code: string): boolean {
  return code !== "" && !/^[a-z][a-z0-9_]{2,63}$/.test(code);
}

type Reasons = Pick<MatchSetSpec, "reason_codes" | "reason_required">;

/** A match set's reasons for one command (Stage 15b-3): the codes it may give, and whether it must give one. A
 * version from before has none, and any slug is taken. */
export function reasonsFor(spec: Reasons | undefined, kind: CommandName): { codes: ReasonCodeSpec[]; required: boolean } {
  return {
    codes: (spec?.reason_codes ?? []).filter((r) => r.kinds.includes(kind)),
    required: (spec?.reason_required ?? []).includes(kind),
  };
}

/** A match set's reason codes as the builder changes them: a command must give a reason only while a code is for it,
 * as the server requires. */
export function withReasonCodes(spec: Reasons, codes: ReasonCodeSpec[]): Required<Reasons> {
  return { reason_codes: codes, reason_required: (spec.reason_required ?? []).filter((k) => codes.some((c) => c.kinds.includes(k))) };
}
