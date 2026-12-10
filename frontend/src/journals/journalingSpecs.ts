// The journaling definitions as their builders edit them (Stage 16e, ADR-0044): event types, account mappings and
// automated journal definitions. Each is read from any version with the contract's defaults and kept in the contract's
// shape, so a version read and saved unchanged is the same JSON. What the contract would refuse, or the catalog and
// the live configuration rule out, is told as it is typed, at the path the server would name, before the server
// tells it. The server still checks every expression's types when it saves the draft.

import type { ChartOfAccounts, JournalingCatalog, JournalingField, JournalingSetup } from "../api/types";
import { type Expr, isExpr } from "../matching/expr";

export interface LookupSpec {
  alias: string;
  table: string;
  on: Record<string, Expr>; // each identity column of the table -> an expression over the source's row
}

export interface EventSourceSpec {
  source_id: string;
  landing_table: string;
  lookups: LookupSpec[];
  filter: Expr | null;
  mapping: Record<string, Expr>; // an event field -> an expression over the row and its lookups
}

export interface IdentitySpec {
  name: string;
  expr: Expr;
}

export interface EventTypeSpec {
  type_id: string;
  event_type: string;
  description: string;
  amounts: string[];
  attributes: string[];
  identities: IdentitySpec[];
  sources: EventSourceSpec[];
}

export type Side = "DR" | "CR";

/** A literal account, or a mapping and its key expressions: one or the other. */
export interface AccountRefSpec {
  account: string | null;
  mapping: string | null;
  keys: Expr[];
}

export interface LineSpec {
  line_id: string;
  condition: Expr | null;
  side: Side;
  account: AccountRefSpec;
  amount: Expr;
  dimensions: Record<string, Expr>;
  description: Expr | null;
}

export interface DefinitionSpec {
  definition_id: string;
  name: string;
  event_types: string[];
  condition: Expr | null;
  lines: LineSpec[];
}

export interface MappingRowSpec {
  match: string[];
  account: string;
}

export interface AccountMappingSpec {
  mapping_id: string;
  description: string;
  keys: string[];
  rows: MappingRowSpec[];
  default_account: string | null;
}

// The contract's forms (close_contracts.config.journaling): the catalog says the same, and the server checks them.
export const CONFIG_ID = /^[a-z][a-z0-9_]{2,63}$/;
export const EVENT_CODE = /^[A-Z][A-Z0-9_]{2,63}$/;
export const NAME = /^[a-z][a-z0-9_]{0,40}$/;
export const ACCOUNT = /^[A-Za-z0-9._-]{1,32}$/;
export const STANDARD_FIELDS = ["entity_id", "currency", "accounting_date", "program", "order_id", "seller_id"] as const;
export const REQUIRED_FIELDS = ["entity_id", "currency", "accounting_date"] as const;
export const UPLOADS = "landing.matching_uploads"; // matching's uploaded files: not events

const record = (value: unknown): Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const text = (value: unknown): string => (typeof value === "string" ? value : "");
const texts = (value: unknown): string[] => list(value).filter((v): v is string => typeof v === "string");
const orNull = (value: unknown): string | null => (typeof value === "string" ? value : null);
const expr = (value: unknown): Expr | null => (isExpr(value) ? value : null);
const exprs = (value: unknown): Record<string, Expr> =>
  Object.fromEntries(Object.entries(record(value)).flatMap(([k, v]) => (isExpr(v) ? [[k, v]] : [])));

/** An expression the person hasn't written yet: an empty column, which the server names as unknown. */
export const UNWRITTEN: Expr = { col: "" };

/** Whether an expression is still to be written. */
export const unwritten = (expr: Expr): boolean => "col" in expr && expr.col === "";

function asLookup(value: unknown): LookupSpec {
  const l = record(value);
  return { alias: text(l.alias), table: text(l.table), on: exprs(l.on) };
}

function asSource(value: unknown): EventSourceSpec {
  const s = record(value);
  return {
    source_id: text(s.source_id),
    landing_table: text(s.landing_table),
    lookups: list(s.lookups).map(asLookup),
    filter: expr(s.filter),
    mapping: exprs(s.mapping),
  };
}

