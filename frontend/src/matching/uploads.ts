// Upload data sources (Stage 15e-1): the columns an upload source's expressions read, as the builder's editors read a
// landing table's, and what switching a data source between a landing table and uploads, or changing its file layout,
// does to the rest of it.

import type { CatalogTable } from "../api/types";
import { UPLOAD_ENTITY, UPLOADS_TABLE, type DataSourceSpec, type FileColumnSpec } from "./spec";

const DSL_TYPE: Record<FileColumnSpec["type"], string> = { text: "string", amount: "decimal", date: "date", integer: "bigint" };
const NAME = /^[a-z][a-z0-9_]{0,62}$/;

/** The layout's columns the editors can offer: each one whose name reads, once, in the layout's order. A layout
 * being edited can name a column twice or not yet: the problems say so where the column is. */
export function readable(columns: readonly FileColumnSpec[]): FileColumnSpec[] {
  const seen = new Set<string>();
  return columns.filter((c) => {
    const ok = NAME.test(c.name) && c.name !== UPLOAD_ENTITY && !seen.has(c.name);
    seen.add(c.name);
    return ok;
  });
}

/** An upload source's columns as a table the editors read: the upload's entity, then the file's layout. */
export function uploadTable(spec: Pick<DataSourceSpec, "file_columns">): CatalogTable {
  return {
    table: UPLOADS_TABLE,
    columns: [
      { name: UPLOAD_ENTITY, type: "string", nullable: false },
      ...readable(spec.file_columns ?? []).map((c) => ({ name: c.name, type: DSL_TYPE[c.type], nullable: !c.required })),
    ],
    identity_hint: [],
  };
}

/** A column's name from its header: lowercase letters, digits and underscores, starting with a letter. */
export function nameFor(header: string): string {
  const slug = header
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  const named = /^[a-z]/.test(slug) ? slug : `c_${slug}`;
  return (named === "c_" ? "column" : named).slice(0, 63);
}

/** The data source switched to files people upload, or back to a landing table: what no longer fits is dropped, and
 * an upload source maps the entity from the upload's. */
export function withKind(spec: DataSourceSpec, kind: "table" | "upload"): DataSourceSpec {
  if (kind === "upload") {
    const columns = spec.kind === "upload" ? (spec.file_columns ?? []) : [];
    return {
      ...spec,
      kind,
      landing_table: UPLOADS_TABLE,
      file_columns: columns,
      identity_key: spec.identity_key.filter((k) => columns.some((c) => c.name === k)),
      mapping: { ...(spec.kind === "upload" ? spec.mapping : {}), [UPLOAD_ENTITY]: { col: UPLOAD_ENTITY } },
      filter: spec.kind === "upload" ? (spec.filter ?? null) : null,
      incremental: { mode: "cdf", column: null, lookback_days: spec.incremental.lookback_days },
    };
  }
  if (spec.kind !== "upload") return { ...spec, kind: "table" };
  return { ...spec, kind: "table", landing_table: "", file_columns: [], identity_key: [], mapping: {}, filter: null };
}

/** The file's layout changed: the identity key keeps the columns still in it. */
export function withColumns(spec: DataSourceSpec, columns: FileColumnSpec[]): DataSourceSpec {
  const names = new Set(columns.map((c) => c.name));
  return { ...spec, file_columns: columns, identity_key: spec.identity_key.filter((k) => names.has(k)) };
}

export type LayoutProblem = "name" | "nameTwice" | "header" | "headerTwice";

/** What's wrong with each column of a layout, by its place, as the server would say it. */
export function layoutProblems(columns: readonly FileColumnSpec[]): Map<number, LayoutProblem> {
  const problems = new Map<number, LayoutProblem>();
  const names = new Map<string, number>();
  const headers = new Map<string, number>();
  columns.forEach((column, i) => {
    const header = column.header.trim().toLowerCase();
    if (!NAME.test(column.name) || column.name === UPLOAD_ENTITY) problems.set(i, "name");
    else if (names.has(column.name)) problems.set(i, "nameTwice");
    else if (header === "") problems.set(i, "header");
    else if (headers.has(header)) problems.set(i, "headerTwice");
    names.set(column.name, i);
    headers.set(header, i);
  });
  return problems;
}
