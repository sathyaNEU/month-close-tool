// Home (Stage 14, Closewise): the person's day at a glance. What waits for them, how far the close has come, where each
// period stands, and their reminders and access.

import { Anchor, Grid, Group, Progress, SimpleGrid, Stack, Table, Text } from "@mantine/core";
import { Link } from "react-router";

import { isApiError } from "../api/problem";
import type { CloseTask, Notification, WhoAmI } from "../api/types";
import { useChecklist, useJournalCount, useNotifications, usePeriods } from "../api/queries";
import { currentPeriod, useWorkspace } from "../app/workspace";
import { Loading, ProblemNotice } from "../components/common";
import { formatDate, formatDateTime, formatPeriod } from "../i18n/format";
import { t } from "../i18n/i18n";
import { Empty, PageHeader, Panel, StatCard, StatusBadge } from "../ui/page";

export function Home() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity);
  const reads = workspace.can("journal.read");
  const period = workspace.period ?? currentPeriod(periods.data?.items ?? [], workspace.entity);
  const subtitle = t("home.subtitle", {
    period: period === undefined ? t("context.allPeriods") : formatPeriod(period),
    entity: workspace.entity ?? t("context.allEntities"),
  });
  return (
    <>
      <PageHeader title={t("home.greeting", { name: workspace.me.display_name })} subtitle={subtitle} />
      {reads ? (
        <Stack gap="lg">
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="lg">
            <ApprovalsCard />
            <DraftsCard />
            <CloseProgressCard />
            <OpenPeriodsCard />
          </SimpleGrid>
          <Grid gap="lg">
            <Grid.Col span={{ base: 12, lg: 7 }}>
              <Stack gap="lg">
                <Tasks />
                <Periods />
              </Stack>
            </Grid.Col>
            <Grid.Col span={{ base: 12, lg: 5 }}>
              <Stack gap="lg">
                <Reminders />
                <YourAccess />
              </Stack>
            </Grid.Col>
          </Grid>
        </Stack>
      ) : (
        <Stack gap="lg">
          <Reminders />
          <YourAccess />
        </Stack>
      )}
    </>
  );
}

function counted(data: { count: number; capped?: boolean } | undefined): string {
  if (data === undefined) return "…";
  return data.capped === true ? t("home.more", { count: data.count }) : String(data.count);
}

function ApprovalsCard() {
  const { entity } = useWorkspace();
  const awaiting = useJournalCount({ awaiting: "me", entity_id: entity }); // Stage 12a: counted, not loaded
  if (awaiting.isError) return <ProblemNotice error={awaiting.error} lowContrast />;
  const none = awaiting.data?.count === 0;
  return (
    <StatCard
      label={t("home.approvals")}
      value={counted(awaiting.data)}
      hint={none ? t("home.approvals.none") : t("home.approvals.hint")}
      to="/approvals"
      tone={none ? "default" : "attention"}
    />
  );
}

function DraftsCard() {
  const { entity } = useWorkspace();
  const drafts = useJournalCount({ mine: true, status: "draft", entity_id: entity });
  if (drafts.isError) return <ProblemNotice error={drafts.error} lowContrast />;
  return (
    <StatCard
      label={t("home.drafts")}
      value={counted(drafts.data)}
      hint={drafts.data?.count === 0 ? t("home.drafts.none") : t("home.drafts.hint")}
      to="/journals?mine=true&status=draft"
    />
  );
}

function useHomeChecklist() {
  const workspace = useWorkspace();
  const periods = usePeriods();
  const entity = workspace.entity ?? (workspace.entities.length === 1 ? workspace.entities[0] : undefined);
  const period = workspace.period ?? currentPeriod(periods.data?.items ?? [], entity);
  return { entity, period, checklist: useChecklist(entity, period) };
}

