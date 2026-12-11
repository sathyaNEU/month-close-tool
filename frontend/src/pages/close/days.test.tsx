// A daily reconciliation's business days on screen (Stage 17d-3): what each day shows, the count of days done, and an
// open day explained by its preparer (a bank day with the statement's balance for it).

import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { DayExplanation } from "../../api/endpoints";
import { theme } from "../../app/brand";
import { dayOf, recOf } from "../../test/reconciliation";
import { dayCounts, dayState, explainable, ruleReason } from "./days";
import { DaysPanel } from "./ReconciliationDays";

function shown(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, enabled: false } } });
  return render(
    <MantineProvider theme={theme}>
      <QueryClientProvider client={client}>
        <MemoryRouter>{ui}</MemoryRouter>
      </QueryClientProvider>
    </MantineProvider>,
  );
}

const CERTIFIED = dayOf({ day: "2026-09-01", status: "certified", supporting_minor: 50_500n, difference_minor: 0n,
  certified_at: "2026-10-02T09:00:00Z" });
const EXPLAINED = dayOf({ day: "2026-09-02", status: "explained", supporting_minor: 50_450n, difference_minor: 50n,
  explanation: "A fee the bank takes tomorrow.", explained_by: "1001", explained_at: "2026-10-02T10:00:00Z" });
const OPEN = dayOf({ day: "2026-09-03", gl_minor: 53_500n });
const EARLY = dayOf({ day: "2026-09-04", reached: false });
const UNREAD = dayOf({ day: "2026-09-08", gl_minor: null, gl_read_at: null, reached: false });

describe("a daily reconciliation's days (Stage 17d-3)", () => {
  it("shows what each day is, and counts them", () => {
    expect([CERTIFIED, EXPLAINED, OPEN, EARLY, UNREAD].map(dayState)).toEqual([
      "certified", "explained", "open", "notEnded", "unread",
    ]);
    expect(dayCounts([CERTIFIED, EXPLAINED, OPEN, OPEN])).toEqual({
      certified: 1, explained: 1, open: 2, notEnded: 0, unread: 0,
    });
    const stale = dayOf({ evidence: { reason: "the difference isn't explained" } });
    expect(ruleReason(stale)).toBe("the difference isn't explained");
    expect(ruleReason(dayOf({ evidence: { reason: "x" }, status: "certified" }))).toBeNull();
  });

  it("lets the preparer explain an open day read after it ended", () => {
    expect(explainable(OPEN, true, true)).toBe(true);
    expect(explainable(OPEN, false, true)).toBe(false); // the month isn't open to its preparer
    expect(explainable(EARLY, true, true)).toBe(false); // read before it ended
    expect(explainable(CERTIFIED, true, true)).toBe(false);
    expect(explainable(OPEN, true, false)).toBe(false); // a match set's day waits for its items
    expect(explainable({ ...OPEN, supporting_minor: 53_500n }, true, false)).toBe(true);
  });

  it("lists the days, and explains a bank day with the statement's balance", async () => {
    const onExplain = vi.fn<(day: string, body: DayExplanation, done: () => void) => void>();
    const rec = recOf({ frequency: "daily", template: "bank", supporting_source: "entered", calendar_code: "US_FED",
      days: [CERTIFIED, EXPLAINED, OPEN, EARLY], days_total: 4, days_open: 2 });
    shown(<DaysPanel rec={rec} exponent={2} editable busy={false} error={null} onExplain={onExplain} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "2 of 4 days done: 1 certified by the rule, 1 explained. 2 open.",
    );
    const table = screen.getByRole("table", { name: "Business days" });
    expect(within(table).getAllByRole("row")).toHaveLength(5);
    expect(within(table).getByText("Certified by the rule")).toBeInTheDocument();
    expect(within(table).getByText("Read before it ended")).toBeInTheDocument();
    expect(within(table).getByText(/A fee the bank takes tomorrow/)).toBeInTheDocument();
    // the open day read after it ended, and no other (getBy: exactly one)
    await userEvent.click(within(table).getByRole("button", { name: /^Explain/ }));
    const dialog = await screen.findByRole("dialog");
    const save = within(dialog).getByRole("button", { name: "Save the explanation" });
    await userEvent.type(within(dialog).getByLabelText("Why the day stands as it does"), "Agrees with the statement.");
    expect(save).toBeDisabled(); // a bank day needs the statement's balance
    await userEvent.type(within(dialog).getByLabelText("The statement's closing balance for the day (USD)"), "535.00");
    await userEvent.click(save);
    expect(onExplain).toHaveBeenCalledWith(
      "2026-09-03",
      { explanation: "Agrees with the statement.", supporting_minor: 53_500n },
      expect.any(Function),
    );
  });

  it("explains a match set's day without a balance of its own", async () => {
    const onExplain = vi.fn<(day: string, body: DayExplanation, done: () => void) => void>();
    const day = dayOf({ day: "2026-09-22", gl_minor: 1_000n, supporting_minor: 1_300n, difference_minor: -300n,
      evidence: { reason: "the difference isn't explained" } });
    const rec = recOf({ frequency: "daily", template: "standard", supporting_source: "match_set",
      calendar_code: "US_FED", days: [day], days_total: 1, days_open: 1 });
    shown(<DaysPanel rec={rec} exponent={2} editable busy={false} error={null} onExplain={onExplain} />);
    expect(screen.getByText("the difference isn't explained")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^Explain/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryByLabelText(/statement's closing balance/)).toBeNull();
    await userEvent.type(within(dialog).getByLabelText("Why the day stands as it does"), "A payout booked tomorrow.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save the explanation" }));
    expect(onExplain).toHaveBeenCalledWith("2026-09-22", { explanation: "A payout booked tomorrow." }, expect.any(Function));
  });
});
