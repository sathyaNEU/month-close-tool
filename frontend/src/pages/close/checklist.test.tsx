// A reconciliation's checklist and its statements on screen (Stage 17c-2): only changed answers are sent, a no needs
// its comment, the reviewers read the answers, and a sign-off waits until its statement is affirmed.

import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { ChecklistAnswer } from "../../api/endpoints";
import { theme } from "../../app/brand";
import { recOf } from "../../test/reconciliation";
import { ChecklistPanel, StatementDialog, changedAnswers } from "./ReconciliationChecklist";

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

const CHECKLIST = [
  { question_id: "statement_attached", text: "Is the bank statement attached?" },
  { question_id: "old_items", text: "Has every old item been investigated?" },
];
const HELD = { answer: "yes" as const, comment: "", by: "1001", at: "2026-12-31T10:00:00Z" };

describe("a reconciliation's checklist (Stage 17c-2)", () => {
  it("sends only the answers that changed", () => {
    const rec = { checklist_answers: { statement_attached: HELD } };
    expect(
      changedAnswers(rec, {
        statement_attached: { answer: "yes", comment: "" },
        old_items: { answer: "no", comment: " with the bank " },
      }),
    ).toEqual([{ question_id: "old_items", answer: "no", comment: "with the bank" }]);
    expect(changedAnswers(rec, { old_items: { answer: null, comment: "x" } })).toEqual([]);
  });

  it("is answered by its preparer, a no with its comment", async () => {
    const onSave = vi.fn<(answers: ChecklistAnswer[]) => void>();
    const rec = recOf({ checklist: CHECKLIST, checklist_gaps: ["statement_attached", "old_items"] });
    shown(<ChecklistPanel rec={rec} editable busy={false} error={null} onSave={onSave} />);
    expect(screen.getByText("2 to answer before it is prepared; a no needs a comment.")).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save the answers" });
    expect(save).toBeDisabled();
    const first = screen.getByRole("region", { name: "1. Is the bank statement attached?" });
    await userEvent.click(within(first).getByText("Yes"));
    const second = screen.getByRole("region", { name: "2. Has every old item been investigated?" });
    await userEvent.click(within(second).getByText("No"));
    expect(within(second).getByText("A no needs a comment")).toBeInTheDocument();
    expect(save).toBeDisabled();
    await userEvent.type(within(second).getByLabelText("Comment: why not"), "Two cheques are with the bank");
    await userEvent.click(save);
    expect(onSave).toHaveBeenCalledWith([
      { question_id: "statement_attached", answer: "yes", comment: "" },
      { question_id: "old_items", answer: "no", comment: "Two cheques are with the bank" },
    ]);
  });

  it("shows its reviewers the answers, and what is not answered", () => {
    const rec = recOf({
      checklist: CHECKLIST,
      checklist_answers: { old_items: { ...HELD, answer: "no", comment: "Two cheques are with the bank" } },
      checklist_gaps: ["statement_attached"],
    });
    shown(<ChecklistPanel rec={rec} editable={false} busy={false} error={null} onSave={vi.fn()} />);
    expect(screen.getByText("Not answered yet")).toBeInTheDocument();
    expect(screen.getByText("No: Two cheques are with the bank")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save the answers" })).toBeNull();
  });
});

describe("a sign-off's statement (Stage 17c-2)", () => {
  it("signs off only once the statement is affirmed", async () => {
    const onAffirm = vi.fn();
    const statement = "I prepared this reconciliation from complete and accurate documents.";
    shown(<StatementDialog step="prepare" statement={statement} busy={false} onAffirm={onAffirm} onClose={vi.fn()} />);
    const dialog = screen.getByRole("dialog", { name: "Prepare the reconciliation" });
    expect(within(dialog).getByText(statement)).toBeInTheDocument();
    const sign = within(dialog).getByRole("button", { name: "Mark prepared" });
    expect(sign).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "I affirm this statement" }));
    await userEvent.click(sign);
    expect(onAffirm).toHaveBeenCalledOnce();
  });
});
