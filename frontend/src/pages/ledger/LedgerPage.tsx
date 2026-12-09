// The ledger (Stage 9b): each account's balances for a period, the roll-forward across periods, and every account's
// drill-down to its posted lines. The reads go through the read path, which keeps them to the caller's entities.

import {
  Select,
  SelectItem,
  Tab,
  TabList,
  TabPanel,
  TabPanels,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  Tag,
} from "@carbon/react";
import { useState } from "react";
import { Link } from "react-router";

import { useBalances, usePeriods, useRollForward, useSetup } from "../../api/queries";
import { useWorkingContext } from "../../app/workspace";
import { Loading, Money, PageHeader, ProblemNotice } from "../../components/common";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";

export function LedgerPage() {
  const periods = usePeriods();
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("ledger.title")} subtitle={t("context.pickEntity")} />;
  if (period === undefined) return <PageHeader title={t("ledger.title")} subtitle={t("context.pickPeriod")} />;
  const options = (periods.data?.items ?? [])
    .filter((p) => p.entity_id === entity)
    .map((p) => p.period)
    .sort();
  return (
    <>
      <PageHeader title={t("ledger.title")} />
      <Tabs>
        <TabList aria-label={t("ledger.title")}>
          <Tab>{t("ledger.tab.balances")}</Tab>
          <Tab>{t("ledger.tab.rollForward")}</Tab>
        </TabList>
        <TabPanels>
          <TabPanel>
            <BalancesTab entity={entity} period={period} />
          </TabPanel>
          <TabPanel>
            <RollForwardTab entity={entity} period={period} options={options} />
          </TabPanel>
        </TabPanels>
      </Tabs>
    </>
  );
}

function useAccounts(entity: string): { names: Map<string, string>; currency: string; exponent: number } {
  const setup = useSetup(entity);
  const currency = setup.data?.entity.functional_currency ?? "USD";
  return {
    names: new Map((setup.data?.chart.accounts ?? []).map((a) => [a.code, a.name])),
    currency,
    exponent: setup.data?.currency_exponents[currency] ?? 2,
  };
}

function BalancesTab({ entity, period }: { entity: string; period: string }) {
  const balances = useBalances(entity, period);
  const { names, currency, exponent } = useAccounts(entity);
  if (balances.isPending) return <Loading />;
  if (balances.isError) return <ProblemNotice error={balances.error} onRetry={() => void balances.refetch()} />;
  const b = balances.data;
  const money = (minor: bigint) => <Money minor={minor} currency={currency} exponent={exponent} bare />;
  return (
    <>
      <p className="ledger-intro">
        {t("ledger.intro", { entity, period: formatPeriod(period), currency })}{" "}
        <Tag size="sm" type={b.balanced ? "green" : "red"}>
          {b.balanced ? t("ledger.balanced") : t("ledger.unbalanced")}
        </Tag>
      </p>
      {b.accounts.length === 0 ? (
        <p className="empty-state">{t("ledger.empty", { period: formatPeriod(period) })}</p>
      ) : (
        <TableContainer>
          <div className="table-scroll" role="region" aria-label={t("ledger.tab.balances")} tabIndex={0}>
            <Table size="sm" aria-label={t("ledger.tab.balances")}>
              <TableHead>
                <TableRow>
                  <TableHeader>{t("ledger.col.account")}</TableHeader>
                  <TableHeader className="cell-number">{t("ledger.col.opening")}</TableHeader>
                  <TableHeader className="cell-number">{t("ledger.col.debits")}</TableHeader>
                  <TableHeader className="cell-number">{t("ledger.col.credits")}</TableHeader>
                  <TableHeader className="cell-number">{t("ledger.col.closing")}</TableHeader>
                  <TableHeader className="cell-number">{t("ledger.col.lines")}</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {b.accounts.map((a) => (
                  <TableRow key={a.account}>
                    <TableCell>
                      <Link to={`/ledger/lines?account=${a.account}&period=${period}`}>
                        <span className="account-code">{a.account}</span> {names.get(a.account) ?? ""}
                      </Link>
                    </TableCell>
                    <TableCell className="cell-number">{money(a.opening_minor)}</TableCell>
                    <TableCell className="cell-number">{money(a.debits_minor)}</TableCell>
                    <TableCell className="cell-number">{money(a.credits_minor)}</TableCell>
                    <TableCell className="cell-number">{money(a.closing_minor)}</TableCell>
                    <TableCell className="cell-number">{a.lines}</TableCell>
                  </TableRow>
                ))}
                <TableRow className="totals-row">
                  <TableCell>{t("journal.totals")}</TableCell>
                  <TableCell />
                  <TableCell className="cell-number">{money(b.debits_minor)}</TableCell>
                  <TableCell className="cell-number">{money(b.credits_minor)}</TableCell>
                  <TableCell />
                  <TableCell />
                </TableRow>
              </TableBody>
            </Table>
          </div>
        </TableContainer>
      )}
    </>
  );
}

