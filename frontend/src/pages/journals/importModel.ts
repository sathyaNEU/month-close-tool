// What the import page works out (Stage 9b), apart from React: where each problem is in the file, and the columns a
// file for a template has.

import type { ImportIssue, JournalSetup, JournalTemplate } from "../../api/types";

/** The largest file the server takes (close_app/journals/imports.py). */
export const MAX_BYTES = 5 * 1024 * 1024;

export const REQUIRED = ["journal_key", "template_id", "accounting_date", "description", "account", "side", "amount"];
export const OPTIONAL = ["currency", "line_description"];

export interface Place {
  /** The file's own line number (the header is line 1), or null for the whole file. */
  line: number | null;
  /** The column, as the file names it, or null for the whole line. */
  column: string | null;
}

/** Where an issue is: its path is /rows/<line>/<column>, /rows/<line>, or / for the whole file. */
export function placeOf(path: string): Place {
  const found = /^\/rows\/(\d+)(?:\/(.+))?$/.exec(path);
  if (found === null) return { line: null, column: null };
  return { line: Number(found[1]), column: found[2] ?? null };
}

/** The issues in the file's order: the whole file's first, then by line, keeping the server's order within a line. */
export function inFileOrder(issues: ImportIssue[]): (ImportIssue & Place)[] {
  return issues.map((issue) => ({ ...issue, ...placeOf(issue.path) })).sort((a, b) => (a.line ?? 0) - (b.line ?? 0));
}

/** The columns of a file for a template: the required ones, the optional ones, then what the template and the
 * entity's dimensions add. A column the template only shows is left out, as an import can't set it. */
export function columnsFor(template: JournalTemplate | undefined, setup: JournalSetup | undefined): string[] {
  const header = (template?.header_columns ?? []).filter((c) => !c.read_only).map((c) => `header:${c.column_id}`);
  const dimensions = (setup?.dimensions?.dimensions ?? []).map((d) => `dim:${d.code}`);
  const values = (template?.line_columns ?? []).filter((c) => !c.read_only).map((c) => `value:${c.column_id}`);
  return [...REQUIRED, ...OPTIONAL, ...header, ...dimensions, ...values];
}

/** A file to start from: the header row alone, so nothing in it can be imported by mistake. */
export function startingFile(columns: string[]): string {
  return `${columns.join(",")}\r\n`;
}

/** Whether two chosen files are, by what a browser can tell without reading them, the same file. */
export function sameFile(a: File, b: File): boolean {
  return a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
}