export function asEventType(value: unknown): EventTypeSpec {
  const e = record(value);
  return {
    type_id: text(e.type_id),
    event_type: text(e.event_type),
    description: text(e.description),
    amounts: texts(e.amounts),
    attributes: texts(e.attributes),
    identities: list(e.identities).map((i) => ({ name: text(record(i).name), expr: expr(record(i).expr) ?? UNWRITTEN })),
    sources: list(e.sources).map(asSource),
  };
}

function asAccountRef(value: unknown): AccountRefSpec {
  const a = record(value);
  return { account: orNull(a.account), mapping: orNull(a.mapping), keys: list(a.keys).flatMap((k) => (isExpr(k) ? [k] : [])) };
}

function asLine(value: unknown): LineSpec {
  const l = record(value);
  return {
    line_id: text(l.line_id),
    condition: expr(l.condition),
    side: l.side === "CR" ? "CR" : "DR",
    account: asAccountRef(l.account),
    amount: expr(l.amount) ?? UNWRITTEN,
    dimensions: exprs(l.dimensions),
    description: expr(l.description),
  };
}

export function asDefinition(value: unknown): DefinitionSpec {
  const d = record(value);
  return {
    definition_id: text(d.definition_id),
    name: text(d.name),
    event_types: texts(d.event_types),
    condition: expr(d.condition),
    lines: list(d.lines).map(asLine),
  };
}

export function asMapping(value: unknown): AccountMappingSpec {
  const m = record(value);
  return {
    mapping_id: text(m.mapping_id),
    description: text(m.description),
    keys: texts(m.keys),
    rows: list(m.rows).map((r) => ({ match: texts(record(r).match), account: text(record(r).account) })),
    default_account: orNull(m.default_account),
  };
}

// ------------------------------------------------------------------------------------------------- what reads what

/** An event type's fields, in the contract's order: the standard ones, then its amounts and attributes. */
export function eventFields(spec: Pick<EventTypeSpec, "amounts" | "attributes">): string[] {
  return [...STANDARD_FIELDS, ...spec.amounts.map((a) => `amount_${a}`), ...spec.attributes.map((a) => `attr_${a}`)];
}

/** The columns a source's filter and mapping read: its table's, then each lookup's as ``<alias>_<column>``. */
export function sourceColumns(source: EventSourceSpec, catalog: JournalingCatalog): string[] {
  const columns = (table: string) => catalog.landing_tables.find((tb) => tb.table === table)?.columns ?? [];
  return [
    ...columns(source.landing_table).map((c) => c.name),
    ...source.lookups.flatMap((lk) => columns(lk.table).map((c) => `${lk.alias}_${c.name}`)),
  ];
}

/** A lookup into ``table``: each column of its identity key read from the source's column of the same name. */
export function lookupInto(table: string, alias: string, catalog: JournalingCatalog): LookupSpec {
  const key = catalog.landing_tables.find((tb) => tb.table === table)?.identity_key ?? [];
  return { alias, table, on: Object.fromEntries(key.map((column) => [column, { col: column }])) };
}

/** What a definition's expressions read: the fields every chosen event type has, then the event's code and the
 * policy switches. The server checks each expression against each event type. */
export function definitionFields(eventTypes: readonly string[], setup: JournalingSetup, catalog: JournalingCatalog): JournalingField[] {
  const byCode = eventTypesByCode(setup);
  const chosen = eventTypes.flatMap((code) => byCode.get(code) ?? []);
  const shared =
    chosen.length === 0
      ? catalog.event_fields
      : (chosen[0]?.fields ?? []).filter((f) => chosen.every((e) => e.fields.some((g) => g.name === f.name && g.type === f.type)));
  return [...shared, ...catalog.rule_fields];
}

/** The live event types by code. Where two share a code, the later by id is the one the server checks against. */
export function eventTypesByCode(setup: JournalingSetup): Map<string, JournalingSetup["event_types"][number]> {
  return new Map(setup.event_types.map((e) => [e.event_type, e]));
}

// ------------------------------------------------------------------------------------------------------ problems

