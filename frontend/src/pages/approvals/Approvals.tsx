// Approvals (Stage 9a; Closewise's design since Stage 14): journals waiting at a level the caller may approve now,
// oldest wait first within a page. Stage 12a: a page at a time, however many wait.

import { Paper } from "@mantine/core";

import { useJournals } from "../../api/queries";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { t } from "../../i18n/i18n";
import { Empty } from "../../ui/page";
import { JournalTable } from "../journals/JournalTable";

const PAGE = 50;

export function Approvals() {
  const workspace = useWorkspace();
  const pager = usePager({ entity: workspace.entity });
  const awaiting = useJournals({ awaiting: "me", entity_id: workspace.entity, limit: PAGE, cursor: pager.cursor });
  const items = [...(awaiting.data?.items ?? [])].sort((a, b) => (a.level_since ?? "").localeCompare(b.level_since ?? ""));
  return (
    <>
      <PageHeader
        title={t("approvals.title")}
        subtitle={t("approvals.intro")}
        crumbs={[{ label: t("nav.module.journals") }, { label: t("approvals.title") }]}
      />
      {awaiting.isPending ? (
        <Loading />
      ) : awaiting.isError ? (
        <ProblemNotice error={awaiting.error} onRetry={() => void awaiting.refetch()} />
      ) : items.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("approvals.empty")}</Empty>
        </Paper>
      ) : (
        <JournalTable
          journals={items}
          label={t("approvals.title")}
          columns={["number", "description", "amount", "level", "preparedBy", "waiting"]}
        />
      )}
      <Pager pager={pager} nextCursor={awaiting.data?.next_cursor} busy={awaiting.isPlaceholderData} />
    </>
  );
}
