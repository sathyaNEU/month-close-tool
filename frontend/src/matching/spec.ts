/**
 * Match sets and data sources as the configuration API stores them (Stage 15c): the TypeScript side of
 * `close_contracts.config.match_set` and `close_contracts.config.data_source`. The server validates every version
 * it saves; the UI reads them with these shapes and builds drafts in them.
 */
import type { SideView } from "../api/types";
import type { Expr } from "./expr";

export type Role = "a" | "b" | "c";

export interface SourceBinding {
  role: Role;
  source_id: string;
  scope?: Expr | null;
}

export interface KeyEquals {
  condition: "key_equals";
  left: Expr;
  right: Expr;
}

export interface TextMatch {
  condition: "text";
  op: string;
  left: Expr;
  right: Expr;
  min_needle_length?: number;
  pattern?: string | null;
  group?: number;
  algorithm?: string | null;
  min_similarity_bps?: number | null;
}

export interface DateWindow {
  condition: "date_window";
  left: Expr;
  right: Expr;
  unit: string;
  before: number;
  after: number;
  calendar?: string | null;
}

export interface AmountTolerance {
  condition: "amount";
  left: Expr;
  right: Expr;
  mode: string;
  absolute_minor?: number;
  bps?: number;
  cap_minor?: number;
}

export interface SignRule {
  condition: "sign";
  mode: string;
}

export interface CurrencyRule {
  condition: "currency";
  mode: string;
  tolerance_bps?: number;
}

export interface ExpressionCondition {
  condition: "expression";
  expr: Expr;
}

export type Condition =
  | KeyEquals
  | TextMatch
  | DateWindow
  | AmountTolerance
  | SignRule
  | CurrencyRule
  | ExpressionCondition;

export interface Limits {
  max_candidates_per_item: number;
  max_block_pairs: number;
  subset_max_candidates: number;
  work_budget: number;
}

export interface PassRule {
  rule_id: string;
  name: string;
  kind: string;
  sides: Role[];
  outcome: string;
  ambiguity: string;
  allow_ambiguous_auto: boolean;
  conditions: Condition[];
  group_by: Expr[];
  limits: Limits;
}

export interface TimingRule {
  rule_id: string;
  role: Role;
  when: Expr;
  expected_clear_business_days: number;
  calendar: string;
}

export interface MatchSetSpec {
  match_set_id: string;
  name: string;
  kind: "matching" | "intercompany";
  entity_ids: string[];
  sources: SourceBinding[];
  pass_rules: PassRule[];
  timing_rules: TimingRule[];
  owners: { preparer: string; reviewer: string };
  schedule: { mode: string; at_utc?: string | null };
  manual_match?: ManualMatchSpec; // Stage 15b-2: a version from before has the defaults
  reason_codes?: ReasonCodeSpec[]; // Stage 15b-3
  reason_required?: CommandName[];
  exception_after_days?: number | null;
  workspace_columns?: WorkspaceColumns[]; // Stage 15d: what each side's grid shows first; none: the default
}

/** The item fields a side's grid in the workspace may show (Stage 15d), as the server lists them. */
export type WorkspaceField = NonNullable<SideView["columns"]>[number];

const FIELDS = {
  transaction_date: true,
  value_date: true,
  reference: true,
  reference_2: true,
  reference_3: true,
  description: true,
  counterparty: true,
  amount_minor: true,
  currency: true,
  status: true,
  text_1: true,
  text_2: true,
  text_3: true,
  text_4: true,
  text_5: true,
  text_6: true,
  number_1: true,
  number_2: true,
  number_3: true,
  number_4: true,
  date_1: true,
  date_2: true,
} satisfies Record<WorkspaceField, true>;

export const WORKSPACE_FIELDS = Object.keys(FIELDS) as WorkspaceField[];
export const DEFAULT_WORKSPACE_COLUMNS: readonly WorkspaceField[] = [
  "transaction_date",
  "reference",
  "description",
  "amount_minor",
  "currency",
  "status",
];

/** A side's columns in the workspace, in order. */
export interface WorkspaceColumns {
  role: Role;
  fields: WorkspaceField[];
}

export type CommandName = "confirm" | "reject" | "manual_match" | "unmatch" | "hold" | "release";

/** A reason a person gives for a command (Stage 15b-3), and the commands it is for. */
export interface ReasonCodeSpec {
  code: string;
  label: string;
  kinds: CommandName[];
}

/** What a person may match by hand in a match set, and when a second person approves it first (Stage 15b-2). */
export interface ManualMatchSpec {
  max_difference_minor: number;
  one_currency: boolean;
  second_person: "with_difference" | "always";
}

export const DEFAULT_MANUAL: ManualMatchSpec = { max_difference_minor: 0, one_currency: true, second_person: "with_difference" };

export interface DataSourceSpec {
  source_id: string;
  description: string;
  kind?: "table" | "upload"; // Stage 15e-1: a landing table, or files people upload (a version from before: table)
  landing_table: string;
  file_columns?: FileColumnSpec[]; // an upload source's file layout
  identity_key: string[];
  mapping: Record<string, Expr>;
  filter?: Expr | null;
  sign: string;
  incremental: { mode: string; column?: string | null; lookback_days: number };
}

/** A column of an upload source's file (Stage 15e-1): the name expressions use, its header in the file, its type,
 * and whether every row must give it. */
export interface FileColumnSpec {
  name: string;
  header: string;
  type: "text" | "amount" | "date" | "integer";
  required: boolean;
}

export const UPLOADS_TABLE = "landing.matching_uploads"; // where every upload source's rows land
export const UPLOAD_ENTITY = "entity_id"; // the column an upload source reads its rows' entity from

/** A version's specification, read as a match set: the server wrote it, so its shape holds. */
export function asMatchSet(spec: unknown): MatchSetSpec {
  return spec as MatchSetSpec;
}

/** A version's specification, read as a data source. */
export function asDataSource(spec: unknown): DataSourceSpec {
  return spec as DataSourceSpec;
}

export const NEW_LIMITS: Limits = {
  max_candidates_per_item: 50,
  max_block_pairs: 1_000_000,
  subset_max_candidates: 24,
  work_budget: 1_048_576,
};