export type ProblemKey =
  | "id"
  | "code"
  | "name"
  | "twice"
  | "required"
  | "noAmounts"
  | "noSources"
  | "unknownTable"
  | "notEvents"
  | "notLookedUp"
  | "lookupKey"
  | "unmapped"
  | "undeclared"
  | "noEventTypes"
  | "unknownEventType"
  | "fewLines"
  | "account"
  | "notInChart"
  | "notPostable"
  | "unknownMapping"
  | "keyCount"
  | "unknownDimension"
  | "noKeys"
  | "noRows"
  | "valueCount"
  | "rowTwice";

export interface Problem {
  path: string;
  key: ProblemKey;
}

/** The problem at ``path``, if any: the first, as the form shows one beside each field. */
export function problemAt(problems: readonly Problem[], path: string): ProblemKey | undefined {
  return problems.find((p) => p.path === path)?.key;
}

/** Each name of a list checked against ``form``, and named once; ``pathOf`` says where the i-th name is. */
function names(found: Problem[], values: readonly string[], pathOf: (i: string) => string, form: RegExp, key: ProblemKey): void {
  const seen = new Set<string>();
  values.forEach((value, i) => {
    if (!form.test(value)) found.push({ path: pathOf(String(i)), key });
    else if (seen.has(value)) found.push({ path: pathOf(String(i)), key: "twice" });
    seen.add(value);
  });
}

export function eventTypeProblems(spec: EventTypeSpec, catalog: JournalingCatalog): Problem[] {
  const found: Problem[] = [];
  if (!CONFIG_ID.test(spec.type_id)) found.push({ path: "/type_id", key: "id" });
  if (!EVENT_CODE.test(spec.event_type)) found.push({ path: "/event_type", key: "code" });
  if (spec.description.trim() === "") found.push({ path: "/description", key: "required" });
  if (spec.amounts.length === 0) found.push({ path: "/amounts", key: "noAmounts" });
  names(found, spec.amounts, (i) => `/amounts/${i}`, NAME, "name");
  names(found, spec.attributes, (i) => `/attributes/${i}`, NAME, "name");
  const declared = new Set(eventFields(spec));
  const tables = new Map(catalog.landing_tables.map((tb) => [tb.table, tb]));
  if (spec.sources.length === 0) found.push({ path: "/sources", key: "noSources" });
  names(found, spec.sources.map((s) => s.source_id), (i) => `/sources/${i}/source_id`, CONFIG_ID, "id");
  spec.sources.forEach((source, i) => {
    const at = `/sources/${String(i)}`;
    if (source.landing_table === "") found.push({ path: `${at}/landing_table`, key: "required" });
    else if (source.landing_table === UPLOADS) found.push({ path: `${at}/landing_table`, key: "notEvents" });
    else if (!tables.has(source.landing_table)) found.push({ path: `${at}/landing_table`, key: "unknownTable" });
    for (const field of REQUIRED_FIELDS) {
      if (!(field in source.mapping)) found.push({ path: `${at}/mapping/${field}`, key: "unmapped" });
    }
    for (const field of Object.keys(source.mapping)) {
      if (!declared.has(field)) found.push({ path: `${at}/mapping/${field}`, key: "undeclared" });
    }
    names(found, source.lookups.map((lk) => lk.alias), (j) => `${at}/lookups/${j}/alias`, NAME, "name");
    source.lookups.forEach((lookup, j) => {
      const where = `${at}/lookups/${String(j)}`;
      const target = tables.get(lookup.table);
      if (lookup.table === "") found.push({ path: `${where}/table`, key: "required" });
      else if (lookup.table === UPLOADS) found.push({ path: `${where}/table`, key: "notEvents" });
      else if (target === undefined) found.push({ path: `${where}/table`, key: "unknownTable" });
      else if (target.identity_key.length === 0) found.push({ path: `${where}/table`, key: "notLookedUp" });
      else if ([...Object.keys(lookup.on)].sort().join() !== [...target.identity_key].sort().join()) {
        found.push({ path: `${where}/on`, key: "lookupKey" });
      }
    });
  });
  names(found, spec.identities.map((i) => i.name), (k) => `/identities/${k}/name`, NAME, "name");
  return found;
}

/** An account's problem against the chart, if any: not in it, or inactive or not postable. */
export function accountProblem(code: string, chart: ChartOfAccounts | null | undefined): ProblemKey | undefined {
  if (!ACCOUNT.test(code)) return code === "" ? "required" : "account";
  if (chart === null || chart === undefined) return undefined;
  const account = chart.accounts.find((a) => a.code === code);
  if (account === undefined) return "notInChart";
  return !account.postable || account.status === "inactive" ? "notPostable" : undefined;
}

