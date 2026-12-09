// Home (Stage 9a): what is waiting for the signed-in person, and where each period stands.

import {
  ClickableTile,
  Column,
  Grid,
  StructuredListBody,
  StructuredListCell,
  StructuredListHead,
  StructuredListRow,
  StructuredListWrapper,
  Tile,
} from "@carbon/react";
import { Link, useNavigate } from "react-router";

import { isApiError } from "../api/problem";
import type { CloseTask, WhoAmI } from "../api/types";
import { useChecklist, useJournalCount, useNotifications, usePeriods } from "../api/queries";
import { currentPeriod, useWorkspace } from "../app/workspace";
import { Loading, PageHeader, PeriodTag, ProblemNotice } from "../components/common";
import { formatDate, formatDateTime, formatPeriod } from "../i18n/format";
import { t } from "../i18n/i18n";

export function Home() {
  const workspace = useWorkspace();
  const reads = workspace.can("journal.read");
  return (
    <>
      <PageHeader title={t("home.greeting", { name: workspace.me.display_name })} />
      {reads ? (
        <Grid narrow className="home-grid">
          <Column sm={4} md={4} lg={8}>
            <ApprovalsTile />
          </Column>
          <Column sm={4} md={4} lg={8}>
            <DraftsTile />
          </Column>
          <Column sm={4} md={8} lg={8}>
            <Tasks />
          </Column>
          <Column sm={4} md={8} lg={8}>
            <Periods />
          </Column>
          <Column sm={4} md={8} lg={16}>
            <Reminders />
          </Column>
          <Column sm={4} md={8} lg={16}>
            <YourAccess />
          </Column>
        </Grid>
      ) : (
        <>
          <Reminders />
          <YourAccess />
        </>
      )}
    </>
  );
}

function CountTile({ to, title, count, capped, none, pending, error }: {
  to: string;
  title: string;
  count: number | undefined;
  capped: boolean | undefined;
  none: string;
  pending: boolean;
  error: unknown;
}) {
  const navigate = useNavigate();
  if (error !== null && error !== undefined) return <ProblemNotice error={error} lowContrast />;
  return (
    <ClickableTile
      href={to}
      className="count-tile"
      onClick={(event) => {
        event.preventDefault();
        void navigate(to);
      }}
    >
      <h2 className="section-title">{title}</h2>
      {pending ? (
        <Loading />
      ) : count === 0 ? (
        <p className="muted">{none}</p>
      ) : (
        <p className="count-tile__count">{capped ? t("home.more", { count: count ?? 0 }) : count}</p>
      )}
    </ClickableTile>
  );
}

function ApprovalsTile() {
  const { entity } = useWorkspace();
  const awaiting = useJournalCount({ awaiting: "me", entity_id: entity }); // Stage 12a: counted, not loaded
  return (
    <CountTile
      to="/approvals"
      title={t("home.approvals")}
      count={awaiting.data?.count}
      capped={awaiting.data?.capped}
      none={t("home.approvals.none")}
      pending={awaiting.isPending}
      error={awaiting.error}
    />
  );
}

function DraftsTile() {
  const { entity } = useWorkspace();
  const drafts = useJournalCount({ mine: true, status: "draft", entity_id: entity });
  return (
    <CountTile
      to="/journals?mine=true&status=draft"
      title={t("home.drafts")}
      count={drafts.data?.count}
      capped={drafts.data?.capped}
      none={t("home.drafts.none")}
      pending={drafts.isPending}
      error={drafts.error}
    />
  );
}

function Periods() {
  const { entity } = useWorkspace();
  const periods = usePeriods(entity);
  const rows = (periods.data?.items ?? [])
    .filter((p) => entity === undefined || p.entity_id === entity)
    .filter((p) => p.status !== "locked")
    .slice(0, 8);
  return (
    <Tile className="home-panel">
      <h2 className="section-title">{t("home.periods")}</h2>
      {periods.isPending ? (
        <Loading />
      ) : periods.isError ? (
        <ProblemNotice error={periods.error} lowContrast />
      ) : rows.length === 0 ? (
        <p className="muted">{t("home.periods.none")}</p>
      ) : (
        <StructuredListWrapper isCondensed aria-label={t("home.periods")}>
          <StructuredListHead>
            <StructuredListRow head>
              <StructuredListCell head>{t("context.entity")}</StructuredListCell>
              <StructuredListCell head>{t("context.period")}</StructuredListCell>
              <StructuredListCell head>{t("journals.col.status")}</StructuredListCell>
            </StructuredListRow>
          </StructuredListHead>
          <StructuredListBody>
            {rows.map((p) => (
              <StructuredListRow key={`${p.entity_id}-${p.period}`}>
                <StructuredListCell>{p.entity_id}</StructuredListCell>
                <StructuredListCell>{formatPeriod(p.period)}</StructuredListCell>
                <StructuredListCell>
                  <PeriodTag status={p.status} />
                </StructuredListCell>
              </StructuredListRow>
            ))}
          </StructuredListBody>
        </StructuredListWrapper>
      )}
    </Tile>
  );
}

