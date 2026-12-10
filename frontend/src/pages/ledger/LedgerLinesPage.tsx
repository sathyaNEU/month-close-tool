// An account's posted lines in a period (Stage 9b; Closewise's design since Stage 14), each with its journal, a page
// at a time, on the grid.

import { Anchor, Button, Group, Paper, Stack, Text } from "@mantine/core";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useLedgerLines, usePeriods, useSetup } from "../../api/queries";
import type { LedgerLine } from "../../api/types";
import { useWorkingContext } from "../../app/workspace";
import { Loading, Money, PageHeader, ProblemNotice } from "../../components/common";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { DataGrid, type GridColumn } from "../../ui/DataGrid";
import { Empty, type Crumb } from "../../ui/page";

const CRUMBS: Crumb[] = [{ label: t("nav.module.reporting") }, { label: t("ledger.title"), to: "/ledger" }];

export function LedgerLinesPage() {
  const periods = usePeriods();
  const working = useWorkingContext(periods.data?.items ?? []);
  const [params] = useSearchParams();
  const account = params.get("account") ?? "";
  const period = params.get("period") ?? working.period ?? "";
  const entity = working.entity;
  if (entity === undefined) return <PageHeader title={t("ledger.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  return <Lines entity={entity} period={period} account={account} />;
}

function Lines({ entity, period, account }: { entity: string; period: string; account: string }) {
  const [cursors, setCursors] = useState<string[]>([]);
  const lines = useLedgerLines(entity, period, account, cursors.at(-1) ?? "");
  const setup = useSetup(entity);
  const name = setup.data?.chart.accounts.find((a) => a.code === account)?.name ?? "";
  const exponent = (currency: string) => setup.data?.currency_exponents[currency] ?? 2;
  const amount = (line: LedgerLine, side: "DR" | "CR") =>
    line.side === side ? <Money minor={line.amount_minor} currency={line.currency} exponent={exponent(line.currency)} bare /> : null;
  const columns: GridColumn<LedgerLine>[] = [
    {
      colId: "journal",
      headerName: t("ledger.lines.col.journal"),
      width: 150,
      pinned: "left",
      valueGetter: ({ data }) => (data === undefined ? "" : t("journals.number", { entity: data.entity_id, number: data.number })),
      cellRenderer: ({ data }: { data?: LedgerLine }) =>
        data && (
          <Anchor component={Link} to={`/journals/${data.journal_id}`} fw={600} size="sm">
            {t("journals.number", { entity: data.entity_id, number: data.number })}
          </Anchor>
        ),
    },
    {
      colId: "description",
      headerName: t("ledger.lines.col.description"),
      flex: 2,
      minWidth: 260,
      valueGetter: ({ data }) => data?.line_description ?? data?.journal_description ?? "",
    },
    {
      colId: "debit",
      headerName: t("journal.debit"),
      type: "rightAligned",
      width: 160,
      sortable: false,
      cellRenderer: ({ data }: { data?: LedgerLine }) => data && amount(data, "DR"),
    },
    {
      colId: "credit",
      headerName: t("journal.credit"),
      type: "rightAligned",
      width: 160,
      sortable: false,
      cellRenderer: ({ data }: { data?: LedgerLine }) => data && amount(data, "CR"),
    },
    { colId: "currency", headerName: t("journal.currency"), field: "currency", width: 120 },
  ];
  const title = t("ledger.lines.title", { account: `${account} ${name}`.trim() });
  return (
    <>
      <PageHeader
        title={title}
        subtitle={t("ledger.lines.intro", { entity, period: formatPeriod(period) })}
        crumbs={[...CRUMBS, { label: account }]}
      />
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          {t("ledger.lines.engine")}
        </Text>
        <div aria-busy={lines.isFetching}>
          {lines.isPending ? (
            <Loading />
          ) : lines.isError ? (
            <ProblemNotice error={lines.error} onRetry={() => void lines.refetch()} />
          ) : lines.data.lines.length === 0 ? (
            <Paper withBorder radius="md" p="xl">
              <Empty>{t("ledger.lines.none", { period: formatPeriod(period) })}</Empty>
            </Paper>
          ) : (
            <DataGrid
              rows={lines.data.lines}
              columns={columns}
              label={t("ledger.lines.title", { account })}
              rowId={(line) => `${line.journal_id}-${String(line.line_no)}`}
            />
          )}
        </div>
        <Group component="nav" aria-label={t("journals.page", { page: cursors.length + 1 })} justify="flex-end" gap="xs">
          <Button
            variant="subtle"
            size="xs"
            disabled={cursors.length === 0}
            onClick={() => {
              setCursors(cursors.slice(0, -1));
            }}
          >
            {t("journals.previous")}
          </Button>
          <Text size="sm" c="dimmed">
            {t("journals.page", { page: cursors.length + 1 })}
          </Text>
          <Button
            variant="subtle"
            size="xs"
            disabled={!lines.data?.next_cursor || lines.isPlaceholderData}
            onClick={() => {
              const next = lines.data?.next_cursor;
              if (next) setCursors([...cursors, next]);
            }}
          >
            {t("journals.next")}
          </Button>
        </Group>
      </Stack>
    </>
  );
}