export function definitionProblems(spec: DefinitionSpec, setup: JournalingSetup): Problem[] {
  const found: Problem[] = [];
  if (!CONFIG_ID.test(spec.definition_id)) found.push({ path: "/definition_id", key: "id" });
  if (spec.name.trim() === "") found.push({ path: "/name", key: "required" });
  if (spec.event_types.length === 0) found.push({ path: "/event_types", key: "noEventTypes" });
  names(found, spec.event_types, (i) => `/event_types/${i}`, EVENT_CODE, "code");
  const known = eventTypesByCode(setup);
  spec.event_types.forEach((code, i) => {
    if (EVENT_CODE.test(code) && !known.has(code)) found.push({ path: `/event_types/${String(i)}`, key: "unknownEventType" });
  });
  if (spec.lines.length < 2) found.push({ path: "/lines", key: "fewLines" });
  names(found, spec.lines.map((l) => l.line_id), (i) => `/lines/${i}/line_id`, NAME, "name");
  const mappings = new Map(setup.mappings.map((m) => [m.mapping_id, m]));
  const dimensions = setup.dimensions === null ? null : new Set(setup.dimensions.dimensions.map((d) => d.code));
  spec.lines.forEach((line, i) => {
    const at = `/lines/${String(i)}`;
    if (unwritten(line.amount)) found.push({ path: `${at}/amount`, key: "required" });
    const ref = line.account;
    ref.keys.forEach((k, j) => {
      if (unwritten(k)) found.push({ path: `${at}/account/keys/${String(j)}`, key: "required" });
    });
    if (ref.mapping === null) {
      const problem = accountProblem(ref.account ?? "", setup.chart);
      if (problem !== undefined) found.push({ path: `${at}/account/account`, key: problem });
    } else {
      const mapping = mappings.get(ref.mapping);
      if (ref.mapping === "") found.push({ path: `${at}/account/mapping`, key: "required" });
      else if (mapping === undefined) found.push({ path: `${at}/account/mapping`, key: "unknownMapping" });
      else if (mapping.keys.length !== ref.keys.length) found.push({ path: `${at}/account/keys`, key: "keyCount" });
    }
    if (dimensions !== null) {
      for (const name of Object.keys(line.dimensions)) {
        if (!dimensions.has(name)) found.push({ path: `${at}/dimensions/${name}`, key: "unknownDimension" });
      }
    }
  });
  return found;
}

export function mappingProblems(spec: AccountMappingSpec, chart: ChartOfAccounts | null | undefined): Problem[] {
  const found: Problem[] = [];
  if (!CONFIG_ID.test(spec.mapping_id)) found.push({ path: "/mapping_id", key: "id" });
  if (spec.description.trim() === "") found.push({ path: "/description", key: "required" });
  if (spec.keys.length === 0) found.push({ path: "/keys", key: "noKeys" });
  spec.keys.forEach((key, i) => {
    if (key.trim() === "") found.push({ path: `/keys/${String(i)}`, key: "required" });
  });
  if (spec.rows.length === 0) found.push({ path: "/rows", key: "noRows" });
  const seen = new Set<string>();
  const checked = new Map<string, ProblemKey | undefined>(); // an account checked once, however many rows name it
  spec.rows.forEach((row, i) => {
    const at = `/rows/${String(i)}`;
    if (row.match.length !== spec.keys.length) found.push({ path: `${at}/match`, key: "valueCount" });
    const combination = JSON.stringify(row.match);
    if (seen.has(combination)) found.push({ path: `${at}/match`, key: "rowTwice" });
    seen.add(combination);
    if (!checked.has(row.account)) checked.set(row.account, accountProblem(row.account, chart));
    const problem = checked.get(row.account);
    if (problem !== undefined) found.push({ path: `${at}/account`, key: problem });
  });
  if (spec.default_account !== null) {
    const problem = accountProblem(spec.default_account, chart);
    if (problem !== undefined) found.push({ path: "/default_account", key: problem });
  }
  return found;
}
