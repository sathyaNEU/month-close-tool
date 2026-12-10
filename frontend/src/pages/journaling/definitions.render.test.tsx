// The definition builder and the Definitions page (Stage 16e-3): a sample definition laid out, said in words and
// written back unchanged; a new one's lines and a line's account from a mapping; and the three kinds listed with what
// uses each.

import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { parseJson } from "../../api/json";
import type { WhoAmI } from "../../api/types";
import { theme } from "../../app/brand";
import { WorkspaceProvider } from "../../app/workspace";
import { CATALOG, DEFINITIONS, setupOf, there } from "../../test/journaling";
import { DefinitionBuilder } from "./DefinitionBuilder";
import { DefinitionsPage } from "./DefinitionsPage";

const ME: WhoAmI = {
  user_id: "1001",
  email: "author@example.test",
  display_name: "An author",
  entities: ["US01"],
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
  client.setQueryData(["journaling-catalog"], CATALOG);
  client.setQueryData(["configs", "journaling-setup"], setupOf());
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

const props = { effective: "2026-12-01", configId: undefined, crumbs: [] };
const FEE = there(DEFINITIONS.find((d) => (d as { definition_id: string }).definition_id === "sample_psp_fee"));

describe("the definition builder", () => {
  it("lays out a sample's lines, says its period and lines in words, and writes it back unchanged", async () => {
    shown(<DefinitionBuilder {...props} start={FEE} configId="sample_psp_fee" />);
    const fee = screen.getByRole("region", { name: "Line 1: fee" });
    expect(within(fee).getByRole<HTMLInputElement>("combobox", { name: "Account mapping" }).value).toMatch(
      /^sample_processing_fee_account: /,
    );
    expect(within(fee).getByRole("textbox", { name: "Amount" })).toHaveValue("amount_fee");
    const words = screen.getByRole("region", { name: "In words" });
    expect(within(words).getByText(/^PSP_FEE from landing\.stripe_balance_transactions books in the month of date_of\(created\)\.$/)).toBeInTheDocument();
    expect(within(words).getByText(/^When that month takes no more automated entries \(soft-closed, closed or locked\)/)).toBeInTheDocument();
    expect(words).toHaveTextContent(/fee: Debit the account sample_processing_fee_account maps .* to with amount_fee/);
    await userEvent.click(screen.getByRole("tab", { name: "JSON" }));
    const json = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "The specification as JSON" }).value;
    expect(parseJson(json)).toEqual(FEE);
  });

  it("starts a new one with a debit and a credit, and takes a line's account from a mapping", async () => {
    shown(<DefinitionBuilder {...props} start={{}} />);
    expect(screen.getByRole("heading", { level: 1, name: "New automated journal definition" })).toBeInTheDocument();
    const first = screen.getByRole("region", { name: "Line 1: line_1" });
    expect(screen.getByRole("region", { name: "Line 2: line_2" })).toBeInTheDocument();
    expect(screen.getByText("Choose at least one event type.")).toBeInTheDocument();
    expect(within(first).getByText("Required.")).toBeInTheDocument(); // its amount, still to write
    await userEvent.click(within(first).getByText("From a mapping"));
    expect(within(first).getByRole("combobox", { name: "Account mapping" })).toBeInTheDocument();
    expect(within(first).queryByRole("combobox", { name: "Account" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add a line" }));
    expect(screen.getByRole("region", { name: "Line 3: line_3" })).toBeInTheDocument();
  });
});

describe("the Definitions page", () => {
  it("lists the definitions, event types and mappings, with what uses each", async () => {
    shown(<DefinitionsPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Journaling definitions" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: `Definitions (${String(DEFINITIONS.length)})` })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New definition" })).toHaveAttribute("href", "/admin/configurations/auto-journal-definitions/new");
    const definitions = screen.getByRole("table", { name: "Automated journal definitions" });
    expect(within(definitions).getAllByRole("row")).toHaveLength(DEFINITIONS.length + 1);
    await userEvent.click(screen.getByRole("tab", { name: /^Event types/ }));
    const types = screen.getByRole("table", { name: "Event types" });
    const refund = within(types).getByRole("row", { name: /^ORDER_REFUND / });
    expect(within(refund).getAllByRole("cell").at(3)).toHaveTextContent("4"); // before and after the trigger, partial, clawback
    await userEvent.click(screen.getByRole("tab", { name: /^Account mappings/ }));
    const receivable = within(screen.getByRole("table", { name: "Account mappings" })).getByRole("row", {
      name: /^sample_psp_receivable_account /,
    });
    expect(within(receivable).getAllByRole("cell").at(5)).toHaveTextContent("8");
  });
});
