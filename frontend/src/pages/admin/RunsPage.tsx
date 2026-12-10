// Journaling and posting runs (Stage 9c; Closewise's design since Stage 14): each run for the working entity with its
// outcome, refreshed while one is still running, and starting one where the caller may: journaling the entity's data
// (the controller), and posting its approved journals to the ledger (never the requester's own journals: the server
// leaves them out).

import { Play } from "@carbon/icons-react";
import { Alert, Badge, Button, Group, Paper, Stack, Tabs, Text } from "@mantine/core";

import { useJournalingRuns, usePeriods, usePostingRuns, useStartRun } from "../../api/queries";
import type { JournalingRun, PostingRun } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, RecordTable, type Crumb } from "../../ui/page";

const CRUMBS: Crumb[] = [{ label: t("nav.module.reporting") }, { label: t("nav.runs") }];

const COLOUR: Record<string, string> = {
  running: "blue",
  posting: "blue",
  reconciled: "teal",
  failed: "red",
  refused: "orange",
};

function RunBadge({ status }: { status: string }) {
  return (
    <Badge color={COLOUR[status] ?? "blue"} variant="light" radius="sm" tt="none">
      {t(`runs.status.${status as "running"}`)}
    </Badge>
  );
}

export function RunsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("runs.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  return (
    <>
      <PageHeader title={t("runs.title")} subtitle={t("runs.intro", { entity })} crumbs={CRUMBS} />
      <Tabs defaultValue="journaling" keepMounted={false}>
        <Tabs.List aria-label={t("runs.title")} mb="md">
          <Tabs.Tab value="journaling">{t("runs.tab.journaling")}</Tabs.Tab>
          <Tabs.Tab value="posting">{t("runs.tab.posting")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="journaling">
          <Journaling entity={entity} />
        </Tabs.Panel>
        <Tabs.Panel value="posting">
          <Posting entity={entity} />
        </Tabs.Panel>
      </Tabs>
    </>
  );
}

function Start({ intro, label, busy, onStart }: { intro: string; label: string; busy: boolean; onStart?: () => void }) {
  return (
    <Paper withBorder radius="md" p="md" shadow="xs">
      <Group justify="space-between" wrap="wrap" gap="md">
        <Text size="sm" c="dimmed" maw={720}>
          {intro}
        </Text>
        {onStart !== undefined && (
          <Button leftSection={<Play size={16} />} loading={busy} onClick={onStart}>
            {label}
          </Button>
        )}
      </Group>
    </Paper>
  );
}

function Journaling({ entity }: { entity: string }) {
  const workspace = useWorkspace();
  const pager = usePager({ entity }); // Stage 12a: newest first, a page at a time
  const runs = useJournalingRuns(entity, pager.cursor);
  const { journaling } = useStartRun(entity);
  const label = t("runs.tab.journaling");
  return (
    <Stack gap="md">
      <Start
        intro={t("runs.journaling.intro")}
        label={t("runs.journaling.start")}
        busy={journaling.isPending}
        {...(workspace.can("journaling.run", entity)
          ? {
              onStart: () => {
                journaling.mutate();
              },
            }
          : {})}
      />
      {journaling.isSuccess && (
        <Alert color="teal" variant="light">
          {t("runs.started")}
        </Alert>
      )}
      {journaling.isError && <ProblemNotice error={journaling.error} />}
      <div aria-busy={runs.isFetching}>
        {runs.isPending ? (
          <Loading />
        ) : runs.isError ? (
          <ProblemNotice error={runs.error} onRetry={() => void runs.refetch()} />
        ) : runs.data.items.length === 0 ? (
          <Paper withBorder radius="md" p="xl">
            <Empty>{t("runs.none")}</Empty>
          </Paper>
        ) : (
          <Paper withBorder radius="md" p="md" shadow="xs">
            <RecordTable
              label={label}
              rows={runs.data.items}
              rowKey={(r: JournalingRun) => r.run_id}
              columns={[
                { key: "requested", header: t("runs.col.requested"), cell: (r) => formatDateTime(r.requested_at) },
                { key: "by", header: t("runs.col.by"), cell: (r) => <PersonName id={r.requested_by} /> },
                { key: "status", header: t("runs.col.status"), cell: (r) => <RunBadge status={r.status} /> },
                { key: "events", header: t("runs.col.events"), numeric: true, cell: (r) => r.events ?? "" },
                { key: "lines", header: t("runs.col.linesWritten"), numeric: true, cell: (r) => r.lines_written ?? "" },
                { key: "suspense", header: t("runs.col.suspense"), numeric: true, cell: (r) => r.suspense_lines ?? "" },
                {
                  key: "reason",
                  header: t("runs.col.reason"),
                  cell: (r) => <span className="prewrap">{r.reason ?? ""}</span>,
                },
              ]}
            />
          </Paper>
        )}
      </div>
      <Pager pager={pager} nextCursor={runs.data?.next_cursor} busy={runs.isPlaceholderData} />
    </Stack>
  );
}

function Posting({ entity }: { entity: string }) {
  const workspace = useWorkspace();
  const pager = usePager({ entity });
  const runs = usePostingRuns(entity, pager.cursor);
  const { posting } = useStartRun(entity);
  const label = t("runs.tab.posting");
  return (
    <Stack gap="md">
      <Start
        intro={t("runs.posting.intro")}
        label={t("runs.posting.start")}
        busy={posting.isPending}
        {...(workspace.can("journal.post", entity)
          ? {
              onStart: () => {
                posting.mutate();
              },
            }
          : {})}
      />
      {posting.isSuccess && (
        <Alert color="teal" variant="light">
          {t("runs.posting.started", { count: posting.data.journal_count, skipped: posting.data.skipped.length })}
        </Alert>
      )}
      {posting.isError && <ProblemNotice error={posting.error} />}
      <div aria-busy={runs.isFetching}>
        {runs.isPending ? (
          <Loading />
        ) : runs.isError ? (
          <ProblemNotice error={runs.error} onRetry={() => void runs.refetch()} />
        ) : runs.data.items.length === 0 ? (
          <Paper withBorder radius="md" p="xl">
            <Empty>{t("runs.none")}</Empty>
          </Paper>
        ) : (
          <Paper withBorder radius="md" p="md" shadow="xs">
            <RecordTable
              label={label}
              rows={runs.data.items}
              rowKey={(r: PostingRun) => r.run_id}
              columns={[
                { key: "requested", header: t("runs.col.requested"), cell: (r) => formatDateTime(r.requested_at) },
                { key: "by", header: t("runs.col.by"), cell: (r) => <PersonName id={r.requested_by} /> },
                { key: "status", header: t("runs.col.status"), cell: (r) => <RunBadge status={r.status} /> },
                { key: "journals", header: t("runs.col.journals"), numeric: true, cell: (r) => r.journal_count },
                { key: "written", header: t("runs.col.written"), numeric: true, cell: (r) => r.written ?? "" },
                { key: "skipped", header: t("runs.col.skipped"), numeric: true, cell: (r) => r.skipped.length },
              ]}
            />
          </Paper>
        )}
      </div>
      <Pager pager={pager} nextCursor={runs.data?.next_cursor} busy={runs.isPlaceholderData} />
    </Stack>
  );
}
