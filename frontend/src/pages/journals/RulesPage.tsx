// Journal rules (Stage 16b-3, ADR-0041): the working entity's active journal rules, each with what it reads, the
// journal it makes, how its journals are dated and posted, and its latest run; a journal preparer there runs one for
// a period. A rule's page lists its runs a page at a time, with what each read, made and skipped, and why. The rules
// themselves are configurations, built on Administration's pages and changed through maker-checker.

import { Alert, Anchor, Badge, Button, Group, Modal, Paper, Select, Stack, Text, Title } from "@mantine/core";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { newId } from "../../api/ids";
import { useJournalRuleRuns, useJournalRuleSummary, usePeriods, useQueueRuleRun } from "../../api/queries";
import type { ActiveJournalRule, JournalRuleRun } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDate, formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { linesWords, sourceWords } from "../../journals/ruleWords";
import { Play } from "../../ui/icons";
import { Empty, Facts, Panel, RecordTable, type Crumb, type TableColumn } from "../../ui/page";
import { useExponents } from "./shared";

const CRUMBS: Crumb[] = [{ label: t("nav.module.journals") }, { label: t("rules.title"), to: "/journal-rules" }];
const COLOUR: Record<JournalRuleRun["status"], string> = {
  queued: "gray",
  running: "blue",
  succeeded: "green",
  failed: "red",
};

export function RunStatus({ status }: { status: JournalRuleRun["status"] }) {
  return (
    <Badge color={COLOUR[status]} variant="light" radius="sm" tt="none">
      {t(`rules.run.${status}`)}
    </Badge>
  );
}

function useEntity(): string | undefined {
  const periods = usePeriods();
  return useWorkingContext(periods.data?.items ?? []).entity;
}

