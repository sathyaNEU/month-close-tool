// The journal templates' and the approval matrix's specifications as their builders edit them (Stage 16a): their
// shapes as the contracts define them (close_contracts.config.journal_workflow), filled out from whatever a version
// holds, and the problems a builder can tell before the server does. The server checks everything again on save.

export const COLUMN_TYPES = ["string", "date", "decimal", "integer", "boolean"] as const;
export type ColumnType = (typeof COLUMN_TYPES)[number];
export const ACCOUNT_TYPES = ["asset", "liability", "equity", "revenue", "expense"] as const;
export type AccountType = (typeof ACCOUNT_TYPES)[number];
export const RISK_FACTORS = [
  "seldom_used_account",
  "infrequent_preparer",
  "period_end_thin_description",
  "sensitive_account",
  "round_amount",
] as const;
export type RiskFactor = (typeof RISK_FACTORS)[number];
// Names a template column can't take: the journal has them itself.
export const RESERVED_HEADER: ReadonlySet<string> = new Set(
  ["entity_id", "template_id", "accounting_date", "description", "header", "lines", "currency", "number"],
);
export const RESERVED_LINE: ReadonlySet<string> = new Set(
  ["account", "side", "amount_minor", "dimensions", "description", "values", "line_no"],
);
const NAME = /^[a-z][a-z0-9_]{0,40}$/;
const SLUG = /^[a-z][a-z0-9_]{2,63}$/;
const CURRENCY = /^[A-Z]{3}$/;

export interface ColumnSpec {
  column_id: string;
  label: string;
  data_type: ColumnType;
  required: boolean;
  read_only: boolean;
  default: string | null;
  allowed_values: string[];
  max_length: number;
  non_negative: boolean;
}

export interface TemplateSpec {
  template_id: string;
  name: string;
  description: string;
  header_columns: ColumnSpec[];
  line_columns: ColumnSpec[];
  allowed_accounts: { account_types: AccountType[]; ranges: { first: string; last: string }[]; codes: string[] };
  max_lines: number;
  attachment_required_from_minor: bigint | null;
  min_description_length: number;
  auto_reverse: boolean;
  currencies: string[];
}

export interface ThresholdSpec {
  currency: string;
  level_2_from_minor: bigint;
  level_3_from_minor: bigint;
}

export interface RoutingRuleSpec {
  rule_id: string;
  entities: string[];
  templates: string[];
  accounts: string[];
  amount_from_minor: Record<string, number>;
  header: Record<string, string[]>;
  min_levels: 1 | 2 | 3;
}

export interface MatrixSpec {
  matrix_id: string;
  thresholds: ThresholdSpec[];
  rules: RoutingRuleSpec[];
  risk: {
    version: number;
    weights: Record<RiskFactor, number>;
    level_2_from: number;
    level_3_from: number;
    seldom_used_days: number;
    infrequent_preparer_below: number;
    infrequent_preparer_days: number;
    period_end_days: number;
    thin_description_below: number;
    round_amount_minor: bigint;
    sensitive_accounts: string[];
  };
  reminders: { first_after_hours: number; repeat_every_hours: number; escalate_after: number };
  bypass: { recurring: boolean; reversals: boolean; rules: boolean; up_to_minor: Record<string, number> };
}

// ---------------------------------------------------------------------------------------------- reading a version

const record = (value: unknown): Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const strings = (value: unknown): string[] => list(value).filter((v): v is string => typeof v === "string");
const text = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
const flag = (value: unknown, fallback = false): boolean => (typeof value === "boolean" ? value : fallback);
const whole = (value: unknown, fallback: number): number =>
  typeof value === "bigint" ? Number(value) : typeof value === "number" && Number.isInteger(value) ? value : fallback;
const minor = (value: unknown, fallback: bigint): bigint =>
  typeof value === "bigint" ? value : typeof value === "number" && Number.isInteger(value) ? BigInt(value) : fallback;
const amounts = (value: unknown): Record<string, number> =>
  Object.fromEntries(Object.entries(record(value)).flatMap(([k, v]) => (typeof v === "number" ? [[k, v]] : [])));

export function asColumn(value: unknown): ColumnSpec {
  const c = record(value);
  const type = COLUMN_TYPES.find((ct) => ct === c.data_type) ?? "string";
  return {
    column_id: text(c.column_id),
    label: text(c.label),
    data_type: type,
    required: flag(c.required),
    read_only: flag(c.read_only),
    default: typeof c.default === "string" ? c.default : null,
    allowed_values: strings(c.allowed_values),
    max_length: whole(c.max_length, 500),
    non_negative: flag(c.non_negative),
  };
}

export function newColumn(): ColumnSpec {
  return asColumn({});
}

export function asTemplate(value: unknown): TemplateSpec {
  const s = record(value);
  const accounts = record(s.allowed_accounts);
  return {
    template_id: text(s.template_id),
    name: text(s.name),
    description: text(s.description),
    header_columns: list(s.header_columns).map(asColumn),
    line_columns: list(s.line_columns).map(asColumn),
    allowed_accounts: {
      account_types: strings(accounts.account_types).filter((v): v is AccountType => ACCOUNT_TYPES.some((a) => a === v)),
      ranges: list(accounts.ranges).map((r) => ({ first: text(record(r).first), last: text(record(r).last) })),
      codes: strings(accounts.codes),
    },
    max_lines: whole(s.max_lines, 500),
    attachment_required_from_minor:
      s.attachment_required_from_minor === null || s.attachment_required_from_minor === undefined
        ? null
        : minor(s.attachment_required_from_minor, 0n),
    min_description_length: whole(s.min_description_length, 1),
    auto_reverse: flag(s.auto_reverse),
    currencies: strings(s.currencies),
  };
}

