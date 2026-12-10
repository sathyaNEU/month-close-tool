// Reconciliation profiles built on screen (Stage 17d-2): the sample set read and written back unchanged, a new
// profile's defaults, the problems the contract would refuse, and the builder laying out the sample and adding a
// profile.

import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { stringifyJson } from "../../api/json";
import type { WhoAmI } from "../../api/types";
import { theme } from "../../app/brand";
import { WorkspaceProvider } from "../../app/workspace";
import { specs, there } from "../../test/journaling";
import { ProfilesBuilder } from "./ProfilesBuilder";
import { asProfile, asProfiles, newProfile, profileProblems, setProblems } from "./profileSpecs";

const SAMPLE = there(specs("reconciliation-profiles")[0]);
const plain = (value: unknown): unknown => JSON.parse(stringifyJson(value));

describe("reconciliation profiles' specification (Stage 17d-2)", () => {
  it("reads the sample set and writes it back unchanged", () => {
    const read = asProfiles(SAMPLE);
    expect(read.profiles.map((p) => p.profile_id)).toContain("carrier_accrual");
    expect(plain(read)).toEqual(plain(SAMPLE));
    expect(setProblems(read)).toEqual([]);
    expect(read.profiles.flatMap(profileProblems)).toEqual([]);
  });

  it("starts a new profile with the contract's defaults and an id not taken", () => {
    const fresh = newProfile(["profile_1"]);
    expect(fresh.profile_id).toBe("profile_2");
    expect([fresh.risk, fresh.frequency, fresh.supporting, fresh.template, fresh.tolerance_bps]).toEqual([
      "medium",
      "monthly",
      "entered",
      "standard",
      0,
    ]);
    expect(profileProblems(fresh)).toEqual(["name", "account", "people"]);
  });

  it("tells what the contract would refuse in a profile", () => {
    const base = asProfile({ profile_id: "cash", name: "Cash", account: "1010", preparer: "1001", reviewer: "1004" });
    expect(profileProblems(base)).toEqual([]);
    expect(profileProblems({ ...base, risk: "high" })).toEqual(["high_needs_approver"]);
    expect(profileProblems({ ...base, approver: "1005" })).toEqual(["approver_only_high"]);
    expect(profileProblems({ ...base, reviewer: "1001" })).toEqual(["same_people"]);
    expect(profileProblems({ ...base, template: "prepaid" })).toEqual(["schedule"]);
    expect(profileProblems({ ...base, template: "bank", supporting: "psp_balance" })).toEqual(["bank_entered"]);
    expect(profileProblems({ ...base, supporting: "match_set" })).toEqual(["matching"]);
    expect(profileProblems({ ...base, auto_certify: "matched" })).toEqual(["matched_needs_match_set"]);
    expect(profileProblems({ ...base, stale_after_days: 10 })).toEqual(["stale_only_matched"]);
    expect(profileProblems({ ...base, group: ["1010"] })).toEqual(["group"]);
    expect(profileProblems({ ...base, tolerance_bps: 10_001 })).toEqual(["bps"]);
    const twice = { question_id: "q", text: "Attached?" };
    expect(profileProblems({ ...base, checklist: [twice, twice] })).toEqual(["question"]);
  });

  it("tells what the contract would refuse in the set", () => {
    const one = asProfile({ profile_id: "cash", name: "Cash", account: "1010", preparer: "1001", reviewer: "1004" });
    const other = { ...one, profile_id: "cash_two", account: "1020", group: ["1010"] };
    expect(setProblems({ profiles_id: "x", name: "", profiles: [], statements: { prepare: null, review: null, approve: null } })).toEqual([
      { kind: "id" },
      { kind: "name" },
      { kind: "none" },
    ]);
    const set = { profiles_id: "cash_profiles", name: "Cash", profiles: [one, other, one], statements: { prepare: null, review: null, approve: null } };
    expect(setProblems(set)).toEqual([{ kind: "twice", profile: "cash" }, { kind: "account_twice", account: "1010" }]);
    const apart = { ...set, profiles: [{ ...one, entities: ["US01"] }, { ...other, entities: ["EU01"] }] };
    expect(setProblems(apart)).toEqual([]);
  });
});

const ME: WhoAmI = {
  user_id: "1004",
  email: "approver@example.test",
  display_name: "An author",
  entities: ["US01", "EU01"],
  roles: [["config_author", "GLOBAL"]],
  own_roles: [["config_author", "GLOBAL"]],
  via_groups: [],
  groups: [],
  groups_known: true,
  permissions: { GLOBAL: ["config.read", "config.author"] },
  request_id: null,
};

function shown(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } } });
  client.setQueryData(["configs", "match-sets"], { items: [] });
  return render(
    <MantineProvider theme={theme}>
      <QueryClientProvider client={client}>
        <WorkspaceProvider me={ME}>
          <MemoryRouter>{ui}</MemoryRouter>
        </WorkspaceProvider>
      </QueryClientProvider>
    </MantineProvider>,
  );
}

describe("the profiles builder (Stage 17d-2)", () => {
  it("lays out the sample set's profiles, and edits one in its form", async () => {
    shown(<ProfilesBuilder start={SAMPLE} effective="2026-12-01" configId="sample_reconciliations" crumbs={[]} />);
    const table = screen.getByRole("table", { name: "Profiles" });
    const cash = within(table).getByRole("row", { name: /cash_operating/ });
    expect(cash).toHaveTextContent("1001 → 1004 → 1005");
    expect(cash).toHaveTextContent("None");
    await userEvent.click(within(cash).getByRole("button", { name: "Edit cash_operating" }));
    const form = screen.getByRole("region", { name: "Profile cash_operating" });
    expect(within(form).getByRole("textbox", { name: "Question 1" })).toHaveValue(
      "Is the bank statement for the period's last day attached to the supporting balance's note?",
    );
    await userEvent.clear(within(form).getByRole("textbox", { name: /^Approver/ }));
    expect(within(form).getByText("A high-risk profile needs an approver.")).toBeInTheDocument();
    expect(cash).toHaveTextContent("1 to fix");
  });

  it("adds a profile with its defaults, its problems shown until it is filled in", async () => {
    shown(<ProfilesBuilder start={SAMPLE} effective="2026-12-01" configId={undefined} crumbs={[]} />);
    await userEvent.click(screen.getByRole("button", { name: "Add a profile" }));
    const form = screen.getByRole("region", { name: /^Profile profile_\d+$/ });
    expect(within(form).getByText("It needs a name, up to 200 characters.")).toBeInTheDocument();
    await userEvent.type(within(form).getByRole("textbox", { name: "Name" }), "Prepaid insurance");
    expect(within(form).queryByText("It needs a name, up to 200 characters.")).toBeNull();
  });
});
