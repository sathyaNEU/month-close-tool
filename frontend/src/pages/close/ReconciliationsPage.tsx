// Account reconciliations (Stage 8c; Closewise's design since Stage 14): a period's reconciliations by account,
// counted by status and risk, and the ones waiting on the signed-in person. The controller generates them from the
// active profiles and reads every GL balance again at once, which certifies the ones whose profile's rule holds.

import { Renew } from "../../ui/icons";
import { Alert, Anchor, Badge, Button, Group, Paper, Select, SimpleGrid, Stack, Switch, Text, Title } from "@mantine/core";
import { useState } from "react";
import { Link } from "react-router";

import {
  usePeriods,
  useReconciliationChanges,
  useReconciliations,
  useReconciliationSummary,
  useSetup,
  useStartSupportingRun,
  useSupportingRuns,
} from "../../api/queries";
import type { ReconciliationRow, ReconciliationSummary, SupportingRun } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { DataGrid, type GridColumn } from "../../ui/DataGrid";
import { Empty, Notice, type Crumb } from "../../ui/page";
import { RISKS, RISK_COLOR, STATUSES, STATUS_COLOR, accountsOf, differenceState, waitingOn } from "./recs";

const PAGE = 50;
const CRUMBS: Crumb[] = [{ label: t("nav.module.reconciliations") }];