const LEVELS = [1, 2, 3] as const;

function asRule(value: unknown): RoutingRuleSpec {
  const r = record(value);
  const levels = whole(r.min_levels, 2);
  return {
    rule_id: text(r.rule_id),
    entities: strings(r.entities),
    templates: strings(r.templates),
    accounts: strings(r.accounts),
    amount_from_minor: amounts(r.amount_from_minor),
    header: Object.fromEntries(Object.entries(record(r.header)).map(([k, v]) => [k, strings(v)])),
    min_levels: LEVELS.find((l) => l === levels) ?? 2,
  };
}

export function newRule(): RoutingRuleSpec {
  return asRule({});
}

export function asMatrix(value: unknown): MatrixSpec {
  const s = record(value);
  const risk = record(s.risk);
  const weights = record(risk.weights);
  const reminders = record(s.reminders);
  const bypass = record(s.bypass);
  return {
    matrix_id: text(s.matrix_id),
    thresholds: list(s.thresholds).map((t) => {
      const row = record(t);
      return {
        currency: text(row.currency),
        level_2_from_minor: minor(row.level_2_from_minor, 1n),
        level_3_from_minor: minor(row.level_3_from_minor, 1n),
      };
    }),
    rules: list(s.rules).map(asRule),
    risk: {
      version: whole(risk.version, 1),
      weights: Object.fromEntries(RISK_FACTORS.map((f) => [f, whole(weights[f], 0)])) as Record<RiskFactor, number>,
      level_2_from: whole(risk.level_2_from, 40),
      level_3_from: whole(risk.level_3_from, 70),
      seldom_used_days: whole(risk.seldom_used_days, 90),
      infrequent_preparer_below: whole(risk.infrequent_preparer_below, 3),
      infrequent_preparer_days: whole(risk.infrequent_preparer_days, 90),
      period_end_days: whole(risk.period_end_days, 3),
      thin_description_below: whole(risk.thin_description_below, 20),
      round_amount_minor: minor(risk.round_amount_minor, 100_000n),
      sensitive_accounts: strings(risk.sensitive_accounts),
    },
    reminders: {
      first_after_hours: whole(reminders.first_after_hours, 24),
      repeat_every_hours: whole(reminders.repeat_every_hours, 24),
      escalate_after: whole(reminders.escalate_after, 2),
    },
    bypass: {
      recurring: flag(bypass.recurring),
      reversals: flag(bypass.reversals),
      rules: flag(bypass.rules), // Stage 16b: a journal rule's journal, when the rule posts directly
      up_to_minor: amounts(bypass.up_to_minor),
    },
  };
}

// ---------------------------------------------------------------------------------------------- problems

export type ColumnProblem = "id" | "reserved" | "twice" | "label" | "default";

/** Each column's first problem, by its place: an id the contract refuses, one the journal has itself, an id twice,
 * no label, or a read-only column without the default it shows. */
export function columnProblems(columns: readonly ColumnSpec[], reserved: ReadonlySet<string>): Map<number, ColumnProblem> {
  const out = new Map<number, ColumnProblem>();
  const seen = new Map<string, number>();
  columns.forEach((c, i) => {
    const earlier = seen.get(c.column_id);
    if (!NAME.test(c.column_id)) out.set(i, "id");
    else if (reserved.has(c.column_id)) out.set(i, "reserved");
    else if (earlier !== undefined) out.set(i, "twice");
    else if (c.label.trim() === "") out.set(i, "label");
    else if (c.read_only && (c.default ?? "") === "") out.set(i, "default");
    if (earlier === undefined) seen.set(c.column_id, i);
  });
  return out;
}

/** Whether a template's id reads as the contract's slug. */
export const slugOk = (id: string): boolean => SLUG.test(id);

export type RuleProblem = "id" | "twice" | "headerColumn" | "headerValues" | "currency";

/** Each routing rule's first problem, by its place. */
export function ruleProblems(rules: readonly RoutingRuleSpec[]): Map<number, RuleProblem> {
  const out = new Map<number, RuleProblem>();
  const seen = new Set<string>();
  rules.forEach((r, i) => {
    if (!NAME.test(r.rule_id)) out.set(i, "id");
    else if (seen.has(r.rule_id)) out.set(i, "twice");
    else if (Object.keys(r.header).some((column) => !NAME.test(column))) out.set(i, "headerColumn");
    else if (Object.values(r.header).some((values) => values.length === 0)) out.set(i, "headerValues");
    else if (Object.keys(r.amount_from_minor).some((currency) => !CURRENCY.test(currency))) out.set(i, "currency");
    seen.add(r.rule_id);
  });
  return out;
}

/** The thresholds' problems: a currency twice, or level 3 starting below level 2, by row. */
export function thresholdProblems(rows: readonly ThresholdSpec[]): Map<number, "twice" | "order" | "currency"> {
  const out = new Map<number, "twice" | "order" | "currency">();
  const seen = new Set<string>();
  rows.forEach((row, i) => {
    if (!CURRENCY.test(row.currency)) out.set(i, "currency");
    else if (seen.has(row.currency)) out.set(i, "twice");
    else if (row.level_3_from_minor < row.level_2_from_minor) out.set(i, "order");
    seen.add(row.currency);
  });
  return out;
}
