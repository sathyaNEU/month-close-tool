// The flux review (Stage 9b; Closewise's design since Stage 14): each account this period against the last, the
// changes that need explaining, the explanations (bound to the server's amounts, so a later change needs a new one),
// and the reviewer's sign-off.

import { Badge, Button, Group, Modal, Paper, Stack, Text, Textarea, VisuallyHidden } from "@mantine/core";
import { useState } from "react";

import { useFlux, useFluxChanges, usePeriods, useSetup } from "../../api/queries";
import type { FluxLine } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, RecordTable, type Crumb, type TableColumn } from "../../ui/page";

const CRUMBS: Crumb[] = [{ label: t("nav.module.variance") }, { label: t("flux.title") }];

export function FluxPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  const flux = useFlux(entity, period);
  const setup = useSetup(entity);
  const [explaining, setExplaining] = useState<FluxLine | null>(null);
  if (entity === undefined) return <PageHeader title={t("flux.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  if (period === undefined) return <PageHeader title={t("flux.title")} subtitle={t("context.pickPeriod")} crumbs={CRUMBS} />;
  if (flux.isPending) return <Loading />;
  if (flux.isError) return <ProblemNotice error={flux.error} onRetry={() => void flux.refetch()} />;
  const f = flux.data;
  const exponent = setup.data?.currency_exponents[f.currency] ?? 2;
  const names = new Map((setup.data?.chart.accounts ?? []).map((a) => [a.code, a.name]));
  const canExplain = workspace.can("close.prepare", entity);
  const money = (minor: bigint) => <Money minor={minor} currency={f.currency} exponent={exponent} bare />;
  const columns: TableColumn<FluxLine>[] = [
    {
      key: "account",
      header: t("flux.col.account"),
      cell: (line) => (
        <>
          <Text span size="sm" ff="monospace" fw={600}>
            {line.account}
          </Text>{" "}
          {names.get(line.account) ?? ""}
        </>
      ),
    },
    { key: "measure", header: t("flux.col.measure"), cell: (line) => t(`flux.measure.${line.measure}`) },
    { key: "current", header: t("flux.col.current"), numeric: true, cell: (line) => money(line.current_minor) },
    { key: "comparison", header: t("flux.col.comparison"), numeric: true, cell: (line) => money(line.comparison_minor) },
    { key: "change", header: t("flux.col.change"), numeric: true, cell: (line) => money(line.change_minor) },
    {
      key: "percent",
      header: t("flux.col.percent"),
      numeric: true,
      cell: (line) => (line.percent === null ? "" : `${line.percent}%`),
    },
    {
      key: "explanation",
      header: t("flux.col.explanation"),
      width: 360,
      cell: (line) => (
        <Explanation
          line={line}
          canExplain={canExplain}
          onExplain={() => {
            setExplaining(line);
          }}
        />
      ),
    },
  ];
  return (
    <>
      <PageHeader
        title={t("flux.title")}
        subtitle={t("flux.intro", {
          entity,
          period: formatPeriod(f.period),
          comparison: formatPeriod(f.comparison_period),
          currency: f.currency,
        })}
        crumbs={CRUMBS}
        actions={<Review entity={entity} period={period} flux={f} canReview={workspace.can("close.review", entity)} />}
      />
      <Stack gap="lg">
        <Paper withBorder radius="md" p="md" shadow="xs">
          <Group justify="space-between" wrap="wrap">
            <Text size="sm" fw={600} aria-live="polite">
              {t("flux.progress", { explained: f.explained, needing: f.needing_explanation })}
            </Text>
            {f.unexplained.length > 0 && (
              <Badge color="orange" variant="light" radius="sm" tt="none">
                {t("flux.needs")}: {f.unexplained.length}
              </Badge>
            )}
          </Group>
        </Paper>
        {f.lines.length === 0 ? (
          <Paper withBorder radius="md" p="xl">
            <Empty>{t("flux.none")}</Empty>
          </Paper>
        ) : (
          <Paper withBorder radius="md" p="md" shadow="xs">
            <RecordTable label={t("flux.title")} rows={f.lines} columns={columns} rowKey={(line) => line.account} />
          </Paper>
        )}
      </Stack>
      {explaining !== null && (
        <Explain
          entity={entity}
          period={period}
          line={explaining}
          onClose={() => {
            setExplaining(null);
          }}
        />
      )}
    </>
  );
}

function Explanation({ line, canExplain, onExplain }: { line: FluxLine; canExplain: boolean; onExplain: () => void }) {
  const x = line.explanation;
  return (
    <Stack gap={4} align="flex-start">
      {x !== null && (
        <>
          <Text size="sm">{x.explanation}</Text>
          <Text size="xs" c="dimmed">
            <PersonName id={x.explained_by} />, {formatDateTime(x.explained_at)}
          </Text>
          {!x.current && (
            <Badge size="sm" color="red" variant="light" radius="sm" tt="none">
              {t("flux.stale")}
            </Badge>
          )}
        </>
      )}
      {line.needs_explanation && !x?.current && (
        <Badge size="sm" color="orange" variant="light" radius="sm" tt="none">
          {t("flux.needs")}
        </Badge>
      )}
      {canExplain && line.needs_explanation && (
        <Button variant="light" size="compact-xs" onClick={onExplain}>
          {t("flux.explain")}
          <VisuallyHidden> {line.account}</VisuallyHidden>
        </Button>
      )}
    </Stack>
  );
}

function Explain({ entity, period, line, onClose }: { entity: string; period: string; line: FluxLine; onClose: () => void }) {
  const { explain } = useFluxChanges(entity, period);
  const [text, setText] = useState(line.explanation?.explanation ?? "");
  return (
    <Modal
      opened
      onClose={onClose}
      title={t("flux.explain.title", { account: line.account })}
      closeButtonProps={{ "aria-label": t("app.close") }}
      size="lg"
    >
      <Stack gap="md">
        <Textarea
          id="flux-explanation"
          label={t("flux.explain.label")}
          description={t("flux.explain.help")}
          value={text}
          maxLength={4000}
          autosize
          minRows={4}
          data-autofocus
          onChange={(event) => {
            setText(event.currentTarget.value);
          }}
        />
        {explain.error !== null && <ProblemNotice error={explain.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            disabled={text.trim() === ""}
            loading={explain.isPending}
            onClick={() => {
              explain.mutate({ account: line.account, explanation: text.trim() }, { onSuccess: onClose });
            }}
          >
            {t("flux.explain")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

function Review({ entity, period, flux, canReview }: {
  entity: string;
  period: string;
  flux: { review: { reviewed_by: string; reviewed_at: string; current: boolean } | null; unexplained: string[] };
  canReview: boolean;
}) {
  const { review } = useFluxChanges(entity, period);
  const done = flux.review;
  return (
    <Stack gap={6} align="flex-end">
      <Group gap="sm">
        {done !== null && (
          <Stack gap={0} align="flex-end">
            <Badge color={done.current ? "teal" : "yellow"} variant="light" radius="sm" tt="none" size="lg">
              {done.current ? t("flux.done.review") : t("flux.reviewStale")}
            </Badge>
            <Text size="xs" c="dimmed">
              <PersonName id={done.reviewed_by} />, {formatDateTime(done.reviewed_at)}
            </Text>
          </Stack>
        )}
        {canReview && !done?.current && (
          <Button
            disabled={flux.unexplained.length > 0}
            loading={review.isPending}
            onClick={() => {
              review.mutate();
            }}
          >
            {t("flux.review")}
          </Button>
        )}
      </Group>
      {review.error !== null && <ProblemNotice error={review.error} />}
    </Stack>
  );
}
