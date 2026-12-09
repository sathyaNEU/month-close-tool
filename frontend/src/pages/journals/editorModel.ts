// The journal editor's rules, apart from its screen (Stage 9a): what a template allows, what a line needs, the
// totals, and the draft the API takes. The server checks all of it again; these are for saying so while typing.

import type { Issue } from "../../api/problem";
import type { Account, Column, Dimension, Journal, JournalDraft, JournalSetup, JournalTemplate } from "../../api/types";
import { amountInput, parseAmount } from "../../i18n/format";
import { t } from "../../i18n/i18n";

export interface LineState {
  key: string;
  account: string;
  debit: string;
  credit: string;
  description: string;
  dimensions: Record<string, string>;
  values: Record<string, string>;
}

export interface FormState {
  entity: string;
  template: string;
  date: string;
  description: string;
  currency: string; // "" for the entity's functional currency
  header: Record<string, string>;
  lines: LineState[];
}

/** Field errors, keyed like the server's issue paths: "description", "lines.0.account", "header.accrual_type". */
export type FieldErrors = Record<string, string>;

let counter = 0;
export function blankLine(): LineState {
  counter += 1;
  return { key: `line-${counter}`, account: "", debit: "", credit: "", description: "", dimensions: {}, values: {} };
}

export function blankForm(entity: string, template: string, date: string): FormState {
  return { entity, template, date, description: "", currency: "", header: {}, lines: [blankLine(), blankLine()] };
}

export function fromJournal(journal: Journal, exponent: number): FormState {
  return {
    entity: journal.entity_id,
    template: journal.template_id,
    date: journal.accounting_date,
    description: journal.description,
    currency: journal.currency === journal.functional_currency ? "" : journal.currency,
    header: Object.fromEntries(Object.entries(journal.header).map(([k, v]) => [k, String(v)])),
    lines: journal.lines.map((line) => ({
      ...blankLine(),
      account: line.account,
      debit: line.side === "DR" ? amountInput(line.amount_minor, exponent) : "",
      credit: line.side === "CR" ? amountInput(line.amount_minor, exponent) : "",
      description: line.description ?? "",
      dimensions: { ...line.dimensions },
      values: Object.fromEntries(Object.entries(line.values).map(([k, v]) => [k, String(v)])),
    })),
  };
}

export function templateOf(setup: JournalSetup | undefined, id: string): JournalTemplate | undefined {
  return setup?.templates.find((tv) => tv.template.template_id === id)?.template;
}

/** The accounts a template's journals may use in the entity: active, postable, and allowed by the template. */
export function allowedAccounts(setup: JournalSetup, template: JournalTemplate | undefined, entity: string): Account[] {
  const rule = template?.allowed_accounts;
  const open = rule === undefined || (rule.account_types.length === 0 && rule.ranges.length === 0 && rule.codes.length === 0);
  return setup.chart.accounts.filter(
    (a) =>
      a.status === "active" &&
      a.postable &&
      (a.entities.length === 0 || a.entities.includes(entity)) &&
      (open ||
        rule.account_types.includes(a.account_type) ||
        rule.codes.includes(a.code) ||
        rule.ranges.some((r) => r.first <= a.code && a.code <= r.last)),
  );
}

/** The dimensions an account's lines must carry. */
export function requiredDimensions(setup: JournalSetup, account: Account | undefined): Dimension[] {
  if (account === undefined) return [];
  return (setup.dimensions?.dimensions ?? []).filter(
    (d) => d.required_on.includes(account.account_type) || d.required_accounts.includes(account.code),
  );
}

export interface Totals {
  debits: bigint;
  credits: bigint;
}

export function totals(lines: LineState[], exponent: number): Totals {
  let debits = 0n;
  let credits = 0n;
  for (const line of lines) {
    debits += parseAmount(line.debit, exponent) ?? 0n;
    credits += parseAmount(line.credit, exponent) ?? 0n;
  }
  return { debits, credits };
}

function columnProblem(column: Column, value: string): string | undefined {
  if (value === "") return column.required ? t("editor.required") : undefined;
  if (column.allowed_values.length > 0 && !column.allowed_values.includes(value)) return t("editor.required");
  return undefined;
}

