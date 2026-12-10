/**
 * What the match set builder does to a draft (Stage 15c), apart from the screen: a rule's kind and sides changed so the
 * rest of the rule still fits them, a side's role renamed through every expression that names it, and where in the
 * match set a problem the server found is, in words. The server checks every draft it saves; these keep a draft
 * reasonable while it is being built, and say plainly what the server said.
 */
import { t } from "../i18n/i18n";
import type { Expr } from "./expr";
import type { Condition, MatchSetSpec, PassRule, Role, TimingRule } from "./spec";
import { NEW_LIMITS } from "./spec";

export const SLUG = /^[a-z][a-z0-9_]{2,63}$/;
export const ENTITY = /^[A-Z0-9]{2,16}$/;
export const PRINCIPAL = /^[A-Za-z0-9._@-]{1,128}$/;

const CONDITION_KINDS = new Set(["key_equals", "text", "date_window", "amount", "sign", "currency", "expression"]);

/** The expression with every column of one side moved to another, as ``rename`` says: ``a.reference`` to ``c.reference``. */
export function renameSides(expr: Expr, rename: (role: string) => string): Expr {
  if ("col" in expr) {
    const dot = expr.col.indexOf(".");
    if (dot < 0) return expr;
    const role = expr.col.slice(0, dot);
    const to = rename(role);
    return to === role ? expr : { col: `${to}${expr.col.slice(dot)}` };
  }
  if ("fn" in expr) {
    const args = (expr as { args?: Expr[] }).args ?? [];
    return { fn: expr.fn, args: args.map((arg) => renameSides(arg, rename)) };
  }
  return expr;
}

function renameInCondition(c: Condition, rename: (role: string) => string): Condition {
  switch (c.condition) {
    case "expression":
      return { ...c, expr: renameSides(c.expr, rename) };
    case "sign":
    case "currency":
      return c;
    default:
      return { ...c, left: renameSides(c.left, rename), right: renameSides(c.right, rename) };
  }
}

/** The side whose items are grouped: the many side of a 1:M or M:1 rule, none for the other kinds. */
export function manySide(kind: string, sides: readonly Role[]): Role | undefined {
  if (kind === "1:M") return sides[1];
  if (kind === "M:1") return sides[0];
  return undefined;
}

/** The rule on other sides: each side's columns follow it, in the conditions and the grouping keys alike. */
export function withSides(rule: PassRule, sides: Role[]): PassRule {
  const rename = (role: string) => {
    const at = rule.sides.indexOf(role as Role);
    return at >= 0 ? (sides[at] ?? role) : role;
  };
  return {
    ...rule,
    sides,
    conditions: rule.conditions.map((c) => renameInCondition(c, rename)),
    group_by: rule.group_by.map((g) => renameSides(g, rename)),
  };
}

/** The rule as another kind: a self-netting rule has one side, which both operands of a condition read, and every
 * other kind two, the left operand reading the first and the right the second; only 1:M and M:1 group. */
export function withKind(rule: PassRule, kind: string, bound: readonly Role[]): PassRule {
  const first = rule.sides[0] ?? "a";
  if (kind === "self_net") {
    const second = rule.sides[1];
    const rename = (role: string) => (role === second ? first : role);
    return { ...rule, kind, sides: [first], conditions: rule.conditions.map((c) => renameInCondition(c, rename)), group_by: [] };
  }
  const second = rule.sides[1] ?? bound.find((r) => r !== first) ?? (first === "a" ? "b" : "a");
  const sides: Role[] = [first, second];
  const conditions =
    rule.sides.length === 1 // from one side to two: each right operand reads the new second side
      ? rule.conditions.map((c) =>
          "right" in c ? { ...c, right: renameSides(c.right, (role) => (role === first ? second : role)) } : c,
        )
      : rule.conditions;
  const was = manySide(rule.kind, rule.sides);
  const now = manySide(kind, sides);
  const group_by: Expr[] =
    now === undefined ? [] : now === was && rule.group_by.length > 0 ? rule.group_by : [{ col: `${now}.reference` }];
  return { ...rule, kind, sides, conditions, group_by };
}

/** The rule with another outcome or ambiguity policy: ambiguous automatic matches stay only where they may apply. */
export function withPolicy(rule: PassRule, change: { outcome?: string; ambiguity?: string }): PassRule {
  const next = { ...rule, ...change };
  const may = next.outcome === "auto" && next.ambiguity === "greedy_total_order";
  return { ...next, allow_ambiguous_auto: may && next.allow_ambiguous_auto };
}

