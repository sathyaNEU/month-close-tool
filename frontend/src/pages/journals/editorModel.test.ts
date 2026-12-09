import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { JournalSetup } from "../../api/types";
import {
  allowedAccounts,
  blankForm,
  blankLine,
  issuesToErrors,
  requiredDimensions,
  templateOf,
  toDraft,
  totals,
  validate,
  type FormState,
} from "./editorModel";

const account = (code: string, account_type: "asset" | "liability" | "expense" | "revenue", extra = {}) => ({
  code,
  name: `Account ${code}`,
  account_type,
  normal_balance: "debit" as const,
  postable: true,
  entities: [] as string[],
  status: "active" as const,
  description: "",
  ...extra,
});

const column = (column_id: string, extra = {}) => ({
  column_id,
  label: column_id,
  data_type: "string" as const,
  required: false,
  read_only: false,
  default: null,
  allowed_values: [] as string[],
  max_length: 500,
  non_negative: false,
  ...extra,
});

const SETUP = {
  entity: { entity_id: "US01", name: "US", functional_currency: "USD", minor_units: 2 },
  templates: [
    {
      version: 1,
      template: {
        template_id: "accrual",
        name: "Accrual",
        description: "",
        header_columns: [column("accrual_type", { required: true, allowed_values: ["carrier", "fees"] })],
        line_columns: [],
        allowed_accounts: { account_types: ["expense"], ranges: [{ first: "2300", last: "2499" }], codes: [] },
        max_lines: 500,
        attachment_required_from_minor: null,
        min_description_length: 10,
        auto_reverse: true,
        currencies: [],
      },
    },
  ],
  chart: {
    chart_id: "c",
    suspense_account: "9999",
    fx_rounding_account: "7010",
    accounts: [
      account("1010", "asset"),
      account("2410", "liability"),
      account("4060", "revenue"),
      account("5020", "expense"),
      account("5030", "expense", { postable: false }),
      account("6010", "expense", { entities: ["EU01"] }),
    ],
  },
  dimensions: {
    dimension_set_id: "d",
    dimensions: [
      {
        code: "program",
        name: "Program",
        required_on: ["revenue"],
        required_accounts: [],
        open_values: false,
        values: [{ code: "p1", name: "One", status: "active" }],
      },
    ],
  },
  currency_exponents: { USD: 2, JPY: 0 },
} as unknown as JournalSetup;

function filled(lines: [string, string, string][]): FormState {
  const form = blankForm("US01", "accrual", "2026-12-31");
  form.description = "Carrier labels used in December";
  form.header = { accrual_type: "carrier" };
  form.lines = lines.map(([account, debit, credit]) => ({ ...blankLine(), account, debit, credit }));
  return form;
}

beforeEach(() => {
  vi.spyOn(navigator, "language", "get").mockReturnValue("en-US");
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the journal editor's rules", () => {
  it("offers the accounts the template allows, active and postable, in the entity", () => {
    const codes = allowedAccounts(SETUP, templateOf(SETUP, "accrual"), "US01").map((a) => a.code);
    expect(codes).toEqual(["2410", "5020"]); // 1010 and 4060 aren't allowed, 5030 isn't postable, 6010 is EU01's
  });

  it("asks for the dimensions an account requires", () => {
    const revenue = SETUP.chart.accounts.find((a) => a.code === "4060");
    expect(requiredDimensions(SETUP, revenue).map((d) => d.code)).toEqual(["program"]);
    expect(requiredDimensions(SETUP, undefined)).toEqual([]);
  });

  it("totals debits and credits exactly", () => {
    const form = filled([
      ["5020", "11529215046068469.76", ""],
      ["2410", "", "11,529,215,046,068,469.76"],
    ]);
    expect(totals(form.lines, 2)).toEqual({ debits: 2n ** 60n, credits: 2n ** 60n });
  });

  it("says what to fix before saving", () => {
    const form = filled([
      ["5020", "10.00", "5.00"],
      ["", "", "abc"],
    ]);
    form.description = "short";
    form.header = {};
    const errors = validate(form, SETUP, 2);
    expect(errors).toMatchObject({
      description: "At least 10 characters",
      "header.accrual_type": "Required",
      "lines.0.debit": "Enter a debit or a credit, not both",
      "lines.1.account": "Required",
      "lines.1.credit": "Enter an amount with at most 2 decimals",
    });
    expect(validate(filled([["5020", "10.00", ""], ["2410", "", "10.00"]]), SETUP, 2)).toEqual({});
  });

  it("builds the draft the API takes, leaving empty rows out", () => {
    const form = filled([
      ["5020", "1,234.56", ""],
      ["", "", ""],
      ["2410", "", "1234.56"],
    ]);
    const draft = toDraft(form, 2);
    expect(draft.lines).toEqual([
      { account: "5020", side: "DR", amount_minor: 123456n, dimensions: {}, description: "", values: {} },
      { account: "2410", side: "CR", amount_minor: 123456n, dimensions: {}, description: "", values: {} },
    ]);
    expect(draft).toMatchObject({ entity_id: "US01", template_id: "accrual", currency: null, header: { accrual_type: "carrier" } });
  });

  it("puts the server's issues on the fields they are about, counting only used rows", () => {
    const form = filled([
      ["5020", "1", ""],
      ["", "", ""],
      ["4060", "", "1"],
    ]);
    const mapped = issuesToErrors(
      [
        { code: "missing_dimension", path: "/lines/1/dimensions/program", message: "dimension program is required" },
        { code: "unbalanced", path: "/lines", message: "the journal doesn't balance" },
        { code: "short", path: "/description", message: "too short" },
      ],
      form,
    );
    expect(mapped.fields).toEqual({ "lines.2.dimensions.program": "dimension program is required", description: "too short" });
    expect(mapped.other).toEqual(["the journal doesn't balance"]);
  });
});