function CloseProgressCard() {
  const { entity, period, checklist } = useHomeChecklist();
  const tasks = checklist.data?.tasks ?? [];
  const done = tasks.filter((task) => task.status === "done").length;
  const share = tasks.length === 0 ? 0 : Math.round((done / tasks.length) * 100);
  const known = entity !== undefined && period !== undefined && checklist.data !== undefined;
  return (
    <StatCard
      label={t("home.closeProgress")}
      value={known ? `${share}%` : "–"}
      hint={
        known ? (
          <Stack gap={6}>
            <Progress value={share} size="sm" radius="xl" aria-label={t("home.closeProgress")} />
            <Text size="xs" c="dimmed">
              {t("home.closeProgress.hint", { done, total: tasks.length, entity, period: formatPeriod(period) })}
            </Text>
          </Stack>
        ) : (
          t("home.tasks.pickEntity")
        )
      }
      to="/close"
    />
  );
}

function OpenPeriodsCard() {
  const { entity } = useWorkspace();
  const periods = usePeriods(entity);
  const open = (periods.data?.items ?? []).filter(
    (p) => (entity === undefined || p.entity_id === entity) && (p.status === "open" || p.status === "soft_closed"),
  );
  return (
    <StatCard
      label={t("home.openPeriods")}
      value={periods.data === undefined ? "…" : String(open.length)}
      hint={t("home.openPeriods.hint")}
      to="/periods"
    />
  );
}

