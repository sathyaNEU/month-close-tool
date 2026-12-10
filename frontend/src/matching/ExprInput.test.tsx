// An expression typed in a builder (Stage 15c): it is read as it is typed; text that doesn't read holds saving up
// until it does or the input goes; and a value changed from outside (a rule moved, the JSON used) shows at once.

import { MantineProvider } from "@mantine/core";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type ReactNode, useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { theme } from "../app/brand";
import type { Expr } from "./expr";
import { ExprInput } from "./ExprInput";

function wrapper({ children }: { children: ReactNode }) {
  return <MantineProvider theme={theme}>{children}</MantineProvider>;
}

/** A builder of one expression: the value it holds, and what the input says of its text. */
function Holder({ start, optional = false, onValue, onValidity, outside }: {
  start: Expr | null;
  optional?: boolean;
  onValue: (expr: Expr | null) => void;
  onValidity: (id: string, ok: boolean) => void;
  outside?: Expr;
}) {
  const [value, setValue] = useState<Expr | null>(start);
  return (
    <>
      <ExprInput
        id="scope"
        label="Which items"
        value={value}
        optional={optional}
        fields={["a.reference", "a.amount_minor"]}
        onValidity={onValidity}
        onChange={(expr) => {
          setValue(expr);
          onValue(expr);
        }}
      />
      {outside !== undefined && (
        <button
          type="button"
          onClick={() => {
            setValue(outside);
          }}
        >
          change from outside
        </button>
      )}
    </>
  );
}

describe("ExprInput", () => {
  it("passes on each expression that reads, and holds saving while the text doesn't", async () => {
    const user = userEvent.setup();
    const onValue = vi.fn();
    const onValidity = vi.fn();
    render(<Holder start={{ col: "a.reference" }} onValue={onValue} onValidity={onValidity} />, { wrapper });
    const input = screen.getByRole("textbox", { name: "Which items" });
    expect(input).toHaveValue("a.reference");
    expect(onValidity).toHaveBeenLastCalledWith("scope", true);

    await user.clear(input);
    await user.type(input, "eq(a.reference, 'X'");
    expect(onValidity).toHaveBeenLastCalledWith("scope", false);
    expect(input).toHaveAccessibleDescription(/\(at \d+\)/);

    await user.type(input, ")");
    expect(onValidity).toHaveBeenLastCalledWith("scope", true);
    expect(onValue).toHaveBeenLastCalledWith({ fn: "eq", args: [{ col: "a.reference" }, { lit: "X", type: "string" }] });
    expect(input).toHaveValue("eq(a.reference, 'X')"); // what was typed stays as typed
  });

  it("leaves an optional expression empty", async () => {
    const user = userEvent.setup();
    const onValue = vi.fn();
    render(<Holder start={{ col: "a.reference" }} optional onValue={onValue} onValidity={vi.fn()} />, { wrapper });
    await user.clear(screen.getByRole("textbox", { name: "Which items" }));
    expect(onValue).toHaveBeenLastCalledWith(null);
  });

  it("shows a value changed from outside, and forgets text that didn't read", async () => {
    const user = userEvent.setup();
    const onValidity = vi.fn();
    render(<Holder start={{ col: "a.reference" }} onValue={vi.fn()} onValidity={onValidity} outside={{ col: "a.amount_minor" }} />, {
      wrapper,
    });
    const input = screen.getByRole("textbox", { name: "Which items" });
    await user.type(input, "(");
    expect(onValidity).toHaveBeenLastCalledWith("scope", false);
    await user.click(screen.getByRole("button", { name: "change from outside" }));
    expect(input).toHaveValue("a.amount_minor");
    expect(onValidity).toHaveBeenLastCalledWith("scope", true);
  });

  it("holds nothing up once it is gone", async () => {
    const user = userEvent.setup();
    const onValidity = vi.fn();
    const { unmount } = render(<Holder start={null} onValue={vi.fn()} onValidity={onValidity} />, { wrapper });
    await user.type(screen.getByRole("textbox", { name: "Which items" }), "a.");
    expect(onValidity).toHaveBeenLastCalledWith("scope", false);
    act(() => {
      unmount();
    });
    expect(onValidity).toHaveBeenLastCalledWith("scope", true);
  });

  it("offers the side's fields to pick from", async () => {
    const user = userEvent.setup();
    const onValue = vi.fn();
    render(<Holder start={null} onValue={onValue} onValidity={vi.fn()} />, { wrapper });
    await user.click(screen.getByRole("button", { name: "Pick a field for Which items" }));
    await user.click(await screen.findByRole("menuitem", { name: "a.amount_minor" }));
    expect(onValue).toHaveBeenLastCalledWith({ col: "a.amount_minor" });
    expect(screen.getByRole("textbox", { name: "Which items" })).toHaveValue("a.amount_minor");
  });
});
