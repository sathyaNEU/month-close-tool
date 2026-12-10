// The ledger (Stage 9b; Closewise's design since Stage 14): each account's balances for a period, the roll-forward
// across periods, and every account's drill-down to its posted lines. The reads go through the read path, which keeps
// them to the caller's entities.

import { Anchor, Badge, Box, Group, Paper, Select, Stack, Table, Tabs, Text, Title } from "@mantine/core";
import { useState } from "react";
import { Link } from "react-router";

import { useBalances, usePeriods, useRollForward } from "../../api/queries";
import { useWorkingContext } from "../../app/workspace";
import { Loading, Money, PageHeader, ProblemNotice } from "../../components/common";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, type Crumb } from "../../ui/page";
import { useAccounts } from "./accounts";

const CRUMBS: Crumb[] = [{ label: t("nav.module.reporting") }, { label: t("ledger.title") }];
const NUMERIC = { textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;

export function LedgerPage() {
  const periods = usePeriods();
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("ledger.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  if (period === undefined) return <PageHeader title={t("ledger.title")} subtitle={t("context.pickPeriod")} crumbs={CRUMBS} />;
  const options = (periods.data?.items ?? [])
    .filter((p) => p.entity_id === entity)
    .map((p) => p.period)
    .sort();
  return (
    <>
      <PageHeader title={t("ledger.title")} crumbs={CRUMBS} />
      <Tabs defaultValue="balances" keepMounted={false}>
        <Tabs.List aria-label={t("ledger.title")} mb="md">
          <Tabs.Tab value="balances">{t("ledger.tab.balances")}</Tabs.Tab>
          <Tabs.Tab value="roll">{t("ledger.tab.rollForward")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="balances">
          <BalancesTab entity={entity} period={period} />
        </Tabs.Panel>
        <Tabs.Panel value="roll">
          <RollForwardTab entity={entity} period={period} options={options} />
        </Tabs.Panel>
      </Tabs>
    </>
  );
}

function BalancesTab({ entity, period }: { entity: string; period: string }) {
  const balances = useBalances(entity, period);
  const { names, currency, exponent } = useAccounts(entity);
  if (balances.isPending) return <Loading />;
  if (balances.isError) return <ProblemNotice error={balances.error} onRetry={() => void balances.refetch()} />;
  const b = balances.data;
  const money = (minor: bigint) => <Money minor={minor} currency={currency} exponent={exponent} bare />;
  const label = t("ledger.tab.balances");
  return (
    <Stack gap="md">
      <Group gap="sm">
        <Text size="sm" c="dimmed">
          {t("ledger.intro", { entity, period: formatPeriod(period), currency })}
        </Text>
        <Badge color={b.balanced ? "teal" : "red"} variant="light" radius="sm" tt="none">
          {b.balanced ? t("ledger.balanced") : t("ledger.unbalanced")}
        </Badge>
      </Group>
      {b.accounts.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("ledger.empty", { period: formatPeriod(period) })}</Empty>
        </Paper>
      ) : (
        <Paper withBorder radius="md" p="md" shadow="xs">
          <Box className="table-scroll" role="region" aria-label={label} tabIndex={0}>
            <Table aria-label={label} verticalSpacing="sm" highlightOnHover className="cw-table">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("ledger.col.account")}</Table.Th>
                  <Table.Th style={NUMERIC}>{t("ledger.col.opening")}</Table.Th>
                  <Table.Th style={NUMERIC}>{t("ledger.col.debits")}</Table.Th>
                  <Table.Th style={NUMERIC}>{t("ledger.col.credits")}</Table.Th>
                  <Table.Th style={NUMERIC}>{t("ledger.col.closing")}</Table.Th>
                  <Table.Th style={NUMERIC}>{t("ledger.col.lines")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {b.accounts.map((a) => (
                  <Table.Tr key={a.account}>
                    <Table.Td>
                      <Anchor component={Link} to={`/ledger/lines?account=${a.account}&period=${period}`} size="sm">
                        <Text span ff="monospace" fw={600} size="sm">
                          {a.account}
                        </Text>{" "}
                        {names.get(a.account) ?? ""}
                      </Anchor>
                    </Table.Td>
                    <Table.Td style={NUMERIC}>{money(a.opening_minor)}</Table.Td>
                    <Table.Td style={NUMERIC}>{money(a.debits_minor)}</Table.Td>
                    <Table.Td style={NUMERIC}>{money(a.credits_minor)}</Table.Td>
                    <Table.Td style={NUMERIC}>
                      <Text span fw={600} size="sm">
                        {money(a.closing_minor)}
                      </Text>
                    </Table.Td>
                    <Table.Td style={NUMERIC}>{a.lines}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
              <Table.Tfoot>
                <Table.Tr fw={650}>
                  <Table.Td>{t("journal.totals")}</Table.Td>
                  <Table.Td />
                  <Table.Td style={NUMERIC}>{money(b.debits_minor)}</Table.Td>
                  <Table.Td style={NUMERIC}>{money(b.credits_minor)}</Table.Td>
                  <Table.Td />
                  <Table.Td />
                </Table.Tr>
              </Table.Tfoot>
            </Table>
          </Box>
        </Paper>
      )}
    </Stack>
  );
}

function RollForwardTab({ entity, period, options }: { entity: string; period: string; options: string[] }) {
  const start = options[Math.max(0, options.indexOf(period) - 2)] ?? period;
  const [from, setFrom] = useState(start);
  const [to, setTo] = useState(period);
  const roll = useRollForward(entity, from, to);
  const { names, currency, exponent } = useAccounts(entity);
  const money = (minor: bigint) => <Money minor={minor} currency={currency} exponent={exponent} bare />;
  const choices = options.map((p) => ({ value: p, label: formatPeriod(p) }));
  return (
    <Stack gap="md">
      <Paper withBorder radius="md" p="md" component="section" aria-label={t("journals.filters")}>
        <Group gap="lg" align="flex-end">
          <Select
            id="roll-from"
            label={t("ledger.from")}
            w={200}
            allowDeselect={false}
            data={choices}
            value={from}
            onChange={(value) => {
              if (value !== null) setFrom(value);
            }}
          />
          <Select
            id="roll-to"
            label={t("ledger.to")}
            w={200}
            allowDeselect={false}
            data={choices}
            value={to}
            onChange={(value) => {
              if (value !== null) setTo(value);
            }}
          />
        </Group>
      </Paper>
      {roll.isPending ? (
        <Loading />
      ) : roll.isError ? (
        <ProblemNotice error={roll.error} onRetry={() => void roll.refetch()} />
      ) : (
        <>
          <Group aria-live="polite">
            <Badge color={roll.data.ties ? "teal" : "red"} variant="light" radius="sm" tt="none" size="lg">
              {roll.data.ties ? t("ledger.ties") : t("ledger.breaks", { count: roll.data.breaks.length })}
            </Badge>
          </Group>
          {roll.data.periods.map((p) => (
            <Paper
              key={p.period}
              withBorder
              radius="md"
              p="md"
              shadow="xs"
              component="section"
              aria-labelledby={`roll-${p.period}`}
            >
              <Title order={2} fz={16} fw={650} mb="sm" id={`roll-${p.period}`}>
                {formatPeriod(p.period)}
              </Title>
              <Box className="table-scroll" role="region" aria-labelledby={`roll-${p.period}`} tabIndex={0}>
                <Table aria-labelledby={`roll-${p.period}`} verticalSpacing="xs" highlightOnHover className="cw-table">
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>{t("ledger.col.account")}</Table.Th>
                      <Table.Th style={NUMERIC}>{t("ledger.col.opening")}</Table.Th>
                      <Table.Th style={NUMERIC}>{t("ledger.col.debits")}</Table.Th>
                      <Table.Th style={NUMERIC}>{t("ledger.col.credits")}</Table.Th>
                      <Table.Th style={NUMERIC}>{t("ledger.col.closing")}</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {p.accounts.map((a) => (
                      <Table.Tr key={a.account}>
                        <Table.Td>
                          <Text span ff="monospace" fw={600} size="sm">
                            {a.account}
                          </Text>{" "}
                          {names.get(a.account) ?? ""}
                        </Table.Td>
                        <Table.Td style={NUMERIC}>{money(a.opening_minor)}</Table.Td>
                        <Table.Td style={NUMERIC}>{money(a.debits_minor)}</Table.Td>
                        <Table.Td style={NUMERIC}>{money(a.credits_minor)}</Table.Td>
                        <Table.Td style={NUMERIC}>{money(a.closing_minor)}</Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Box>
            </Paper>
          ))}
        </>
      )}
    </Stack>
  );
}