/** The timing rule on another side, its condition following it. */
export function timingOnSide(rule: TimingRule, role: Role): TimingRule {
  return { ...rule, role, when: renameSides(rule.when, (r) => (r === rule.role ? role : r)) };
}

/** A new pass rule, numbered after the rules there are, between the first two sides. */
export function newRule(position: number, sides: readonly Role[], conditions: Condition[]): PassRule {
  return {
    rule_id: `rule_${String(position)}`,
    name: t("matching.builder.ruleName", { position }),
    kind: "1:1",
    sides: [sides[0] ?? "a", sides[1] ?? "b"],
    outcome: "auto",
    ambiguity: "unique_only",
    allow_ambiguous_auto: false,
    conditions,
    group_by: [],
    limits: NEW_LIMITS,
  };
}

/** A rule id no rule or timing rule of the match set has yet. */
export function freeRuleId(spec: MatchSetSpec, stem: string): string {
  const taken = new Set([...spec.pass_rules.map((r) => r.rule_id), ...spec.timing_rules.map((r) => r.rule_id)]);
  for (let n = 1; ; n += 1) {
    const id = `${stem}_${String(n)}`;
    if (!taken.has(id)) return id;
  }
}

/** Stage 16e: the numbered parts of the journaling definitions, in words. */
const JOURNALING_PARTS = {
  lookups: "journaling.where.lookup",
  identities: "journaling.where.identity",
  lines: "journaling.where.line",
  rows: "journaling.where.row",
  keys: "journaling.where.key",
  event_types: "journaling.where.eventType",
  amounts: "journaling.where.amount",
  attributes: "journaling.where.attribute",
} as const;

/** Where a problem the server found is, in words: "Pass rule 2, condition 1, left" for /pass_rules/1/conditions/0/left. */
export function whereInWords(path: string): string {
  // Stage 16e: a definition's problem names the event type it was checked for at the end, "(for PSP_FEE)": kept as is
  const bracket = / \(.*\)$/.exec(path);
  const suffix = bracket === null ? "" : bracket[0];
  const parts = path
    .slice(0, path.length - suffix.length)
    .split("/")
    .filter((p) => p !== "");
  const out: string[] = [];
  let afterCondition = false;
  for (let i = 0; i < parts.length; i += 1) {
    const part = parts[i] ?? "";
    const n = Number(parts[i + 1]);
    const numbered = /^\d+$/.test(parts[i + 1] ?? "");
    if (afterCondition && CONDITION_KINDS.has(part)) {
      afterCondition = false; // the kind the server read the condition as: the condition's number already says which
      continue;
    }
    afterCondition = false;
    if (numbered && part === "pass_rules") out.push(t("matching.where.rule", { n: n + 1 }));
    else if (numbered && part === "conditions") {
      out.push(t("matching.where.condition", { n: n + 1 }));
      afterCondition = true;
    } else if (numbered && part === "timing_rules") out.push(t("matching.where.timing", { n: n + 1 }));
    else if (numbered && part === "sources") out.push(t("matching.where.source", { n: n + 1 }));
    else if (numbered && part === "group_by") out.push(t("matching.where.groupKey", { n: n + 1 }));
    else if (numbered && part === "args") out.push(t("matching.where.argument", { n: n + 1 }));
    else if (numbered && part === "entity_ids") out.push(t("matching.where.entity", { n: n + 1 }));
    else if (numbered && part === "identity_key") out.push(t("matching.where.identity", { n: n + 1 }));
    else if (numbered && part in JOURNALING_PARTS) out.push(t(JOURNALING_PARTS[part as keyof typeof JOURNALING_PARTS], { n: n + 1 }));
    else if (!/^\d+$/.test(part)) out.push(part.replaceAll("_", " "));
    if (numbered) i += 1;
  }
  return (out.length === 0 ? t("matching.where.whole") : out.join(", ")) + suffix;
}

/** What is wrong with an id as typed, if anything (an empty one is the required field's own matter). */
export function slugProblem(id: string): string | undefined {
  return id === "" || SLUG.test(id) ? undefined : t("matching.builder.slugForm");
}

/** What is wrong with the match set's owners, if anything. */
export function ownersProblem(preparer: string, reviewer: string): { preparer?: string; reviewer?: string } {
  const out: { preparer?: string; reviewer?: string } = {};
  if (preparer !== "" && !PRINCIPAL.test(preparer)) out.preparer = t("matching.builder.principalForm");
  if (reviewer !== "" && !PRINCIPAL.test(reviewer)) out.reviewer = t("matching.builder.principalForm");
  if (preparer !== "" && preparer === reviewer) out.reviewer = t("matching.builder.sameOwner");
  return out;
}