function RollForwardTab({ entity, period, options }: { entity: string; period: string; options: string[] }) {
  const start = options[Math.max(0, options.indexOf(period) - 2)] ?? period;
  const [from, setFrom] = useState(start);
  const [to, setTo] = useState(period);
  const roll = useRollForward(entity, from, to);
  const { names, currency, exponent } = useAccounts(entity);
  const money = (minor: bigint) => <Money minor={minor} currency={currency} exponent={exponent} bare />;
  return (
    <>
      <div className="context-bar">
        <Select id="roll-from" labelText={t("ledger.from")} inline size="sm" value={from} onChange={(e) => { setFrom(e.target.value); }}>
          {options.map((p) => (
            <SelectItem key={p} value={p} text={formatPeriod(p)} />
          ))}
        </Select>
        <Select id="roll-to" labelText={t("ledger.to")} inline size="sm" value={to} onChange={(e) => { setTo(e.target.value); }}>
          {options.map((p) => (
            <SelectItem key={p} value={p} text={formatPeriod(p)} />
          ))}
        </Select>
      </div>
      {roll.isPending ? (
        <Loading />
      ) : roll.isError ? (
        <ProblemNotice error={roll.error} onRetry={() => void roll.refetch()} />
      ) : (
        <>
          <p aria-live="polite">
            <Tag size="sm" type={roll.data.ties ? "green" : "red"}>
              {roll.data.ties ? t("ledger.ties") : t("ledger.breaks", { count: roll.data.breaks.length })}
            </Tag>
          </p>
          {roll.data.periods.map((p) => (
            <section key={p.period} aria-labelledby={`roll-${p.period}`} className="journal-section">
              <h2 id={`roll-${p.period}`} className="section-title">
                {formatPeriod(p.period)}
              </h2>
              <div className="table-scroll" role="region" aria-labelledby={`roll-${p.period}`} tabIndex={0}>
                <Table size="sm" aria-labelledby={`roll-${p.period}`}>
                  <TableHead>
                    <TableRow>
                      <TableHeader>{t("ledger.col.account")}</TableHeader>
                      <TableHeader className="cell-number">{t("ledger.col.opening")}</TableHeader>
                      <TableHeader className="cell-number">{t("ledger.col.debits")}</TableHeader>
                      <TableHeader className="cell-number">{t("ledger.col.credits")}</TableHeader>
                      <TableHeader className="cell-number">{t("ledger.col.closing")}</TableHeader>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {p.accounts.map((a) => (
                      <TableRow key={a.account}>
                        <TableCell>
                          <span className="account-code">{a.account}</span> {names.get(a.account) ?? ""}
                        </TableCell>
                        <TableCell className="cell-number">{money(a.opening_minor)}</TableCell>
                        <TableCell className="cell-number">{money(a.debits_minor)}</TableCell>
                        <TableCell className="cell-number">{money(a.credits_minor)}</TableCell>
                        <TableCell className="cell-number">{money(a.closing_minor)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </section>
          ))}
        </>
      )}
    </>
  );
}