export function ReconciliationsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  const [status, setStatus] = useState("");
  const [risk, setRisk] = useState("");
  const [mine, setMine] = useState(false);
  const [cursors, setCursors] = useState<string[]>([]); // the cursors of the pages shown so far; the last is this one
  const summary = useReconciliationSummary(entity, period);
  const cursor = cursors.at(-1);
  const page = useReconciliations(
    entity !== undefined && period !== undefined
      ? {
          entity_id: entity,
          period,
          limit: PAGE,
          ...(status === "" ? {} : { status }),
          ...(risk === "" ? {} : { risk }),
          ...(mine ? { waiting: "me" as const } : {}),
          ...(cursor === undefined ? {} : { cursor }),
        }
      : undefined,
  );
  const setup = useSetup(entity);
  if (entity === undefined) return <PageHeader title={t("recs.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  if (period === undefined) return <PageHeader title={t("recs.title")} subtitle={t("context.pickPeriod")} crumbs={CRUMBS} />;
  if (summary.isPending) return <Loading />;
  if (summary.isError) return <ProblemNotice error={summary.error} onRetry={() => void summary.refetch()} />;
  const s = summary.data;
  const manages = workspace.can("period.manage", entity);
  const filter = (apply: () => void) => {
    apply();
    setCursors([]);
  };
  const next = page.data?.next_cursor;
  return (
    <>
      <PageHeader
        title={t("recs.title")}
        subtitle={t("recs.intro", {
          entity,
          period: formatPeriod(period),
          certified: s.by_status.certified ?? 0,
          total: s.total,
        })}
        crumbs={CRUMBS}
        actions={manages && <Controls entity={entity} period={period} summary={s} />}
      />
      <Stack gap="lg">
        <Counts summary={s} />
        <SupportingPanel entity={entity} manages={manages} />
        {s.total === 0 ? (
          <Paper withBorder radius="md" p="xl">
            <Empty>{s.profiles === null ? t("recs.noProfiles") : t("recs.none")}</Empty>
          </Paper>
        ) : (
          <>
            <Paper withBorder radius="md" p="md" aria-label={t("journals.filters")} component="section">
              <Group gap="lg" align="flex-end">
                <Select
                  id="recs-status"
                  label={t("recs.filter.status")}
                  w={200}
                  allowDeselect={false}
                  data={[
                    { value: "", label: t("recs.filter.any") },
                    ...STATUSES.map((st) => ({ value: st, label: t(`recs.status.${st}`) })),
                  ]}
                  value={status}
                  onChange={(value) => {
                    filter(() => {
                      setStatus(value ?? "");
                    });
                  }}
                />
                <Select
                  id="recs-risk"
                  label={t("recs.filter.risk")}
                  w={200}
                  allowDeselect={false}
                  data={[
                    { value: "", label: t("recs.filter.any") },
                    ...RISKS.map((r) => ({ value: r, label: t(`recs.risk.${r}`) })),
                  ]}
                  value={risk}
                  onChange={(value) => {
                    filter(() => {
                      setRisk(value ?? "");
                    });
                  }}
                />
                <Switch
                  id="recs-mine"
                  label={t("recs.filter.mine")}
                  checked={mine}
                  mb={8}
                  onChange={(event) => {
                    const on = event.currentTarget.checked;
                    filter(() => {
                      setMine(on);
                    });
                  }}
                />
              </Group>
            </Paper>
            {page.isPending ? (
              <Loading />
            ) : page.isError ? (
              <ProblemNotice error={page.error} onRetry={() => void page.refetch()} />
            ) : page.data.items.length === 0 ? (
              <Paper withBorder radius="md" p="xl">
                <Empty>{t("recs.noneMatch")}</Empty>
              </Paper>
            ) : (
              <Rows
                entity={entity}
                period={period}
                rows={page.data.items}
                exponent={(currency) => setup.data?.currency_exponents[currency] ?? 2}
              />
            )}
            {(cursors.length > 0 || typeof next === "string") && (
              <Group justify="flex-end" gap="xs">
                {cursors.length > 0 && (
                  <Button
                    variant="subtle"
                    size="xs"
                    onClick={() => {
                      setCursors(cursors.slice(0, -1));
                    }}
                  >
                    {t("recs.page.previous")}
                  </Button>
                )}
                {typeof next === "string" && (
                  <Button
                    variant="subtle"
                    size="xs"
                    onClick={() => {
                      setCursors([...cursors, next]);
                    }}
                  >
                    {t("recs.page.next")}
                  </Button>
                )}
              </Group>
            )}
          </>
        )}
      </Stack>
    </>
  );
}

function Counts({ summary }: { summary: ReconciliationSummary }) {
  return (
    <Stack gap="sm">
      <SimpleGrid cols={{ base: 2, sm: 4, lg: 7 }} spacing="sm" role="group" aria-label={t("recs.byStatus")}>
        {STATUSES.map((st) => (
          <Paper key={st} withBorder radius="md" p="sm" shadow="xs">
            <Badge color={STATUS_COLOR[st]} variant="light" radius="sm" tt="none" size="sm">
              {t(`recs.status.${st}`)}
            </Badge>
            <Text fz={24} fw={700} mt={4} style={{ fontVariantNumeric: "tabular-nums" }}>
              {summary.by_status[st] ?? 0}
            </Text>
          </Paper>
        ))}
        {RISKS.map((r) => (
          <Paper key={r} withBorder radius="md" p="sm" shadow="xs">
            <Badge color={RISK_COLOR[r]} variant="light" radius="sm" tt="none" size="sm">
              {t(`recs.risk.${r}`)}
            </Badge>
            <Text fz={24} fw={700} mt={4} style={{ fontVariantNumeric: "tabular-nums" }}>
              {summary.by_risk[r] ?? 0}
            </Text>
          </Paper>
        ))}
      </SimpleGrid>
      {summary.total > 0 && summary.not_current > 0 && (
        <Alert color="yellow" variant="light">
          {t("recs.notCurrent", { count: summary.not_current })}
        </Alert>
      )}
    </Stack>
  );
}

const RUN_COLOR: Record<SupportingRun["status"], string> = {
  running: "blue",
  succeeded: "teal",
  refused: "orange",
  failed: "red",
};

/** Stage 8c-2: the latest supporting-balances run for the entity, and starting one (the controller). Reconciliations
 * whose supporting balance is computed read the latest succeeded run's when they are refreshed. */
function SupportingPanel({ entity, manages }: { entity: string; manages: boolean }) {
  const runs = useSupportingRuns(entity);
  const start = useStartSupportingRun(entity);
  const last = runs.data?.items[0];
  return (
    <Paper withBorder radius="md" p="md" shadow="xs" component="section" aria-label={t("recs.supportingRuns")}>
      <Group justify="space-between" wrap="wrap" gap="md">
        <Stack gap={4}>
          <Title order={2} fz={15} fw={650}>
            {t("recs.supportingRuns")}
          </Title>
          <div aria-live="polite">
            {last === undefined ? (
              <Text size="sm" c="dimmed">
                {t("recs.noRuns")}
              </Text>
            ) : (
              <Group gap="xs">
                <Badge color={RUN_COLOR[last.status]} variant="light" radius="sm" tt="none">
                  {t(`recs.run.${last.status}`)}
                </Badge>
                <Text size="sm" c="dimmed">
                  {t("recs.runThrough", {
                    period: formatPeriod(last.through),
                    at: formatDateTime(last.settled_at ?? last.requested_at),
                  })}
                  {last.reason !== null && ` · ${last.reason}`}
                </Text>
              </Group>
            )}
          </div>
        </Stack>
        {manages && (
          <Button
            variant="light"
            leftSection={<Renew size={16} />}
            disabled={last?.status === "running"}
            loading={start.isPending}
            onClick={() => {
              start.mutate();
            }}
          >
            {t("recs.runSupporting")}
          </Button>
        )}
      </Group>
      {start.error !== null && <ProblemNotice error={start.error} />}
    </Paper>
  );
}

/** The controller's buttons: generate what is due and not generated yet, and read every GL balance again. */
function Controls({ entity, period, summary }: { entity: string; period: string; summary: ReconciliationSummary }) {
  const changes = useReconciliationChanges(entity, period);
  const [said, setSaid] = useState<string | null>(null);
  const due = summary.profiles !== null && (summary.total === 0 || summary.not_generated > 0);
  return (
    <Stack gap={6} align="flex-end">
      <Group gap="sm">
        {summary.total > 0 && (
          <Button
            variant="default"
            loading={changes.refreshAll.isPending}
            onClick={() => {
              setSaid(null);
              changes.refreshAll.mutate(undefined, {
                onSuccess: (done) => {
                  setSaid(
                    t("recs.refreshed", {
                      count: done.refreshed,
                      certified: done.outcomes.auto_certified ?? 0,
                      reset: done.outcomes.reset ?? 0,
                    }),
                  );
                },
              });
            }}
          >
            {t("recs.refreshAll")}
          </Button>
        )}
        {due && (
          <Button
            loading={changes.generate.isPending}
            onClick={() => {
              setSaid(null);
              changes.generate.mutate(undefined, {
                onSuccess: (made) => {
                  setSaid(t("recs.generated", { count: made.generated.length, carried: made.carried_items }));
                },
              });
            }}
          >
            {t("recs.generate")}
          </Button>
        )}
      </Group>
      {said !== null && (
        <Notice
          onClose={() => {
            setSaid(null);
          }}
        >
          {said}
        </Notice>
      )}
      {changes.generate.error !== null && <ProblemNotice error={changes.generate.error} />}
      {changes.refreshAll.error !== null && <ProblemNotice error={changes.refreshAll.error} />}
    </Stack>
  );
}

function Rows({ entity, period, rows, exponent }: {
  entity: string;
  period: string;
  rows: ReconciliationRow[];
  exponent: (currency: string) => number;
}) {
  const money = (minor: bigint | null, currency: string) =>
    minor === null ? null : <Money minor={minor} currency={currency} exponent={exponent(currency)} />;
  const columns: GridColumn<ReconciliationRow>[] = [
    {
      colId: "account",
      headerName: t("recs.col.account"),
      field: "account",
      width: 110,
      pinned: "left",
      cellRenderer: ({ data }: { data?: ReconciliationRow }) =>
        data && (
          <Text span ff="monospace" fw={600} size="sm" title={accountsOf(data).join(", ")}>
            {data.account}
            {data.group_accounts.length > 0 && ` +${String(data.group_accounts.length)}`}
          </Text>
        ),
    },
    {
      colId: "reconciliation",
      headerName: t("recs.col.reconciliation"),
      field: "name",
      flex: 2,
      minWidth: 280,
      cellRenderer: ({ data }: { data?: ReconciliationRow }) =>
        data && (
          <Group gap={6} wrap="nowrap">
            <Anchor component={Link} to={`/reconciliations/${entity}/${period}/${data.profile_id}`} fw={600} size="sm">
              {data.name}
            </Anchor>
            {data.current === false && (
              <Badge size="xs" color="yellow" variant="light" radius="sm" tt="none">
                {t("recs.stale")}
              </Badge>
            )}
            {data.days_total > 0 && ( // Stage 17d-3: a daily reconciliation's days done
              <Badge size="xs" color={data.days_open === 0 ? "teal" : "gray"} variant="light" radius="sm" tt="none">
                {t("recs.daysDone", { done: data.days_total - data.days_open, total: data.days_total })}
              </Badge>
            )}
          </Group>
        ),
    },
    {
      colId: "risk",
      headerName: t("recs.col.risk"),
      field: "risk",
      width: 125,
      cellRenderer: ({ data }: { data?: ReconciliationRow }) =>
        data && (
          <Badge color={RISK_COLOR[data.risk]} variant="light" radius="sm" tt="none">
            {t(`recs.risk.${data.risk}`)}
          </Badge>
        ),
    },
    {
      colId: "status",
      headerName: t("recs.col.status"),
      field: "status",
      width: 125,
      cellRenderer: ({ data }: { data?: ReconciliationRow }) =>
        data && (
          <Badge color={STATUS_COLOR[data.status]} variant="light" radius="sm" tt="none">
            {t(`recs.status.${data.status}`)}
          </Badge>
        ),
    },
    {
      colId: "gl",
      headerName: t("recs.col.gl"),
      type: "rightAligned",
      width: 170,
      sortable: false,
      cellRenderer: ({ data }: { data?: ReconciliationRow }) =>
        data &&
        (data.gl_minor === null ? (
          <Text span size="sm" c="dimmed">
            {t("recs.notRead")}
          </Text>
        ) : (
          money(data.gl_minor, data.currency)
        )),
    },
    {
      colId: "unexplained",
      headerName: t("recs.col.unexplained"),
      type: "rightAligned",
      width: 170,
      sortable: false,
      cellRenderer: ({ data }: { data?: ReconciliationRow }) =>
        data &&
        (data.unexplained_minor === null ? (
          "—"
        ) : (
          <Text span size="sm" c={differenceState(data) === "outside" ? "red" : undefined} fw={600}>
            {money(data.unexplained_minor, data.currency)}
          </Text>
        )),
    },
    {
      colId: "waitingOn",
      headerName: t("recs.col.waitingOn"),
      width: 170,
      sortable: false,
      cellRenderer: ({ data }: { data?: ReconciliationRow }) => {
        const who = data === undefined ? null : waitingOn(data);
        return who === null ? null : <PersonName id={who} />;
      },
    },
    { colId: "oldest", headerName: t("recs.col.oldest"), field: "oldest_item_days", type: "rightAligned", width: 130 },
  ];
  return <DataGrid rows={rows} columns={columns} label={t("recs.title")} rowId={(r) => r.profile_id} />;
}
