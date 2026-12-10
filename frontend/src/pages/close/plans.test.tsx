// A required adjustment's action plan (Stage 17c-1): which plan an item shows, who may set or finish one, a plan's
// state in words, the plan on screen with its done form, and a notification's link to the reconciliation.

import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { ReconActionPlan } from "../../api/types";
import { theme } from "../../app/brand";
import { itemOf } from "../../test/reconciliation";
import { noticeLink } from "../Home";
import { DoneForm, PlanSummary } from "./ReconciliationPlans";
import { finishable, plannable, planOf, planState } from "./plans";

function planOfFields(fields: Partial<ReconActionPlan> = {}): ReconActionPlan {
  return {
    plan_id: "p1",
    item_id: "i1",
    entity_id: "US01",
    period: "2026-09",
    profile_id: "clearing",
    owner: "1004",
    due_on: "2026-10-15",
    action: "Book the provider's fee from its statement",
    status: "open",
    carried_from: null,
    created_by: "1001",
    created_at: "2026-09-30T10:00:00Z",
    closed_by: null,
    closed_at: null,
    closed_note: null,
    overdue: false,
    ...fields,
  };
}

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

describe("an item's action plan (Stage 17c-1)", () => {
  it("shows the open plan, or else the one closed last", () => {
    const withdrawn = planOfFields({ plan_id: "p0", status: "withdrawn", created_at: "2026-09-29T10:00:00Z" });
    const open = planOfFields();
    expect(planOf([withdrawn, open], "i1")?.plan_id).toBe("p1");
    expect(planOf([withdrawn], "i1")?.plan_id).toBe("p0");
    expect(planOf([open], "other")).toBeUndefined();
  });

  it("is set on an adjustment still listed and not linked to its journal, and finished by its owner or preparer", () => {
    expect(plannable(itemOf({ kind: "adjustment" }))).toBe(true);
    expect(plannable(itemOf({ kind: "timing" }))).toBe(false);
    expect(plannable(itemOf({ kind: "adjustment", removed: true }))).toBe(false);
    expect(plannable(itemOf({ kind: "adjustment", journal_id: "j1" }))).toBe(false);
    expect(finishable(planOfFields(), "1001", "1004")).toBe(true); // its owner
    expect(finishable(planOfFields(), "1001", "1001")).toBe(true); // the reconciliation's preparer
    expect(finishable(planOfFields(), "1001", "1005")).toBe(false);
    expect(finishable(planOfFields({ status: "done" }), "1001", "1004")).toBe(false);
  });

  it("says when it is due, since when it is overdue, or how it was closed", () => {
    expect(planState(planOfFields())).toMatch(/^Due Oct 15, 2026$/);
    expect(planState(planOfFields({ overdue: true }))).toMatch(/^Was due Oct 15, 2026$/);
    expect(planState(planOfFields({ status: "done", closed_at: "2026-10-12T08:00:00Z" }))).toMatch(/^Done Oct 12, 2026$/);
    expect(planState(planOfFields({ status: "carried", closed_at: "2026-11-01T08:00:00Z" }))).toMatch(
      /^Carried to the next period Nov 1, 2026$/,
    );
  });

  it("shows its owner, its state and what will be done, and asks what was done", async () => {
    const onDone = vi.fn();
    shown(
      <>
        <PlanSummary plan={planOfFields({ overdue: true })} />
        <DoneForm plan={planOfFields()} item="A provider fee" busy={false} error={null} onDone={onDone} onCancel={vi.fn()} />
      </>,
    );
    expect(screen.getByText("Overdue")).toBeInTheDocument();
    expect(screen.getAllByText("Book the provider's fee from its statement")).toHaveLength(2);
    const form = screen.getByRole("region", { name: "Mark the plan for A provider fee done" });
    const done = screen.getByRole("button", { name: "Mark the plan done" });
    expect(done).toBeDisabled();
    await userEvent.type(screen.getByLabelText("What was done"), "Booked in journal 114");
    await userEvent.click(done);
    expect(onDone).toHaveBeenCalledWith("Booked in journal 114");
    expect(form).toBeInTheDocument();
  });

  it("leads the owner's notification to the reconciliation", () => {
    const notice = { kind: "action_plan", journal_id: null, batch_id: null, task_ref: "US01/2026-09/clearing" };
    expect(noticeLink(notice)).toBe("/reconciliations/US01/2026-09/clearing");
    expect(noticeLink({ ...notice, kind: "task_due", task_ref: "x" })).toBeNull();
    expect(noticeLink({ ...notice, journal_id: "j1" })).toBe("/journals/j1");
  });
});
