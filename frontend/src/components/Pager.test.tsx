// The pager (Stage 12a): it keeps the cursors that led to the page shown, goes back through them, and starts again at
// page one when the list's filters change.

import { act, render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MantineProvider } from "@mantine/core";
import type { ReactNode } from "react";

import { theme } from "../app/brand";
import { Pager, usePager } from "./Pager";

/** The UI's components are Mantine's (Stage 14): they read the theme from its provider. */
function wrapper({ children }: { children: ReactNode }) {
  return <MantineProvider theme={theme}>{children}</MantineProvider>;
}

describe("usePager", () => {
  it("moves forward on each next cursor and back through them", () => {
    const { result } = renderHook(({ filters }) => usePager(filters), { initialProps: { filters: { q: "a" } } });
    expect([result.current.page, result.current.cursor]).toEqual([1, undefined]);
    act(() => {
      result.current.next("c1");
    });
    act(() => {
      result.current.next("c2");
    });
    expect([result.current.page, result.current.cursor]).toEqual([3, "c2"]);
    act(() => {
      result.current.previous();
    });
    expect([result.current.page, result.current.cursor]).toEqual([2, "c1"]);
  });

  it("starts again at page one when the filters change", () => {
    const { result, rerender } = renderHook(({ filters }) => usePager(filters), {
      initialProps: { filters: { q: "a" } },
    });
    act(() => {
      result.current.next("c1");
    });
    rerender({ filters: { q: "ab" } });
    expect([result.current.page, result.current.cursor]).toEqual([1, undefined]);
  });
});

describe("Pager", () => {
  it("shows nothing for a list that fits on one page", () => {
    const { result } = renderHook(() => usePager({}));
    render(<Pager pager={result.current} nextCursor={null} />, { wrapper });
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("offers the next page while there is one, and the previous one after the first", async () => {
    const user = userEvent.setup();
    const { result } = renderHook(() => usePager({}));
    const { rerender } = render(<Pager pager={result.current} nextCursor="c1" />, { wrapper });
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    rerender(<Pager pager={result.current} nextCursor={null} />);
    expect(screen.getByText("Page 2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Previous page" })).toBeEnabled();
  });
});
