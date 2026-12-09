// What the journal pages share (Stage 9a).

import { useSetup } from "../../api/queries";
import type { JournalSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Money } from "../../components/common";
import { t } from "../../i18n/i18n";

/** Minor units per currency, from the active configuration (every currency's, whichever entity it came with). */
export function useExponents(entityId?: string): ((currency: string) => number) | undefined {
  const workspace = useWorkspace();
  const readable = workspace.entitiesWhere("journal.read");
  const chosen = workspace.entity !== undefined && readable.includes(workspace.entity) ? workspace.entity : readable[0];
  const setup = useSetup(entityId ?? chosen);
  const exponents = setup.data?.currency_exponents;
  return exponents === undefined ? undefined : (currency) => exponents[currency] ?? 2;
}

export function journalNumber(j: Pick<JournalSummary, "entity_id" | "number">): string {
  return t("journals.number", { entity: j.entity_id, number: j.number });
}

export function JournalAmount({ journal, exponent }: { journal: JournalSummary; exponent: ((c: string) => number) | undefined }) {
  if (exponent === undefined) return <span className="muted">…</span>;
  return <Money minor={journal.total_debit_minor} currency={journal.currency} exponent={exponent(journal.currency)} />;
}

export function levelText(j: JournalSummary): string {
  return j.status === "pending_approval" && j.current_level !== null && j.required_levels !== null
    ? t("journals.level", { level: j.current_level, levels: j.required_levels })
    : "";
}