export function RulesPage() {
  const entity = useEntity();
  if (entity === undefined) {
    return <PageHeader title={t("rules.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS.slice(0, 1)} />;
  }
  return <RuleList entity={entity} />;
}

function RuleList({ entity }: { entity: string }) {
  const summary = useJournalRuleSummary(entity);
  const header = <PageHeader title={t("rules.title")} subtitle={t("rules.intro", { entity })} crumbs={CRUMBS.slice(0, 1)} />;
  if (summary.isPending) return <>{header}<Loading /></>;
  if (summary.isError) {
    return (
      <>
        {header}
        <ProblemNotice error={summary.error} onRetry={() => void summary.refetch()} />
      </>
    );
  }
  const items = summary.data.items;
  return (
    <>
      {header}
      {items.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("rules.none", { entity })}</Empty>
        </Paper>
      ) : (
        <ul className="cw-card-list">
          {items.map((item) => (
            <li key={item.rule.rule_id}>
              <RuleCard entity={entity} item={item} />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** What a rule reads and makes, how its journals are dated and posted, and who prepares them. */
function RuleFacts({ item, entity }: { item: ActiveJournalRule; entity: string }) {
  const exponents = useExponents(entity);
  const rule = item.rule;
  return (
    <Facts
      items={[
        { label: t("rules.reads"), value: sourceWords(rule, exponents ?? (() => 2)) },
        { label: t("rules.journal"), value: linesWords(rule) },
        {
          label: t("rules.dated"),
          value: (
            <Stack gap={2}>
              <Text size="sm">{t(`rules.period.${rule.period}`)}</Text>
              <Text size="xs" c="dimmed">
                {t("rules.priorPeriods")}
              </Text>
            </Stack>
          ),
        },
        { label: t("rules.posting"), value: t(`rules.posting.${rule.posting}`) },
        { label: t("rules.owner"), value: <PersonName id={rule.owner} /> },
      ]}
    />
  );
}

function LatestRun({ run, entity }: { run: JournalRuleRun | null; entity: string }) {
  if (run === null) return <Text size="sm">{t("rules.notRun", { entity })}</Text>;
  return (
    <Group gap="sm">
      <RunStatus status={run.status} />
      <Text size="sm">
        {formatPeriod(run.period)} · {formatDateTime(run.requested_at)}
      </Text>
      {run.journals_made !== null && (
        <Text size="sm" c="dimmed">
          {t("rules.latestCounts", { made: run.journals_made, skipped: run.skipped ?? 0 })}
        </Text>
      )}
    </Group>
  );
}

function RuleCard({ entity, item }: { entity: string; item: ActiveJournalRule }) {
  const rule = item.rule;
  return (
    <Paper withBorder radius="md" p="lg" shadow="xs">
      <Stack gap="md">
        <Group justify="space-between" align="flex-start" wrap="nowrap">
          <Stack gap={2}>
            <Title order={2} fz={18} fw={650}>
              <Anchor component={Link} to={`/journal-rules/${encodeURIComponent(rule.rule_id)}`} inherit>
                {rule.name}
              </Anchor>
            </Title>
            <Text size="sm" c="dimmed">
              {t("rules.subtitle", { id: rule.rule_id, version: item.version, from: formatDate(item.effective_from) })}
            </Text>
          </Stack>
          <RunNow entity={entity} item={item} />
        </Group>
        <RuleFacts item={item} entity={entity} />
        <Stack gap={6}>
          <Title order={3} fz={14} fw={650}>
            {t("rules.latest")}
          </Title>
          <LatestRun run={item.latest_run} entity={entity} />
        </Stack>
      </Stack>
    </Paper>
  );
}

/** Run now: a journal preparer in the entity queues a run for one of its open periods. */
function RunNow({ entity, item }: { entity: string; item: ActiveJournalRule }) {
  const workspace = useWorkspace();
  const [open, setOpen] = useState(false);
  if (!workspace.can("journal.prepare", entity)) return null;
  return (
    <>
      <Button
        variant="default"
        leftSection={<Play size={16} />}
        onClick={() => {
          setOpen(true);
        }}
      >
        {t("rules.runNow")}
      </Button>
      {open && (
        <RunDialog
          entity={entity}
          item={item}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </>
  );
}

function RunDialog({ entity, item, onClose }: { entity: string; item: ActiveJournalRule; onClose: () => void }) {
  const periods = usePeriods(entity);
  const queue = useQueueRuleRun(item.rule.rule_id, entity);
  const open = (periods.data?.items ?? []).filter((p) => p.entity_id === entity && p.status === "open");
  const first = [...open].sort((a, b) => a.period.localeCompare(b.period))[0]?.period ?? null;
  const [period, setPeriod] = useState<string | null>(null);
  const [key, setKey] = useState(newId); // one key per choice: asking twice can't queue two
  const chosen = period ?? first;
  return (
    <Modal opened onClose={onClose} title={t("rules.runTitle", { name: item.rule.name })} centered>
      <Stack gap="md">
        {queue.isSuccess ? (
          <Alert color="green" variant="light">
            {t("rules.queued", { period: formatPeriod(queue.data.period) })}
          </Alert>
        ) : periods.isPending ? (
          <Loading />
        ) : open.length === 0 ? (
          <Text size="sm">{t("rules.noOpenPeriod", { entity })}</Text>
        ) : (
          <Select
            id="rule-run-period"
            label={t("rules.runPeriod")}
            description={t("rules.runPeriodHelp")}
            data={open.map((p) => ({ value: p.period, label: formatPeriod(p.period) }))}
            value={chosen}
            allowDeselect={false}
            comboboxProps={{ withinPortal: true }}
            onChange={(value) => {
              setPeriod(value);
              setKey(newId());
            }}
          />
        )}
        {queue.isError && <ProblemNotice error={queue.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="subtle" color="gray" onClick={onClose}>
            {t("rules.cancel")}
          </Button>
          {!queue.isSuccess && (
            <Button
              loading={queue.isPending}
              disabled={chosen === null}
              onClick={() => {
                if (chosen !== null) queue.mutate({ period: chosen, key });
              }}
            >
              {t("rules.queue")}
            </Button>
          )}
        </Group>
      </Stack>
    </Modal>
  );
}

const count = (value: number | null) => (value === null ? "–" : String(value));

const RUN_COLUMNS: TableColumn<JournalRuleRun>[] = [
  { key: "status", header: t("rules.col.status"), cell: (run) => <RunStatus status={run.status} /> },
  { key: "period", header: t("rules.col.period"), cell: (run) => formatPeriod(run.period) },
  { key: "asked", header: t("rules.col.asked"), cell: (run) => formatDateTime(run.requested_at) },
  {
    key: "by",
    header: t("rules.col.by"),
    cell: (run) => (run.trigger === "matching_run" ? t("rules.byMatching") : <PersonName id={run.requested_by} />),
  },
  { key: "read", header: t("rules.col.read"), cell: (run) => count(run.sources_read), numeric: true },
  { key: "made", header: t("rules.col.made"), cell: (run) => count(run.journals_made), numeric: true },
  { key: "skipped", header: t("rules.col.skipped"), cell: (run) => count(run.skipped), numeric: true },
  { key: "notes", header: t("rules.col.notes"), cell: (run) => <RunNotes run={run} /> },
];

/** Why a run failed, that more wait, and what it skipped or left a draft, with why. */
function RunNotes({ run }: { run: JournalRuleRun }) {
  const skips = run.skips;
  return (
    <Stack gap={4}>
      {run.reason !== null && (
        <Text size="sm" className="prewrap">
          {run.reason}
        </Text>
      )}
      {run.more_to_read && <Text size="sm">{t("rules.moreWait")}</Text>}
      {skips.length > 0 && (
        <details>
          <summary>{t("rules.skipsTitle", { count: run.skipped ?? skips.length })}</summary>
          <Stack gap={2} component="ul" style={{ margin: "4px 0 0", paddingLeft: 16 }}>
            {skips.map((skip, i) => (
              <Text key={`${skip.ref ?? ""}-${String(i)}`} component="li" size="sm">
                {t(`rules.skip.${skip.kind === "group" || skip.kind === "item" ? skip.kind : "adjustment"}`, {
                  ref: skip.ref ?? "",
                })}
                : {skip.why}
              </Text>
            ))}
          </Stack>
        </details>
      )}
    </Stack>
  );
}

export function RulePage() {
  const { ruleId = "" } = useParams();
  const entity = useEntity();
  const crumbs = [...CRUMBS, { label: ruleId }];
  if (entity === undefined) {
    return <PageHeader title={ruleId} subtitle={t("context.pickEntity")} crumbs={crumbs} />;
  }
  return <Rule ruleId={ruleId} entity={entity} crumbs={crumbs} />;
}

function Rule({ ruleId, entity, crumbs }: { ruleId: string; entity: string; crumbs: Crumb[] }) {
  const workspace = useWorkspace();
  const summary = useJournalRuleSummary(entity);
  if (summary.isPending) return <Loading />;
  if (summary.isError) return <ProblemNotice error={summary.error} onRetry={() => void summary.refetch()} />;
  const item = summary.data.items.find((i) => i.rule.rule_id === ruleId);
  if (item === undefined) {
    return <PageHeader title={ruleId} subtitle={t("rules.missing", { rule: ruleId, entity })} crumbs={crumbs} />;
  }
  return (
    <>
      <PageHeader
        title={item.rule.name}
        subtitle={t("rules.subtitle", { id: ruleId, version: item.version, from: formatDate(item.effective_from) })}
        crumbs={crumbs}
        actions={
          <>
            <RunNow entity={entity} item={item} />
            <Button variant="default" component={Link} to={`/journals?rule=${encodeURIComponent(ruleId)}`}>
              {t("rules.journals")}
            </Button>
            {workspace.can("config.read") && (
              <Button variant="default" component={Link} to={`/admin/configurations/journal-rules/${encodeURIComponent(ruleId)}`}>
                {t("rules.versions")}
              </Button>
            )}
          </>
        }
      />
      <Stack gap="lg">
        <Panel title={item.rule.description}>
          <RuleFacts item={item} entity={entity} />
        </Panel>
        <Runs ruleId={ruleId} entity={entity} />
      </Stack>
    </>
  );
}

function Runs({ ruleId, entity }: { ruleId: string; entity: string }) {
  const pager = usePager({ ruleId, entity });
  const runs = useJournalRuleRuns(ruleId, entity, pager.cursor);
  const title = t("rules.runs", { entity });
  return (
    <Panel title={title}>
      {runs.isPending ? (
        <Loading />
      ) : runs.isError ? (
        <ProblemNotice error={runs.error} onRetry={() => void runs.refetch()} />
      ) : runs.data.items.length === 0 ? (
        <Empty>{t("rules.runsNone", { entity })}</Empty>
      ) : (
        <>
          <RecordTable label={title} rows={runs.data.items} rowKey={(run) => run.run_id} columns={RUN_COLUMNS} />
          <Pager pager={pager} nextCursor={runs.data.next_cursor} busy={runs.isFetching} label={title} />
        </>
      )}
    </Panel>
  );
}
