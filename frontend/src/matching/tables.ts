// Registered tables (Stage 15e-2): tables already in Databricks that data sources may read. The server is the judge of
// a name (and reads the table's columns from the workspace); these helpers only keep a mistyped name from being sent,
// and offer a registered table's columns to the data source builder as it offers a landing table's.

import type { CatalogTable, MatchingTable } from "../api/types";

/** As the contracts write it: catalog, schema and table, each a lower-case name of up to 63 characters. */
const NAME = /^[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}\.[a-z][a-z0-9_]{0,62}$/;

export const isTableName = (name: string): boolean => NAME.test(name);

/** Whether a data source's table is a registered one (three parts) rather than a landing table (two). */
export const isRegistered = (name: string): boolean => name.split(".").length === 3;

/** The columns the matching rules read, as the builder offers a landing table's: each with the rule language's type.
 * A column the rules can't read (floating point, nested types) isn't offered. */
export function asCatalogTable(table: MatchingTable): CatalogTable {
  return {
    table: table.table_name,
    columns: table.columns.flatMap((c) =>
      c.dsl_type === null ? [] : [{ name: c.name, type: c.dsl_type, nullable: c.nullable }],
    ),
    identity_hint: [],
  };
}

/** How many of a table's columns the rules read. */
export const readableCount = (table: MatchingTable): number => table.columns.filter((c) => Boolean(c.dsl_type)).length;