/** What to fix before saving, as far as the screen can tell. */
export function validate(form: FormState, setup: JournalSetup, exponent: number): FieldErrors {
  const errors: FieldErrors = {};
  const template = templateOf(setup, form.template);
  if (template === undefined) errors.template_id = t("editor.required");
  if (form.date === "") errors.accounting_date = t("editor.required");
  const min = template?.min_description_length ?? 1;
  if (form.description.trim().length < min) errors.description = t("editor.tooShort", { min });
  for (const column of template?.header_columns ?? []) {
    const problem = columnProblem(column, form.header[column.column_id] ?? "");
    if (problem !== undefined) errors[`header.${column.column_id}`] = problem;
  }
  const accounts = new Map(setup.chart.accounts.map((a) => [a.code, a]));
  const used = form.lines.filter((l) => l.account !== "" || l.debit !== "" || l.credit !== "");
  if (used.length < 2) errors.lines = t("editor.needsLines");
  form.lines.forEach((line, i) => {
    if (line.account === "" && line.debit === "" && line.credit === "") return; // an empty row is left out
    if (line.account === "") errors[`lines.${i}.account`] = t("editor.required");
    const debit = line.debit === "" ? null : parseAmount(line.debit, exponent);
    const credit = line.credit === "" ? null : parseAmount(line.credit, exponent);
    if (line.debit !== "" && (debit === null || debit <= 0n)) errors[`lines.${i}.debit`] = t("editor.invalidAmount", { digits: exponent });
    if (line.credit !== "" && (credit === null || credit <= 0n)) errors[`lines.${i}.credit`] = t("editor.invalidAmount", { digits: exponent });
    if ((line.debit === "") === (line.credit === "")) errors[`lines.${i}.debit`] = t("editor.oneSide");
    for (const d of requiredDimensions(setup, accounts.get(line.account))) {
      if ((line.dimensions[d.code] ?? "") === "") errors[`lines.${i}.dimensions.${d.code}`] = t("editor.required");
    }
    for (const column of template?.line_columns ?? []) {
      const problem = columnProblem(column, line.values[column.column_id] ?? "");
      if (problem !== undefined) errors[`lines.${i}.values.${column.column_id}`] = problem;
    }
  });
  return errors;
}

function nonEmpty(record: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(record).filter(([, v]) => v !== ""));
}

/** The draft the API takes. Empty rows are left out; each line's side is the column its amount is in. */
export function toDraft(form: FormState, exponent: number): JournalDraft {
  const lines = form.lines
    .filter((l) => l.account !== "" || l.debit !== "" || l.credit !== "")
    .map((line) => {
      const debit = line.debit === "" ? null : parseAmount(line.debit, exponent);
      return {
        account: line.account,
        side: debit !== null ? ("DR" as const) : ("CR" as const),
        amount_minor: debit ?? parseAmount(line.credit, exponent) ?? 0n,
        dimensions: nonEmpty(line.dimensions),
        description: line.description,
        values: nonEmpty(line.values),
      };
    });
  return {
    entity_id: form.entity,
    template_id: form.template,
    accounting_date: form.date,
    description: form.description.trim(),
    header: nonEmpty(form.header),
    lines,
    currency: form.currency === "" ? null : form.currency,
  };
}

/** The server's issues as field errors. Lines keep their place: the draft left no row out before a used one. */
export function issuesToErrors(issues: Issue[] | undefined, form: FormState): { fields: FieldErrors; other: string[] } {
  const used = form.lines.map((l, i) => [l, i] as const).filter(([l]) => l.account !== "" || l.debit !== "" || l.credit !== "");
  const fields: FieldErrors = {};
  const other: string[] = [];
  for (const issue of issues ?? []) {
    const parts = issue.path.split("/").filter(Boolean);
    if (parts[0] === "lines" && parts[1] !== undefined && /^\d+$/.test(parts[1])) {
      const row = used[Number(parts[1])]?.[1];
      const rest = parts.slice(2);
      const field = rest[0] === "amount_minor" || rest[0] === "side" ? "debit" : rest.join(".");
      if (row !== undefined && field !== "") {
        fields[`lines.${row}.${field}`] = issue.message;
        continue;
      }
    }
    const key = parts.join(".");
    if (["description", "accounting_date", "template_id", "currency"].includes(key) || key.startsWith("header.")) {
      fields[key] = issue.message;
    } else {
      other.push(issue.message);
    }
  }
  return { fields, other };
}