function waitingOn(task: CloseTask, me: string): boolean {
  return (task.status === "open" && task.preparer === me) || (task.status === "prepared" && task.reviewer === me);
}

function Tasks() {
  const workspace = useWorkspace();
  const periods = usePeriods();
  const entity = workspace.entity ?? (workspace.entities.length === 1 ? workspace.entities[0] : undefined);
  const period = workspace.period ?? currentPeriod(periods.data?.items ?? [], entity);
  const checklist = useChecklist(entity, period);
  const mine = (checklist.data?.tasks ?? []).filter((task) => waitingOn(task, workspace.me.user_id));
  const notGenerated = isApiError(checklist.error) && checklist.error.status === 404;
  return (
    <Tile className="home-panel">
      <h2 className="section-title">{t("home.tasks")}</h2>
      {entity === undefined || period === undefined ? (
        <p className="muted">{t("home.tasks.pickEntity")}</p>
      ) : checklist.isPending ? (
        <Loading />
      ) : notGenerated ? (
        <p className="muted">{t("home.tasks.noChecklist", { entity, period: formatPeriod(period) })}</p>
      ) : checklist.isError ? (
        <ProblemNotice error={checklist.error} lowContrast />
      ) : mine.length === 0 ? (
        <p className="muted">{t("home.tasks.none", { period: formatPeriod(period) })}</p>
      ) : (
        <ul className="plain-list">
          {mine.map((task) => (
            <li key={task.task_id}>
              <span>{task.name}</span>
              <span className="muted"> · {formatDate(task.due_on)}</span>
            </li>
          ))}
        </ul>
      )}
    </Tile>
  );
}

function Reminders() {
  const notifications = useNotifications();
  const unread = (notifications.data?.items ?? []).filter((n) => n.read_at === null).slice(0, 10);
  return (
    <Tile className="home-panel">
      <h2 className="section-title">{t("home.notifications")}</h2>
      {notifications.isPending ? (
        <Loading />
      ) : notifications.isError ? (
        <ProblemNotice error={notifications.error} lowContrast />
      ) : unread.length === 0 ? (
        <p className="muted">{t("home.notifications.none")}</p>
      ) : (
        <ul className="plain-list">
          {unread.map((n) => (
            <li key={n.notification_id}>
              {n.journal_id !== null ? <Link to={`/journals/${n.journal_id}`}>{n.message}</Link> : n.message}
              <span className="muted"> · {formatDateTime(n.created_at)}</span>
            </li>
          ))}
        </ul>
      )}
    </Tile>
  );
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
    <Tile className="home-panel">
      <h2 className="section-title">{t("home.access")}</h2>
      {!me.groups_known && <p className="muted">{t("home.access.groupsUnknown")}</p>}
      {rows.length === 0 ? (
        <p className="muted">{t("home.access.none")}</p>
      ) : (
        <StructuredListWrapper isCondensed aria-label={t("home.access")}>
          <StructuredListHead>
            <StructuredListRow head>
              <StructuredListCell head>{t("access.col.role")}</StructuredListCell>
              <StructuredListCell head>{t("access.col.scope")}</StructuredListCell>
              <StructuredListCell head>{t("home.access.from")}</StructuredListCell>
            </StructuredListRow>
          </StructuredListHead>
          <StructuredListBody>
            {rows.map(({ role, scope, own, groups }) => (
              <StructuredListRow key={`${role} ${scope}`}>
                <StructuredListCell>
                  <code className="column-name">{role}</code>
                </StructuredListCell>
                <StructuredListCell>{scope}</StructuredListCell>
                <StructuredListCell>
                  {[
                    ...(own ? [t("home.access.yours")] : []),
                    ...groups.map((group) => t("home.access.through", { group })),
                  ].join("; ")}
                </StructuredListCell>
              </StructuredListRow>
            ))}
          </StructuredListBody>
        </StructuredListWrapper>
      )}
    </Tile>
  );
}
