import { describe, expect, it } from "vitest";

import { parseJson, stringifyJson } from "../api/json";
import {
  RESERVED_HEADER,
  RESERVED_LINE,
  asMatrix,
  asTemplate,
  columnProblems,
  newColumn,
  newRule,
  ruleProblems,
  thresholdProblems,
} from "./specs";

// The sample standard template and matrix, as the server keeps them (docs/samples/journaling, 39 and 40).
const TEMPLATE = parseJson(`{
  "allowed_accounts": {"account_types": ["expense"], "codes": ["2410"], "ranges": [{"first": "5000", "last": "5999"}]},
  "attachment_required_from_minor": 5000000, "auto_reverse": false, "currencies": ["EUR"],
  "description": "Any balanced adjustment.",
  "header_columns": [{"allowed_values": [], "column_id": "reference", "data_type": "string", "default": null,
    "label": "Reference", "max_length": 50, "non_negative": false, "read_only": false, "required": false}],
  "line_columns": [{"allowed_values": [], "column_id": "quantity", "data_type": "integer", "default": "1",
    "label": "Quantity", "max_length": 500, "non_negative": true, "read_only": true, "required": true}],
  "max_lines": 500, "min_description_length": 10, "name": "Standard journal", "template_id": "sample_standard_journal"
}`);
const MATRIX = parseJson(`{
  "matrix_id": "sample_approval_matrix",
  "thresholds": [{"currency": "USD", "level_2_from_minor": 1000000, "level_3_from_minor": 10000000}],
  "rules": [{"rule_id": "cash_needs_two", "entities": [], "templates": [], "accounts": ["1010"],
    "amount_from_minor": {"USD": 500000}, "header": {"department": ["it"]}, "min_levels": 2}],
  "risk": {"version": 1, "weights": {"seldom_used_account": 20, "infrequent_preparer": 15,
    "period_end_thin_description": 25, "sensitive_account": 30, "round_amount": 10}, "level_2_from": 40,
    "level_3_from": 70, "seldom_used_days": 90, "infrequent_preparer_below": 3, "infrequent_preparer_days": 90,
    "period_end_days": 3, "thin_description_below": 20, "round_amount_minor": 100000, "sensitive_accounts": ["9999"]},
  "reminders": {"first_after_hours": 24, "repeat_every_hours": 24, "escalate_after": 2},
  "bypass": {"recurring": true, "reversals": true, "rules": false, "up_to_minor": {"USD": 500000}}
}`);

// Every template and matrix published as a sample (docs/samples/journaling), as the server sends them.
const PUBLISHED = import.meta.glob<string>(
  "../../../docs/samples/journaling/*-{journal-templates,approval-matrices}-*.json",
  { query: "?raw", import: "default", eager: true },
);

function published(kind: string): unknown[] {
  return Object.entries(PUBLISHED)
    .filter(([path]) => path.includes(`-${kind}-`))
    .map(([, raw]) => (parseJson(raw) as { body: { spec: unknown } }).body.spec);
}

describe("the journal builders' specifications", () => {
  it("read every published template and the sample matrix back as they are", () => {
    const templates = published("journal-templates");
    const matrices = published("approval-matrices");
    expect([templates.length, matrices.length]).toEqual([4, 1]);
    for (const spec of templates) expect(asTemplate(spec)).toEqual(spec);
    for (const spec of matrices) expect(asMatrix(spec)).toEqual(spec);
  });

  it("read a whole template or matrix back as it is, amounts exact", () => {
    expect(asTemplate(TEMPLATE)).toEqual(TEMPLATE);
    expect(asMatrix(MATRIX)).toEqual(MATRIX);
    expect(asTemplate(TEMPLATE).attachment_required_from_minor).toBe(5_000_000n);
    expect(stringifyJson(asMatrix(MATRIX))).toBe(stringifyJson(MATRIX));
  });

  it("fill out what a new or partial version lacks with the contract's defaults", () => {
    const blank = asTemplate({ template_id: "x" });
    expect([blank.max_lines, blank.min_description_length, blank.attachment_required_from_minor]).toEqual([500, 1, null]);
    expect(blank.allowed_accounts).toEqual({ account_types: [], ranges: [], codes: [] });
    expect(asTemplate({ allowed_accounts: { account_types: ["asset", "nope"] } }).allowed_accounts.account_types).toEqual([
      "asset",
    ]);
    const matrix = asMatrix({});
    expect(Object.values(matrix.risk.weights)).toEqual([0, 0, 0, 0, 0]);
    expect([matrix.risk.round_amount_minor, matrix.reminders.escalate_after]).toEqual([100_000n, 2]);
    expect(newRule().min_levels).toBe(2);
  });

  it("tell a column's problem before the server does", () => {
    const columns = [
      { ...newColumn(), column_id: "dept", label: "Department" },
      { ...newColumn(), column_id: "Dept", label: "x" },
      { ...newColumn(), column_id: "currency", label: "x" },
      { ...newColumn(), column_id: "dept", label: "Again" },
      { ...newColumn(), column_id: "note", label: " " },
      { ...newColumn(), column_id: "fixed", label: "Fixed", read_only: true },
    ];
    expect([...columnProblems(columns, RESERVED_HEADER)]).toEqual([
      [1, "id"],
      [2, "reserved"],
      [3, "twice"],
      [4, "label"],
      [5, "default"],
    ]);
    expect(columnProblems([{ ...newColumn(), column_id: "currency", label: "x" }], RESERVED_LINE).size).toBe(0);
  });

  it("tell a routing rule's and a threshold's problem", () => {
    const rule = { ...newRule(), rule_id: "big" };
    expect([
      ...ruleProblems([
        rule,
        { ...rule },
        { ...newRule(), rule_id: "Bad" },
        { ...newRule(), rule_id: "h", header: { Dept: ["x"] } },
        { ...newRule(), rule_id: "v", header: { dept: [] } },
        { ...newRule(), rule_id: "c", amount_from_minor: { usd: 1 } },
      ]),
    ]).toEqual([
      [1, "twice"],
      [2, "id"],
      [3, "headerColumn"],
      [4, "headerValues"],
      [5, "currency"],
    ]);
    const row = { currency: "USD", level_2_from_minor: 10n, level_3_from_minor: 20n };
    expect([
      ...thresholdProblems([row, { ...row }, { ...row, currency: "EUR", level_3_from_minor: 5n }, { ...row, currency: "eu" }]),
    ]).toEqual([
      [1, "twice"],
      [2, "order"],
      [3, "currency"],
    ]);
  });
});
