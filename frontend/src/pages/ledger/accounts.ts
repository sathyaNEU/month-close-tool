// What the ledger's pages need to show an entity's accounts and amounts (Stage 9b).

import { useSetup } from "../../api/queries";

/** The entity's account names, and its functional currency with that currency's decimals. */
export function useAccounts(entity: string): { names: Map<string, string>; currency: string; exponent: number } {
  const setup = useSetup(entity);
  const currency = setup.data?.entity.functional_currency ?? "USD";
  return {
    names: new Map((setup.data?.chart.accounts ?? []).map((a) => [a.code, a.name])),
    currency,
    exponent: setup.data?.currency_exponents[currency] ?? 2,
  };
}
