// The event type and account mapping builders on screen (Stage 16e-2): each lays out a version the server keeps and
// writes it back unchanged, and the mapping builder takes its rows from a CSV file and tells an account's problem.

import { MantineProvider } from "@mantine/core";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { parseJson } from "../../api/json";
import { theme } from "../../app/brand";
import { CATALOG, EVENT_TYPES, MAPPINGS, setupOf, there } from "../../test/journaling";
import { EventTypeBuilder } from "./EventTypeBuilder";
import { MappingBuilder } from "./MappingBuilder";

function shown(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } } });
  client.setQueryData(["journaling-catalog"], CATALOG);
  client.setQueryData(["configs", "journaling-setup"], setupOf());
  return render(
    <MantineProvider theme={theme}>
      <QueryClientProvider client={client}>
        <MemoryRouter>{ui}</MemoryRouter>
      </QueryClientProvider>
    </MantineProvider>,
  );
}

const props = { effective: "2026-12-01", configId: undefined, crumbs: [] };

/** The specification the JSON tab shows. */
async function asJson(): Promise<unknown> {
  await userEvent.click(screen.getByRole("tab", { name: "JSON" }));
  return parseJson(screen.getByRole<HTMLTextAreaElement>("textbox", { name: "The specification as JSON" }).value);
}

describe("the event type builder", () => {
  it("lays out a sample's sources, lookups and mapping, and writes it back unchanged", async () => {
    const fee = there(EVENT_TYPES.find((e) => (e as { event_type: string }).event_type === "PSP_FEE"));
    shown(<EventTypeBuilder {...props} start={fee} configId="sample_psp_fee" />);
    const stripe = screen.getByRole("region", { name: "Source 1: stripe_charges" });
    expect(within(stripe).getByRole("textbox", { name: "Rows it keeps" })).toHaveValue("and(eq(type, 'charge'), gt(fee, 0))");
    expect(within(stripe).getByRole("textbox", { name: "landing.orders.order_id is" })).toHaveValue("order_ref");
    expect(within(stripe).getByRole("textbox", { name: "amount_fee from" })).toHaveValue("fee");
    expect(screen.getByRole("region", { name: "Source 2: adyen_settled" })).toBeInTheDocument();
    expect(await asJson()).toEqual(fee);
  });

  it("starts a new one with a source, and says what the contract would refuse", async () => {
    shown(<EventTypeBuilder {...props} start={{}} />);
    expect(screen.getByRole("heading", { level: 1, name: "New event type" })).toBeInTheDocument();
    const source = screen.getByRole("region", { name: "Source 1: source_1" });
    await userEvent.type(screen.getByRole("textbox", { name: "Code" }), "x1");
    expect(screen.getByText("3 to 64 capital letters, digits and underscores, starting with a letter.")).toBeInTheDocument();
    await userEvent.click(within(source).getByRole("button", { name: "Add a lookup" }));
    expect(within(source).getByRole("textbox", { name: "Alias" })).toHaveValue("lookup_1");
    expect(within(source).getAllByText("Every source maps this field.")).toHaveLength(3);
  });
});

describe("the account mapping builder", () => {
  it("lays out a sample's keys and rows, and writes it back unchanged", async () => {
    const mapping = there(MAPPINGS[0]) as { keys: string[]; rows: unknown[] };
    shown(<MappingBuilder {...props} start={mapping} configId="a_mapping" />);
    expect(screen.getByRole("textbox", { name: "Key 1" })).toHaveValue(mapping.keys[0]);
    expect(screen.getByRole("region", { name: `Rows (${String(mapping.rows.length)})` })).toBeInTheDocument();
    expect(await asJson()).toEqual(mapping);
  });

  it("takes its rows from a CSV file, and tells an account that isn't in the chart", async () => {
    shown(<MappingBuilder {...props} start={{}} />);
    await userEvent.type(screen.getByRole("textbox", { name: "Key 1" }), "Payment provider");
    await userEvent.click(screen.getByRole("button", { name: "Add a key" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Key 2" }), "Program");
    const file = new File(["Payment provider,Program,account\r\nstripe,marketplace,5030\r\nadyen,consignment,6O30\r\n"], "fees.csv", {
      type: "text/csv",
    });
    await userEvent.upload(screen.getByLabelText("Import rows from CSV"), file);
    expect(await screen.findByText("Rows imported: 2.")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Row 2, Program" })).toHaveValue("consignment");
    expect(screen.getByText("This account isn't in the chart.")).toBeInTheDocument(); // 6O30: a letter O
    const account = screen.getByRole("combobox", { name: "Row 2, account" });
    await userEvent.clear(account);
    await userEvent.type(account, "6030");
    expect(screen.queryByText("This account isn't in the chart.")).not.toBeInTheDocument();

    const wrong = new File(["Program,Payment provider,account\r\n"], "swapped.csv", { type: "text/csv" });
    await userEvent.upload(screen.getByLabelText("Import rows from CSV"), wrong);
    expect(await screen.findByText(/Line 1: the header must name the keys in order, then account/)).toBeInTheDocument();
    expect(await asJson()).toMatchObject({
      keys: ["Payment provider", "Program"],
      rows: [
        { match: ["stripe", "marketplace"], account: "5030" },
        { match: ["adyen", "consignment"], account: "6030" },
      ],
    });
  });
});
