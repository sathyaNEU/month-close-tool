// Matching runs (Stage 15c): every match set's runs in the working entity, newest first, a page at a time, each with
// what it matched, suggested and left open, or why it was refused or failed.

import { Paper, Stack } from "@mantine/core";

import { useMatchingRuns } from "../../api/queries";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { t } from "../../i18n/i18n";
import { Empty, RecordTable } from "../../ui/page";
import { MATCHING, runColumns } from "./shared";

export function MatchingRunsPage() {
  const workspace = useWorkspace();
  const entity = workspace.entity;
  const pager = usePager({ entity });
  const runs = useMatchingRuns(entity, undefined, pager.cursor);
  const crumbs = [MATCHING, { label: t("nav.matchingRuns") }];
  if (entity === undefined) {
    return <PageHeader title={t("matching.runs.title")} subtitle={t("context.pickEntity")} crumbs={crumbs} />;
  }
  if (!workspace.can("matching.read", entity)) {
    return <PageHeader title={t("matching.runs.title")} subtitle={t("matching.runs.notAllowed")} crumbs={crumbs} />;
  }
  return (
    <>
      <PageHeader title={t("matching.runs.title")} subtitle={t("matching.runs.intro", { entity })} crumbs={crumbs} />
      {runs.isPending ? (
        <Loading />
      ) : runs.isError ? (
        <ProblemNotice error={runs.error} />
      ) : runs.data.items.length === 0 ? (
        <Empty>{t("matching.runs.empty")}</Empty>
      ) : (
        <Stack gap="sm">
          <Paper withBorder radius="md">
            <RecordTable
              label={t("matching.runs.title")}
              rows={runs.data.items}
              rowKey={(run) => run.run_id}
              columns={runColumns(true)}
            />
          </Paper>
          <Pager pager={pager} nextCursor={runs.data.next_cursor} busy={runs.isPlaceholderData} />
        </Stack>
      )}
    </>
  );
}
