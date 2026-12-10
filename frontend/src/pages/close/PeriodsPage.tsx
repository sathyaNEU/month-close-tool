// Periods (Stage 9b; Closewise's design since Stage 14): an entity's accounting periods, and the controller's moves
// between their states.

import { Add, Download } from "@carbon/icons-react";
import { Anchor, Button, Group, Modal, Paper, Stack, Text, Textarea, VisuallyHidden } from "@mantine/core";
import { useState } from "react";

import type { PeriodVerb } from "../../api/endpoints";
import { usePeriodMoves, usePeriods } from "../../api/queries";
import type { Period } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PeriodTag, PersonName, ProblemNotice } from "../../components/common";
import { formatDate, formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, RecordTable, type Crumb, type TableColumn } from "../../ui/page";

const CRUMBS: Crumb[] = [{ label: t("nav.module.tasks") }, { label: t("periods.title") }];

const MOVES: Record<Period["status"], PeriodVerb[]> = {
  open: ["soft-close", "close"],
  soft_closed: ["close", "reopen"],
  closed: ["lock", "reopen"],
  locked: [],
};

function nextPeriod(period: string): string {
  const [y = 2026, m = 1] = period.split("-").map(Number);
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, "0")}`;
}

function lastChange(p: Period): { who: string | null; when: string | null } {
  const changes: [string | null, string | null][] = [
    [p.locked_by, p.locked_at],
    [p.closed_by, p.closed_at],
    [p.reopened_by, p.reopened_at],
    [p.soft_closed_by, p.soft_closed_at],
    [p.opened_by, p.opened_at],
  ];
  const latest = changes.filter(([, when]) => when !== null).sort((a, b) => (b[1] ?? "").localeCompare(a[1] ?? ""))[0];
  return { who: latest?.[0] ?? null, when: latest?.[1] ?? null };
}

export function PeriodsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) {
    return <PageHeader title={t("periods.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  }
  const rows = (periods.data?.items ?? []).filter((p) => p.entity_id === entity);
  const manages = workspace.can("period.manage", entity);
  const exports = workspace.can("evidence.export", entity); // Stage 11a: controllers and auditors
  const columns: TableColumn<Period>[] = [
    { key: "period", header: t("periods.col.period"), cell: (p) => <Text fw={600} size="sm">{formatPeriod(p.period)}</Text> },
    { key: "dates", header: t("periods.col.dates"), cell: (p) => `${formatDate(p.starts_on)} – ${formatDate(p.ends_on)}` },
    { key: "status", header: t("periods.col.status"), cell: (p) => <PeriodTag status={p.status} /> },
    {
      key: "changed",
      header: t("periods.col.changed"),
      cell: (p) => {
        const change = lastChange(p);
        return (
          change.when !== null && (
            <>
              <PersonName id={change.who} />
              <Text span size="sm" c="dimmed">
                {", "}
                {formatDateTime(change.when)}
              </Text>
            </>
          )
        );
      },
    },
  ];
  if (exports) {
    columns.push({
      key: "evidence",
      header: t("periods.col.evidence"),
      cell: (p) => (
        <Anchor
          href={evidenceHref(p)}
          download={`evidence-${p.entity_id}-${p.period}.zip`}
          size="sm"
          style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
        >
          <Download size={14} aria-hidden />
          {t("periods.evidence")}
          <VisuallyHidden> {formatPeriod(p.period)}</VisuallyHidden>
        </Anchor>
      ),
    });
  }
  if (manages) columns.push({ key: "actions", header: t("periods.col.actions"), cell: (p) => <Moves row={p} /> });
  return (
    <>
      <PageHeader
        title={t("periods.title")}
        subtitle={t("periods.intro", { entity })}
        crumbs={CRUMBS}
        actions={manages && rows.length > 0 && <OpenNext entity={entity} latest={rows[0]?.period ?? ""} />}
      />
      {periods.isPending ? (
        <Loading />
      ) : periods.isError ? (
        <ProblemNotice error={periods.error} onRetry={() => void periods.refetch()} />
      ) : rows.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("periods.empty", { entity })}</Empty>
        </Paper>
      ) : (
        <Paper withBorder radius="md" p="md" shadow="xs">
          <RecordTable label={t("periods.title")} rows={rows} columns={columns} rowKey={(p) => p.period} />
        </Paper>
      )}
    </>
  );
}

function OpenNext({ entity, latest }: { entity: string; latest: string }) {
  const next = nextPeriod(latest);
  const { open } = usePeriodMoves(entity, next);
  return (
    <Stack gap={6} align="flex-end">
      <Button
        leftSection={<Add size={16} />}
        loading={open.isPending}
        onClick={() => {
          open.mutate(next);
        }}
      >
        {t("periods.openNext", { period: formatPeriod(next) })}
      </Button>
      {open.error !== null && <ProblemNotice error={open.error} />}
    </Stack>
  );
}

/** The period's evidence pack, a ZIP the browser saves: a plain link, so a large pack streams to disk. */
function evidenceHref(row: Period): string {
  const query = new URLSearchParams({ entity_id: row.entity_id, period: row.period });
  return `/api/v1/evidence-packs?${query.toString()}`;
}

/** The moves a period's status allows, with the reason a reopen needs. */
function Moves({ row }: { row: Period }) {
  const { move } = usePeriodMoves(row.entity_id, row.period);
  const [reopening, setReopening] = useState(false);
  const [reason, setReason] = useState("");
  const name = formatPeriod(row.period);
  return (
    <Stack gap={6}>
      <Group gap={6} wrap="nowrap">
        {MOVES[row.status].map((verb) => (
          <Button
            key={verb}
            variant={verb === "reopen" ? "subtle" : "light"}
            color={verb === "reopen" ? "gray" : undefined}
            size="xs"
            disabled={move.isPending}
            onClick={() => {
              if (verb === "reopen") setReopening(true);
              else move.mutate({ verb, etag: row.etag });
            }}
          >
            {t(`periods.move.${verb}`)}
            <VisuallyHidden> {name}</VisuallyHidden>
          </Button>
        ))}
      </Group>
      {move.error !== null && <ProblemNotice error={move.error} />}
      {move.isSuccess && (
        <Text size="xs" c="teal" role="status">
          {t("periods.done", { period: name, status: t(`period.${move.data.status}`) })}
        </Text>
      )}
      <Modal
        opened={reopening}
        onClose={() => {
          setReopening(false);
        }}
        title={t("periods.reopen.title", { period: name })}
        closeButtonProps={{ "aria-label": t("app.close") }}
        size="lg"
      >
        <Stack gap="md">
          <Textarea
            id={`reopen-${row.period}`}
            label={t("periods.reopen.reason")}
            description={t("periods.reopen.help")}
            value={reason}
            maxLength={2000}
            autosize
            minRows={3}
            data-autofocus
            onChange={(event) => {
              setReason(event.currentTarget.value);
            }}
          />
          <Group justify="flex-end" gap="sm">
            <Button
              variant="default"
              onClick={() => {
                setReopening(false);
              }}
            >
              {t("journal.confirm.back")}
            </Button>
            <Button
              color="red"
              disabled={reason.trim() === ""}
              onClick={() => {
                setReopening(false);
                move.mutate({ verb: "reopen", etag: row.etag, reason: reason.trim() });
                setReason("");
              }}
            >
              {t("periods.move.reopen")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