function Periods() {
  const { entity } = useWorkspace();
  const periods = usePeriods(entity);
  const rows = (periods.data?.items ?? [])
    .filter((p) => entity === undefined || p.entity_id === entity)
    .filter((p) => p.status !== "locked")
    .sort((a, b) => b.period.localeCompare(a.period) || a.entity_id.localeCompare(b.entity_id))
    .slice(0, 8);
  return (
    <Panel
      title={t("home.periods")}
      action={
        <Anchor component={Link} to="/periods" size="sm">
          {t("home.viewAll")}
        </Anchor>
      }
    >
      {periods.isPending ? (
        <Loading />
      ) : periods.isError ? (
        <ProblemNotice error={periods.error} lowContrast />
      ) : rows.length === 0 ? (
        <Empty>{t("home.periods.none")}</Empty>
      ) : (
        <Table verticalSpacing={8} highlightOnHover aria-label={t("home.periods")}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t("context.entity")}</Table.Th>
              <Table.Th>{t("context.period")}</Table.Th>
              <Table.Th>{t("journals.col.status")}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((p) => (
              <Table.Tr key={`${p.entity_id}-${p.period}`}>
                <Table.Td fw={600}>{p.entity_id}</Table.Td>
                <Table.Td>{formatPeriod(p.period)}</Table.Td>
                <Table.Td>
                  <StatusBadge status={p.status} label={t(`period.${p.status}`)} />
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Panel>
  );
}

function waitingOn(task: CloseTask, me: string): boolean {
  return (task.status === "open" && task.preparer === me) || (task.status === "prepared" && task.reviewer === me);
}

const TASK_STATUS: Record<CloseTask["status"], string> = { open: "open", prepared: "in_review", done: "completed" };

function Tasks() {
  const workspace = useWorkspace();
  const { entity, period, checklist } = useHomeChecklist();
  const mine = (checklist.data?.tasks ?? []).filter((task) => waitingOn(task, workspace.me.user_id));
  const notGenerated = isApiError(checklist.error) && checklist.error.status === 404;
  return (
    <Panel
      title={t("home.tasks")}
      action={
        <Anchor component={Link} to="/close" size="sm">
          {t("home.viewAll")}
        </Anchor>
      }
    >
      {entity === undefined || period === undefined ? (
        <Empty>{t("home.tasks.pickEntity")}</Empty>
      ) : checklist.isPending ? (
        <Loading />
      ) : notGenerated ? (
        <Empty>{t("home.tasks.noChecklist", { entity, period: formatPeriod(period) })}</Empty>
      ) : checklist.isError ? (
        <ProblemNotice error={checklist.error} lowContrast />
      ) : mine.length === 0 ? (
        <Empty>{t("home.tasks.none", { period: formatPeriod(period) })}</Empty>
      ) : (
        <Stack gap={0}>
          {mine.map((task) => (
            <Group key={task.task_id} justify="space-between" py={10} className="cw-row" wrap="nowrap">
              <Stack gap={2} style={{ minWidth: 0 }}>
                <Text fw={600} size="sm" truncate>
                  {task.name}
                </Text>
                <Text size="xs" c="dimmed">
                  {t("home.tasks.due", { date: formatDate(task.due_on) })}
                </Text>
              </Stack>
              <StatusBadge status={TASK_STATUS[task.status]} label={t(`checklist.column.${task.status}`)} />
            </Group>
          ))}
        </Stack>
      )}
    </Panel>
  );
}

function Reminders() {
  const notifications = useNotifications();
  const unread = (notifications.data?.items ?? []).filter((n) => n.read_at === null).slice(0, 10);
  return (
    <Panel title={t("home.notifications")}>
      {notifications.isPending ? (
        <Loading />
      ) : notifications.isError ? (
        <ProblemNotice error={notifications.error} lowContrast />
      ) : unread.length === 0 ? (
        <Empty>{t("home.notifications.none")}</Empty>
      ) : (
        <Stack gap={0}>
          {unread.map((n) => (
            <Stack key={n.notification_id} gap={2} py={10} className="cw-row">
              <Text size="sm">
                {noticeLink(n) === null ? (
                  n.message
                ) : (
                  <Anchor component={Link} to={noticeLink(n) ?? ""} size="sm">
                    {n.message}
                  </Anchor>
                )}
              </Text>
              <Text size="xs" c="dimmed">
                {formatDateTime(n.created_at)}
              </Text>
            </Stack>
          ))}
        </Stack>
      )}
    </Panel>
  );
}

/** Where a notification leads: its journal or batch, or (Stage 17c-1) the reconciliation an action plan is on. */
export function noticeLink(n: Pick<Notification, "kind" | "journal_id" | "batch_id" | "task_ref">): string | null {
  if (n.journal_id !== null) return `/journals/${n.journal_id}`;
  if (n.batch_id !== null) return `/batches/${n.batch_id}`;
  if (n.kind === "action_plan" && n.task_ref !== null) return `/reconciliations/${n.task_ref}`;
  return null;
}

/** Stage 13a: where each of a person's roles comes from: granted to them, through groups they are in, or both. */
export function accessSources(
  me: Pick<WhoAmI, "roles" | "own_roles" | "via_groups">,
): { role: string; scope: string; own: boolean; groups: string[] }[] {
  const own = new Set(me.own_roles.map(([role, scope]) => `${role} ${scope}`));
  const through = new Map<string, string[]>();
  for (const [role, scope, group] of me.via_groups) {
    const key = `${role} ${scope}`;
    through.set(key, [...(through.get(key) ?? []), group]);
  }
  return me.roles.map(([role, scope]) => {
    const key = `${role} ${scope}`;
    return { role, scope, own: own.has(key), groups: [...(through.get(key) ?? [])].sort() };
  });
}

/** Stage 13a: the person's roles, and where each comes from. */
function YourAccess() {
  const { me } = useWorkspace();
  const rows = accessSources(me);
  return (
    <Panel title={t("home.access")}>
      {!me.groups_known && <Empty>{t("home.access.groupsUnknown")}</Empty>}
      {rows.length === 0 ? (
        <Empty>{t("home.access.none")}</Empty>
      ) : (
        <Table verticalSpacing={8} aria-label={t("home.access")}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t("access.col.role")}</Table.Th>
              <Table.Th>{t("access.col.scope")}</Table.Th>
              <Table.Th>{t("home.access.from")}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map(({ role, scope, own, groups }) => (
              <Table.Tr key={`${role} ${scope}`}>
                <Table.Td>
                  <Text size="sm" ff="monospace">
                    {role}
                  </Text>
                </Table.Td>
                <Table.Td>{scope}</Table.Td>
                <Table.Td>
                  <Text size="sm" c="dimmed">
                    {[
                      ...(own ? [t("home.access.yours")] : []),
                      ...groups.map((group) => t("home.access.through", { group })),
                    ].join("; ")}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </Panel>
  );
}
