// Approvals (Stage 9a): journals waiting at a level the caller may approve now, oldest wait first.

import { TableContainer } from "@carbon/react";

import { useJournals } from "../../api/queries";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import { JournalTable } from "../journals/JournalTable";

export function Approvals() {
  const workspace = useWorkspace();
  const awaiting = useJournals({ awaiting: "me", entity_id: workspace.entity, limit: 500 });
  const items = [...(awaiting.data?.items ?? [])].sort((a, b) => (a.level_since ?? "").localeCompare(b.level_since ?? ""));
  return (
    <>
      <PageHeader title={t("approvals.title")} subtitle={t("approvals.intro")} />
      <TableContainer>
        {awaiting.isPending ? (
          <Loading />
        ) : awaiting.isError ? (
          <ProblemNotice error={awaiting.error} onRetry={() => void awaiting.refetch()} />
        ) : items.length === 0 ? (
          <p className="empty-state">{t("approvals.empty")}</p>
        ) : (
          <JournalTable
            journals={items}
            label={t("approvals.title")}
            columns={["number", "description", "amount", "level", "preparedBy", "waiting"]}
          />
        )}
      </TableContainer>
    </>
  );
}
