// A journal rule as its builder edits it (Stage 16b-3, ADR-0041): read from any version with the contract's defaults,
// written back in the contract's shape (a source carries only its own kind's fields), and its problems told before
// the server tells them.

export const SOURCE_KINDS = ["match_differences", "match_open_items", "reconciliation_adjustments"] as const;
export type SourceKind = (typeof SOURCE_KINDS)[number];
export const PERIODS = ["source_date", "reconciliation_period", "first_open"] as const;
export type PeriodChoice = (typeof PERIODS)[number];
export const POSTINGS = ["review", "direct"] as const;
export type Posting = (typeof POSTINGS)[number];
export const SIDES = ["a", "b", "c"] as const;
export type Side = (typeof SIDES)[number];

export interface MatchDifferencesSpec {
  kind: "match_differences";
  match_set_id: string;
}
export interface MatchOpenItemsSpec {
  kind: "match_open_items";
  match_set_id: string;
  side: Side;
  older_than_days: number;
  up_to_minor: Record<string, number>;
}
export interface AdjustmentsSpec {
  kind: "reconciliation_adjustments";
  profile_id: string;
}
export type RuleSourceSpec = MatchDifferencesSpec | MatchOpenItemsSpec | AdjustmentsSpec;

export interface RuleLineSpec {
  account: string;
  dimensions: Record<string, string>;
  values: Record<string, string>;
}

export interface RuleSpec {
  rule_id: string;
  name: string;
  entity_id: string;
  owner: string;
  template_id: string;
  description: string;
  header: Record<string, string>;
  source: RuleSourceSpec;
  amount_line: RuleLineSpec;
  balancing_line: RuleLineSpec;
  period: PeriodChoice;
  posting: Posting;
}

const record = (value: unknown): Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
const text = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
const texts = (value: unknown): Record<string, string> =>
  Object.fromEntries(Object.entries(record(value)).flatMap(([k, v]) => (typeof v === "string" ? [[k, v]] : [])));
const whole = (value: unknown, fallback: number): number =>
  typeof value === "bigint" ? Number(value) : typeof value === "number" && Number.isInteger(value) ? value : fallback;
const amounts = (value: unknown): Record<string, number> =>
  Object.fromEntries(
    Object.entries(record(value)).flatMap(([k, v]) =>
      typeof v === "number" ? [[k, v]] : typeof v === "bigint" ? [[k, Number(v)]] : [],
    ),
  );
const one = <T extends string>(choices: readonly T[], value: unknown, fallback: T): T =>
  choices.find((c) => c === value) ?? fallback;

/** A source of ``kind``, keeping what the one before it had that this kind also takes (the match set, between the
 * two matching kinds). */
export function sourceOf(kind: SourceKind, from: unknown = {}): RuleSourceSpec {
  const s = record(from);
  if (kind === "reconciliation_adjustments") return { kind, profile_id: text(s.profile_id) };
  if (kind === "match_differences") return { kind, match_set_id: text(s.match_set_id) };
  return {
    kind,
    match_set_id: text(s.match_set_id),
    side: one(SIDES, s.side, "a"),
    older_than_days: whole(s.older_than_days, 90),
    up_to_minor: amounts(s.up_to_minor),
  };
}

function asLine(value: unknown): RuleLineSpec {
  const l = record(value);
  return { account: text(l.account), dimensions: texts(l.dimensions), values: texts(l.values) };
}

export function asRuleSpec(value: unknown): RuleSpec {
  const r = record(value);
  const source = record(r.source);
  return {
    rule_id: text(r.rule_id),
    name: text(r.name),
    entity_id: text(r.entity_id),
    owner: text(r.owner),
    template_id: text(r.template_id),
    description: text(r.description),
    header: texts(r.header),
    source: sourceOf(one(SOURCE_KINDS, source.kind, "match_differences"), source),
    amount_line: asLine(r.amount_line),
    balancing_line: asLine(r.balancing_line),
    period: one(PERIODS, r.period, "source_date"),
    posting: one(POSTINGS, r.posting, "review"),
  };
}

export type RuleSpecProblem =
  | "periodNeedsAdjustments"
  | "sameLine"
  | "noSource"
  | "noAccount"
  | "capCurrency"
  | "capAmount"
  | "days";

const CURRENCY = /^[A-Z]{3}$/;

/** What the contract would refuse, told before saving: each problem once, in the order the form shows them. */
export function ruleSpecProblems(spec: RuleSpec): RuleSpecProblem[] {
  const found: RuleSpecProblem[] = [];
  const s = spec.source;
  if ((s.kind === "reconciliation_adjustments" ? s.profile_id : s.match_set_id) === "") found.push("noSource");
  if (s.kind === "match_open_items") {
    if (s.older_than_days < 1 || s.older_than_days > 3650) found.push("days");
    const caps = Object.entries(s.up_to_minor);
    if (caps.some(([currency]) => !CURRENCY.test(currency))) found.push("capCurrency");
    if (caps.some(([, amount]) => !Number.isInteger(amount) || amount < 1)) found.push("capAmount");
  }
  if (spec.period === "reconciliation_period" && s.kind !== "reconciliation_adjustments") {
    found.push("periodNeedsAdjustments");
  }
  if (spec.amount_line.account === "" || spec.balancing_line.account === "") found.push("noAccount");
  const sameDimensions = (a: Record<string, string>, b: Record<string, string>): boolean => {
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every((k) => b[k] === a[k]);
  };
  if (
    spec.amount_line.account !== "" &&
    spec.amount_line.account === spec.balancing_line.account &&
    sameDimensions(spec.amount_line.dimensions, spec.balancing_line.dimensions)
  ) {
    found.push("sameLine");
  }
  return found;
}
