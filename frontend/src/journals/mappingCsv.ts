// An account mapping's rows as CSV (Stage 16e, ADR-0044), written for a spreadsheet and read back from one.
//
// - **The file:** a header naming each key in the mapping's order, then `account`; then a row for each combination of
//   key values and its account. Lines end in CRLF, and a field holding a comma, a quote or a line break is quoted.
// - **Formulas:** a cell a spreadsheet would run as a formula (it starts with =, +, -, @, a tab or a carriage return)
//   is written with a leading apostrophe, as the server's files are (CWE-1236). So is a cell that starts with an
//   apostrophe. Reading drops one leading apostrophe, so what was written reads back exactly.
// - **Reading:** RFC 4180, with a byte-order mark dropped, blank lines skipped, and cells trimmed. The header must
//   name the mapping's keys in its order and end with `account`, so columns can't be swapped unseen.

import type { MappingRowSpec } from "./journalingSpecs";

export const ACCOUNT_HEADER = "account";
export const MAX_ROWS = 5000; // the contract's
const FORMULA_START = ["=", "+", "-", "@", "\t", "\r", "'"];

function guarded(cell: string): string {
  return FORMULA_START.some((start) => cell.startsWith(start)) ? `'${cell}` : cell;
}

function quoted(cell: string): string {
  return /[",\r\n]/.test(cell) ? `"${cell.replaceAll('"', '""')}"` : cell;
}

export function rowsToCsv(keys: readonly string[], rows: readonly MappingRowSpec[]): string {
  const records = [[...keys, ACCOUNT_HEADER], ...rows.map((row) => [...row.match, row.account])];
  return records.map((cells) => cells.map((cell) => quoted(guarded(cell))).join(",")).join("\r\n") + "\r\n";
}

export type CsvProblem = "unclosedQuote" | "empty" | "header" | "cells" | "tooMany";

export class CsvError extends Error {
  constructor(
    readonly problem: CsvProblem,
    readonly line: number,
  ) {
    super(`${problem} (line ${String(line)})`);
    this.name = "CsvError";
  }
}

/** Each record of a CSV file with the line it starts on. */
export function readCsv(text: string): { cells: string[]; line: number }[] {
  const records: { cells: string[]; line: number }[] = [];
  let at = text.startsWith("﻿") ? 1 : 0;
  let line = 1;
  let start = 1;
  let cells: string[] = [];
  let cell = "";
  let inQuotes = false;
  let fresh = true; // nothing of the current field read yet
  while (at < text.length) {
    const c = text.charAt(at);
    if (inQuotes) {
      if (c === '"' && text.charAt(at + 1) === '"') {
        cell += '"';
        at += 2;
        continue;
      }
      if (c === '"') inQuotes = false;
      else {
        if (c === "\n") line += 1;
        cell += c;
      }
      at += 1;
      continue;
    }
    if (c === '"' && fresh) {
      inQuotes = true;
      fresh = false;
    } else if (c === ",") {
      cells.push(cell);
      cell = "";
      fresh = true;
    } else if (c === "\r" || c === "\n") {
      cells.push(cell);
      records.push({ cells, line: start });
      cells = [];
      cell = "";
      fresh = true;
      if (c === "\r" && text.charAt(at + 1) === "\n") at += 1;
      line += 1;
      start = line;
    } else {
      cell += c;
      fresh = false;
    }
    at += 1;
  }
  if (inQuotes) throw new CsvError("unclosedQuote", start);
  if (!fresh || cells.length > 0) {
    cells.push(cell);
    records.push({ cells, line: start });
  }
  return records;
}

/** A cell as it was before ``guarded`` wrote it, trimmed. */
function plain(cell: string): string {
  const trimmed = cell.trim();
  return trimmed.startsWith("'") ? trimmed.slice(1) : trimmed;
}

/** The rows of a file for a mapping with ``keys``; a CsvError says what is wrong with it and where. */
export function rowsFromCsv(text: string, keys: readonly string[]): MappingRowSpec[] {
  const records = readCsv(text).filter((r) => r.cells.some((c) => c.trim() !== ""));
  const [header, ...body] = records;
  if (header === undefined) throw new CsvError("empty", 1);
  const named = header.cells.map((c) => plain(c).toLowerCase());
  const wanted = [...keys, ACCOUNT_HEADER].map((k) => k.trim().toLowerCase());
  if (named.length !== wanted.length || named.some((name, i) => name !== wanted[i])) throw new CsvError("header", header.line);
  if (body.length > MAX_ROWS) throw new CsvError("tooMany", body[MAX_ROWS]?.line ?? header.line);
  return body.map(({ cells, line }) => {
    if (cells.length !== wanted.length) throw new CsvError("cells", line);
    const values = cells.map(plain);
    return { match: values.slice(0, -1), account: values.at(-1) ?? "" };
  });
}
