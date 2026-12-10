// A reconciliation's schedule and bank layout on screen (Stage 17b): a prepaid schedule's remainders and a line
// removed; an accrual settled in a month with its note; a new prepaid line and a new accrual asked for as the server
// takes them; and the bank layout's rows.

import { MantineProvider } from "@mantine/core";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { NewScheduleLine } from "../../api/endpoints";
import { theme } from "../../app/brand";
import { itemOf, lineOf, recOf, scheduleOf } from "../../test/reconciliation";
import { AddLine, BankPanel, SchedulePanel } from "./ReconciliationSchedule";

function shown(ui: ReactNode) {
  return render(
    <MantineProvider theme={theme}>
      <MemoryRouter>{ui}</MemoryRouter>
    </MantineProvider>,
  );
}

const PREPAID = [
  lineOf(),
  lineOf({
    line_id: "l2",
    description: "Software licence",
    amount_minor: 100_000n,
    starts: "2026-09",
    months: 3,
    ends: "2026-11",
    unamortized_minor: 66_700n,
    amortized_in_minor: 33_300n,
  }),
];
const ACCRUALS = [
  lineOf({
    line_id: "a1",
    kind: "accrual",
    description: "August's labels",
    amount_minor: 250_000n,
    starts: "2026-08",
    months: null,
    expected_by: "2026-08",
    ends: null,
    unamortized_minor: null,
    amortized_in_minor: null,
    open: true,
    overdue: true,
  }),
];
const ignore = () => undefined;

describe("a prepaid schedule", () => {
  it("shows each line's remainder and the period's amortization, and removes a line", async () => {
    const onRemove = vi.fn();
    const schedule = scheduleOf("prepaid", PREPAID);
    shown(
      <SchedulePanel
        rec={recOf({ schedule })}
        schedule={schedule}
        exponent={2}
        editable
        busy={false}
        onRemove={onRemove}
        onSettle={ignore}
      />,
    );
    const table = screen.getByRole("table", { name: "Prepaid schedule" });
    const licence = within(table).getByRole("row", { name: /Software licence/ });
    expect(licence).toHaveTextContent("Over 3 months, September 2026 to November 2026");
    expect(licence).toHaveTextContent("$333.00");
    expect(licence).toHaveTextContent("$667.00");
    expect(screen.getByText("Left to amortize at the period's end").nextSibling).toHaveTextContent("$1,567.00");
    expect(screen.getByText("Amortized in the period").nextSibling).toHaveTextContent("$433.00");
    await userEvent.click(screen.getByRole("button", { name: "Remove Software licence" }));
    expect(onRemove).toHaveBeenCalledWith("l2");
    expect(screen.queryByRole("button", { name: /^Settle/ })).toBeNull(); // a prepaid line amortizes
  });

  it("asks for a new line with its first month and term", async () => {
    const onAdd = vi.fn<(line: NewScheduleLine, done: () => void) => void>();
    shown(<AddLine kind="prepaid" period="2026-09" currency="USD" exponent={2} busy={false} error={null} onAdd={onAdd} />);
    const add = screen.getByRole("button", { name: "Add the line" });
    expect(add).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Amount (USD)"), "1200.00");
    await userEvent.clear(screen.getByLabelText("Term in months"));
    await userEvent.type(screen.getByLabelText("Term in months"), "12");
    await userEvent.type(screen.getByLabelText("Description"), "Insurance");
    await userEvent.click(add);
    expect(onAdd.mock.calls[0]?.[0]).toEqual({ description: "Insurance", amount_minor: 120_000n, starts: "2026-09", months: 12 });
    await userEvent.clear(screen.getByLabelText("Term in months"));
    await userEvent.type(screen.getByLabelText("Term in months"), "361");
    expect(screen.getByText("Enter a whole number of months from 1 to 360")).toBeInTheDocument();
  });
});

describe("an accrual schedule", () => {
  it("flags an accrual past its month, and settles it in a month with how", async () => {
    const onSettle = vi.fn();
    const schedule = scheduleOf("accrual", ACCRUALS);
    shown(
      <SchedulePanel
        rec={recOf({ template: "accrual", schedule })}
        schedule={schedule}
        exponent={2}
        editable
        busy={false}
        onRemove={ignore}
        onSettle={onSettle}
      />,
    );
    const row = within(screen.getByRole("table", { name: "Accrual schedule" })).getByRole("row", { name: /August's labels/ });
    expect(row).toHaveTextContent("Overdue");
    expect(screen.getByText("1 open, 1 overdue")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Settle August's labels" }));
    const form = screen.getByRole("region", { name: "Settle August's labels" });
    expect(within(form).getByLabelText("Month it settled")).toHaveValue("2026-09");
    await userEvent.type(within(form).getByLabelText("How it settled (the invoice or payment, optional)"), "Invoice 8812");
    await userEvent.click(within(form).getByRole("button", { name: "Settle" }));
    expect(onSettle).toHaveBeenCalledWith("a1", { settled_in: "2026-09", note: "Invoice 8812" });
  });

  it("asks for a new accrual with the month it should settle", async () => {
    const onAdd = vi.fn<(line: NewScheduleLine, done: () => void) => void>();
    shown(<AddLine kind="accrual" period="2026-09" currency="USD" exponent={2} busy={false} error={null} onAdd={onAdd} />);
    await userEvent.type(screen.getByLabelText("Amount (USD)"), "25");
    await userEvent.type(screen.getByLabelText("Description"), "September's labels");
    await userEvent.click(screen.getByRole("button", { name: "Add the line" }));
    expect(onAdd.mock.calls[0]?.[0]).toEqual({
      description: "September's labels",
      amount_minor: 2_500n,
      starts: "2026-09",
      expected_by: "2026-09",
    });
  });
});

describe("a bank reconciliation", () => {
  it("lays out the statement, the items in transit, the books and the difference", () => {
    const items = [itemOf({ amount_minor: 5_000n }), itemOf({ item_id: "b", amount_minor: -2_000n })];
    const rec = recOf({
      template: "bank",
      supporting_source: "entered",
      supporting_minor: 100_000n,
      gl_minor: 103_000n,
      items,
    });
    shown(<BankPanel rec={rec} exponent={2} />);
    const table = screen.getByRole("table", { name: "Bank reconciliation" });
    const amount = (label: string) => within(table).getByRole("row", { name: new RegExp(`^${label}`) });
    expect(amount("Balance per bank statement")).toHaveTextContent("$1,000.00");
    expect(amount("Add: deposits in transit")).toHaveTextContent("$50.00");
    expect(amount("Less: outstanding payments")).toHaveTextContent("-$20.00");
    expect(amount("Adjusted bank balance")).toHaveTextContent("$1,030.00");
    expect(amount("Adjusted book balance")).toHaveTextContent("$1,030.00");
    expect(amount("Difference")).toHaveTextContent("$0.00");
  });

  it("waits for the statement's balance", () => {
    shown(<BankPanel rec={recOf({ template: "bank", supporting_source: "entered", supporting_minor: null })} exponent={2} />);
    expect(screen.getByText(/Enter the bank statement's closing balance/)).toBeInTheDocument();
  });
});
