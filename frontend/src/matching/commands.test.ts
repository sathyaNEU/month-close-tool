import { describe, expect, it } from "vitest";

import { allows, byHand, manualDifference, NO_CURRENCY, reasonProblem, reasonsFor, withReasonCodes } from "./commands";
import { DEFAULT_MANUAL, type CommandName, type ReasonCodeSpec } from "./spec";

const item = (role: string, amount: bigint, currency = "USD", status: "open" | "held" | "matched" = "open") => ({
  role,
  amount_minor: amount,
  currency,
  status,
});

describe("a match by hand", () => {
  it("figures its difference as an automatic group's", () => {
    expect(manualDifference([item("a", 100n), item("b", 100n)])).toBe(0n);
    expect(manualDifference([item("a", -100n), item("b", 90n)])).toBe(10n);
    expect(manualDifference([item("a", 60n), item("a", 40n), item("b", 120n)])).toBe(-20n);
    expect(manualDifference([item("a", 100n), item("b", 60n), item("c", 40n)])).toBe(0n);
    expect(manualDifference([item("a", 100n), item("a", -95n)])).toBe(5n); // one side nets
  });

  it("is held to the match set's limits, and a difference waits for a second person", () => {
    expect(byHand([item("a", 100n), item("b", 100n)], DEFAULT_MANUAL)).toEqual({
      currency: "USD",
      currencies: ["USD"],
      difference: 0n,
      refusal: null,
      secondPerson: false,
    });
    expect(byHand([item("a", 100n), item("b", 90n)], DEFAULT_MANUAL).refusal).toBe("beyond");
    const wide = { ...DEFAULT_MANUAL, max_difference_minor: 10 };
    expect(byHand([item("a", 100n), item("b", 90n)], wide)).toMatchObject({ refusal: null, secondPerson: true });
    expect(byHand([item("a", 100n), item("b", 100n)], { ...wide, second_person: "always" }).secondPerson).toBe(true);
  });

  it("across currencies needs a match set that allows it, and a second person", () => {
    const across = [item("a", 100n, "USD"), item("b", 90n, "EUR")];
    expect(byHand(across, DEFAULT_MANUAL)).toMatchObject({ currencies: ["EUR", "USD"], refusal: "oneCurrency" });
    expect(byHand(across, { ...DEFAULT_MANUAL, one_currency: false })).toMatchObject({
      currency: NO_CURRENCY,
      difference: 0n,
      refusal: null,
      secondPerson: true,
    });
  });
});

describe("what a selection allows", () => {
  it("takes items in the statuses each command takes", () => {
    expect(allows("manual_match", [item("a", 1n), item("b", 1n, "USD", "held")])).toBe(true);
    expect(allows("manual_match", [item("a", 1n)])).toBe(false); // two or more
    expect(allows("hold", [item("a", 1n), item("b", 1n, "USD", "held")])).toBe(false);
    expect(allows("release", [item("a", 1n, "USD", "held")])).toBe(true);
    expect(allows("release", [item("a", 1n, "USD", "matched")])).toBe(false);
  });

  it("checks a reason code as the server does", () => {
    expect(reasonProblem("")).toBe(false);
    expect(reasonProblem("wrong_pair")).toBe(false);
    expect(reasonProblem("Wrong Pair")).toBe(true);
    expect(reasonProblem("ab")).toBe(true);
  });
});

describe("a match set's reasons (Stage 15b-3)", () => {
  const wrongPair: ReasonCodeSpec = { code: "wrong_pair", label: "Not the same payment", kinds: ["reject", "unmatch"] };
  const timing: ReasonCodeSpec = { code: "timing_difference", label: "A timing difference", kinds: ["manual_match"] };
  const required: CommandName[] = ["unmatch", "manual_match"];
  const spec = { reason_codes: [wrongPair, timing], reason_required: required };

  it("offers a command the codes for it, and says whether it must give one", () => {
    expect(reasonsFor(spec, "unmatch")).toEqual({ codes: [wrongPair], required: true });
    expect(reasonsFor(spec, "reject")).toEqual({ codes: [wrongPair], required: false });
    expect(reasonsFor(spec, "hold")).toEqual({ codes: [], required: false });
    expect(reasonsFor(undefined, "unmatch")).toEqual({ codes: [], required: false }); // still loading
    expect(reasonsFor({}, "unmatch")).toEqual({ codes: [], required: false }); // a version from before 15b-3
  });

  it("asks for a reason only while a code is for the command, as the server requires", () => {
    expect(withReasonCodes(spec, [timing])).toEqual({ reason_codes: [timing], reason_required: ["manual_match"] });
    expect(withReasonCodes(spec, [])).toEqual({ reason_codes: [], reason_required: [] });
    expect(withReasonCodes({}, [wrongPair])).toEqual({ reason_codes: [wrongPair], reason_required: [] });
  });
});
