// Journaling and posting runs (Stage 9c): each run for the working entity with its outcome, refreshed while one is
// still running, and starting one where the caller may: journaling the entity's data (the controller), and posting
// its approved journals to the ledger (never the requester's own journals: the server leaves them out).

import {
  Button,
  InlineNotification,
  Tab,
  TabList,
  TabPanel,
  TabPanels,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  Tag,
} from "@carbon/react";

import { useJournalingRuns, usePeriods, usePostingRuns, useStartRun } from "../../api/queries";
import type { JournalingRun, PostingRun } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";

const TAG: Record<string, "blue" | "green" | "red" | "magenta"> = {
  running: "blue",
  posting: "blue",
  reconciled: "green",
  failed: "red",
  refused: "magenta",
};

function RunTag({ status }: { status: string }) {
  return (
    <Tag type={TAG[status] ?? "blue"} size="sm">
      {t(`runs.status.${status as "running"}`)}
    </Tag>
  );
}

export function RunsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("runs.title")} subtitle={t("context.pickEntity")} />;
  return (
    <>
      <PageHeader title={t("runs.title")} subtitle={t("runs.intro", { entity })} />
      <Tabs>
        <TabList aria-label={t("runs.title")}>
          <Tab>{t("runs.tab.journaling")}</Tab>
          <Tab>{t("runs.tab.posting")}</Tab>
        </TabList>
        <TabPanels>
          <TabPanel>
            <Journaling entity={entity} />
          </TabPanel>
          <TabPanel>
            <Posting entity={entity} />
          </TabPanel>
        </TabPanels>
      </Tabs>
    </>
  );
}

function Journaling({ entity }: { entity: string }) {
  const workspace = useWorkspace();
  const pager = usePager({ entity }); // Stage 12a: newest first, a page at a time
  const runs = useJournalingRuns(entity, pager.cursor);
  const { journaling } = useStartRun(entity);
  const label = t("runs.tab.journaling");
  return (
    <>
      <p className="ledger-intro">{t("runs.journaling.intro")}</p>
      {workspace.can("journaling.run", entity) && (
        <div className="helper-block">
          <Button
            disabled={journaling.isPending}
            onClick={() => {
              journaling.mutate();
            }}
          >
            {t("runs.journaling.start")}
          </Button>
        </div>
      )}
      {journaling.isSuccess && (
        <InlineNotification kind="success" title={t("runs.started")} hideCloseButton lowContrast />
      )}
      {journaling.isError && <ProblemNotice error={journaling.error} />}
      {runs.isPending ? (
        <Loading />
      ) : runs.isError ? (
        <ProblemNotice error={runs.error} onRetry={() => void runs.refetch()} />
      ) : runs.data.items.length === 0 ? (
        <p className="empty-state">{t("runs.none")}</p>
      ) : (
        <div className="table-scroll" role="region" aria-label={label} tabIndex={0} aria-busy={runs.isFetching}>
          <Table size="sm" aria-label={label}>
            <TableHead>
              <TableRow>
                <TableHeader>{t("runs.col.requested")}</TableHeader>
                <TableHeader>{t("runs.col.by")}</TableHeader>
                <TableHeader>{t("runs.col.status")}</TableHeader>
                <TableHeader className="cell-number">{t("runs.col.events")}</TableHeader>
                <TableHeader className="cell-number">{t("runs.col.linesWritten")}</TableHeader>
                <TableHeader className="cell-number">{t("runs.col.suspense")}</TableHeader>
                <TableHeader>{t("runs.col.reason")}</TableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {runs.data.items.map((r: JournalingRun) => (
                <TableRow key={r.run_id}>
                  <TableCell className="cell-date">{formatDateTime(r.requested_at)}</TableCell>
                  <TableCell>
                    <PersonName id={r.requested_by} />
                  </TableCell>
                  <TableCell>
                    <RunTag status={r.status} />
                  </TableCell>
                  <TableCell className="cell-number">{r.events ?? ""}</TableCell>
                  <TableCell className="cell-number">{r.lines_written ?? ""}</TableCell>
                  <TableCell className="cell-number">{r.suspense_lines ?? ""}</TableCell>
                  <TableCell className="prewrap">{r.reason ?? ""}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      <Pager pager={pager} nextCursor={runs.data?.next_cursor} busy={runs.isPlaceholderData} />
    </>
  );
}

function Posting({ entity }: { entity: string }) {
  const workspace = useWorkspace();
  const pager = usePager({ entity });
  const runs = usePostingRuns(entity, pager.cursor);
  const { posting } = useStartRun(entity);
  const label = t("runs.tab.posting");
  return (
    <>
      <p className="ledger-intro">{t("runs.posting.intro")}</p>
      {workspace.can("journal.post", entity) && (
        <div className="helper-block">
          <Button
            disabled={posting.isPending}
            onClick={() => {
              posting.mutate();
            }}
          >
            {t("runs.posting.start")}
          </Button>
        </div>
      )}
      {posting.isSuccess && (
        <InlineNotification
          kind="success"
          title={t("runs.posting.started", { count: posting.data.journal_count, skipped: posting.data.skipped.length })}
          hideCloseButton
          lowContrast
        />
      )}
      {posting.isError && <ProblemNotice error={posting.error} />}
      {runs.isPending ? (
        <Loading />
      ) : runs.isError ? (
        <ProblemNotice error={runs.error} onRetry={() => void runs.refetch()} />
      ) : runs.data.items.length === 0 ? (
        <p className="empty-state">{t("runs.none")}</p>
      ) : (
        <div className="table-scroll" role="region" aria-label={label} tabIndex={0} aria-busy={runs.isFetching}>
          <Table size="sm" aria-label={label}>
            <TableHead>
              <TableRow>
                <TableHeader>{t("runs.col.requested")}</TableHeader>
                <TableHeader>{t("runs.col.by")}</TableHeader>
                <TableHeader>{t("runs.col.status")}</TableHeader>
                <TableHeader className="cell-number">{t("runs.col.journals")}</TableHeader>
                <TableHeader className="cell-number">{t("runs.col.written")}</TableHeader>
                <TableHeader className="cell-number">{t("runs.col.skipped")}</TableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {runs.data.items.map((r: PostingRun) => (
                <TableRow key={r.run_id}>
                  <TableCell className="cell-date">{formatDateTime(r.requested_at)}</TableCell>
                  <TableCell>
                    <PersonName id={r.requested_by} />
                  </TableCell>
                  <TableCell>
                    <RunTag status={r.status} />
                  </TableCell>
                  <TableCell className="cell-number">{r.journal_count}</TableCell>
                  <TableCell className="cell-number">{r.written ?? ""}</TableCell>
                  <TableCell className="cell-number">{r.skipped.length}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      <Pager pager={pager} nextCursor={runs.data?.next_cursor} busy={runs.isPlaceholderData} />
    </>
  );
}
