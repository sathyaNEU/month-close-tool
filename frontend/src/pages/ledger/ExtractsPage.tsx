// ERP file extracts (Stage 16c-2 and 16c-3): for an ERP without a connector, the working period's posted journals the
// ERP hasn't answered for, as files. Controllers make an extract; each journal goes into one, and the list keeps every
// extract with who made it, when, and its totals. A download is the extract's files made again and checked against
// its manifest, a ZIP the browser saves.

import { Alert, Anchor, Button, Group, Paper, Stack, Text } from "@mantine/core";

import { extractDownloadUrl } from "../../api/endpoints";
import { useExtracts, useExtractWaiting, useMakeExtract, usePeriods } from "../../api/queries";
import type { ExtractTotals, JournalExtract } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { currencyExponent, formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Panel, RecordTable, type Crumb } from "../../ui/page";

const CRUMBS: Crumb[] = [{ label: t("nav.module.reporting") }, { label: t("extracts.title") }];

export function ExtractsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods();
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("extracts.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  if (!workspace.can("journal.export", entity)) {
    return <PageHeader title={t("extracts.title")} subtitle={t("extracts.notAllowed", { entity })} crumbs={CRUMBS} />;
  }
  if (period === undefined) return <PageHeader title={t("extracts.title")} subtitle={t("context.pickPeriod")} crumbs={CRUMBS} />;
  return (
    <>
      <PageHeader
        title={t("extracts.title")}
        subtitle={t("extracts.intro", { entity, period: formatPeriod(period) })}
        crumbs={CRUMBS}
      />
      <Stack gap="lg">
        <Waiting key={`${entity}:${period}`} entity={entity} period={period} />
        <Extracts key={entity} entity={entity} />
      </Stack>
    </>
  );
}

/** What waits for the next extract of the period, and Make an extract for those who may post. */
function Waiting({ entity, period }: { entity: string; period: string }) {
  const workspace = useWorkspace();
  const waiting = useExtractWaiting(entity, period);
  const make = useMakeExtract(entity, period);
  if (waiting.isPending) return <Loading />;
  if (waiting.isError) return <ProblemNotice error={waiting.error} onRetry={() => void waiting.refetch()} />;
  const { journals, lines, connector } = waiting.data;
  if (connector) {
    return (
      <Alert color="blue" variant="light">
        {t("extracts.connector", { entity })}
      </Alert>
    );
  }
  return (
    <Panel>
      <Stack gap="sm">
        <Group justify="space-between" align="center">
          <Text size="sm" aria-live="polite">
            {journals > 0
              ? t("extracts.waiting", { journals, lines })
              : t("extracts.nothingWaiting", { period: formatPeriod(period) })}
          </Text>
          {workspace.can("journal.post", entity) && (
            <Button
              disabled={journals === 0 || make.isPending}
              loading={make.isPending}
              onClick={() => {
                make.mutate();
              }}
            >
              {t("extracts.make")}
            </Button>
          )}
        </Group>
        {make.isSuccess && (
          <Alert color="teal" variant="light">
            <Group justify="space-between">
              <Text size="sm" fw={600}>
                {t("extracts.made", { journals: make.data.journal_count, lines: make.data.line_count })}
              </Text>
              <Download extract={make.data} />
            </Group>
          </Alert>
        )}
        {make.isError && <ProblemNotice error={make.error} />}
      </Stack>
    </Panel>
  );
}

function Extracts({ entity }: { entity: string }) {
  const pager = usePager({ entity });
  const extracts = useExtracts(entity, pager.cursor);
  const label = t("extracts.list");
  return (
    <Stack gap="sm">
      <Text component="h2" size="lg" fw={650} m={0}>
        {label}
      </Text>
      <div aria-busy={extracts.isFetching}>
        {extracts.isPending ? (
          <Loading />
        ) : extracts.isError ? (
          <ProblemNotice error={extracts.error} onRetry={() => void extracts.refetch()} />
        ) : extracts.data.items.length === 0 ? (
          <Paper withBorder radius="md" p="xl">
            <Empty>{t("extracts.none", { entity })}</Empty>
          </Paper>
        ) : (
          <Paper withBorder radius="md" p="md" shadow="xs">
            <RecordTable
              label={label}
              rows={extracts.data.items}
              rowKey={(x: JournalExtract) => x.extract_id}
              columns={[
                { key: "made", header: t("extracts.col.made"), cell: (x) => formatDateTime(x.created_at) },
                { key: "by", header: t("extracts.col.by"), cell: (x) => <PersonName id={x.created_by} /> },
                { key: "period", header: t("extracts.col.period"), cell: (x) => formatPeriod(x.period) },
                { key: "journals", header: t("extracts.col.journals"), numeric: true, cell: (x) => x.journal_count },
                { key: "lines", header: t("extracts.col.lines"), numeric: true, cell: (x) => x.line_count },
                { key: "totals", header: t("extracts.col.totals"), cell: (x) => <Totals totals={x.totals} /> },
                { key: "file", header: t("extracts.col.file"), cell: (x) => <Download extract={x} /> },
              ]}
            />
          </Paper>
        )}
      </div>
      <Pager pager={pager} nextCursor={extracts.data?.next_cursor} busy={extracts.isPlaceholderData} />
    </Stack>
  );
}

/** Each currency's debits, the same as its credits in a posted journal's own currency. */
function Totals({ totals }: { totals: Record<string, ExtractTotals> }) {
  return (
    <Stack gap={2}>
      {Object.entries(totals).map(([currency, total]) => (
        <Money key={currency} minor={total.debit_minor} currency={currency} exponent={currencyExponent(currency)} />
      ))}
    </Stack>
  );
}

/** A plain link, as the evidence pack's: the browser saves the ZIP, however large. */
function Download({ extract }: { extract: JournalExtract }) {
  return (
    <Anchor
      href={extractDownloadUrl(extract.extract_id)}
      download
      size="sm"
      fw={600}
      aria-label={t("extracts.downloadLabel", { at: formatDateTime(extract.created_at) })}
    >
      {t("extracts.download")}
    </Anchor>
  );
}
