// An account's posted lines in a period (Stage 9b), each with its journal, a page at a time.

import { Breadcrumb, BreadcrumbItem, Button, Table, TableBody, TableCell, TableContainer, TableHead, TableHeader, TableRow } from "@carbon/react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useLedgerLines, usePeriods, useSetup } from "../../api/queries";
import { useWorkingContext } from "../../app/workspace";
import { Loading, Money, PageHeader, ProblemNotice } from "../../components/common";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";

export function LedgerLinesPage() {
  const periods = usePeriods();
  const working = useWorkingContext(periods.data?.items ?? []);
  const [params] = useSearchParams();
  const account = params.get("account") ?? "";
  const period = params.get("period") ?? working.period ?? "";
  const entity = working.entity;
  if (entity === undefined) return <PageHeader title={t("ledger.title")} subtitle={t("context.pickEntity")} />;
  return <Lines entity={entity} period={period} account={account} />;
}

function Lines({ entity, period, account }: { entity: string; period: string; account: string }) {
  const [cursors, setCursors] = useState<string[]>([]);
  const lines = useLedgerLines(entity, period, account, cursors.at(-1) ?? "");
  const setup = useSetup(entity);
  const name = setup.data?.chart.accounts.find((a) => a.code === account)?.name ?? "";
  const exponent = (currency: string) => setup.data?.currency_exponents[currency] ?? 2;
  return (
    <>
      <PageHeader
        title={t("ledger.lines.title", { account: `${account} ${name}`.trim() })}
        subtitle={t("ledger.lines.intro", { entity, period: formatPeriod(period) })}
      >
        <Breadcrumb noTrailingSlash>
          <BreadcrumbItem>
            <Link to="/ledger">{t("ledger.title")}</Link>
          </BreadcrumbItem>
        </Breadcrumb>
      </PageHeader>
      <p className="muted helper-block">{t("ledger.lines.engine")}</p>
      {lines.isPending ? (
        <Loading />
      ) : lines.isError ? (
        <ProblemNotice error={lines.error} onRetry={() => void lines.refetch()} />
      ) : lines.data.lines.length === 0 ? (
        <p className="empty-state">{t("ledger.lines.none", { period: formatPeriod(period) })}</p>
      ) : (
        <TableContainer aria-busy={lines.isFetching}>
          <div className="table-scroll" role="region" aria-label={t("ledger.lines.title", { account })} tabIndex={0}>
            <Table size="sm" aria-label={t("ledger.lines.title", { account })}>
              <TableHead>
                <TableRow>
                  <TableHeader>{t("ledger.lines.col.journal")}</TableHeader>
                  <TableHeader>{t("ledger.lines.col.description")}</TableHeader>
                  <TableHeader className="cell-number">{t("journal.debit")}</TableHeader>
                  <TableHeader className="cell-number">{t("journal.credit")}</TableHeader>
                  <TableHeader>{t("journal.currency")}</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {lines.data.lines.map((line) => (
                  <TableRow key={`${line.journal_id}-${String(line.line_no)}`}>
                    <TableCell>
                      <Link to={`/journals/${line.journal_id}`}>
                        {t("journals.number", { entity: line.entity_id, number: line.number })}
                      </Link>
                    </TableCell>
                    <TableCell>{line.line_description ?? line.journal_description}</TableCell>
                    <TableCell className="cell-number">
                      {line.side === "DR" && <Money minor={line.amount_minor} currency={line.currency} exponent={exponent(line.currency)} bare />}
                    </TableCell>
                    <TableCell className="cell-number">
                      {line.side === "CR" && <Money minor={line.amount_minor} currency={line.currency} exponent={exponent(line.currency)} bare />}
                    </TableCell>
                    <TableCell>{line.currency}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TableContainer>
      )}
      <nav className="pager" aria-label={t("journals.page", { page: cursors.length + 1 })}>
        <Button kind="ghost" size="sm" disabled={cursors.length === 0} onClick={() => { setCursors(cursors.slice(0, -1)); }}>
          {t("journals.previous")}
        </Button>
        <span className="pager__page">{t("journals.page", { page: cursors.length + 1 })}</span>
        <Button
          kind="ghost"
          size="sm"
          disabled={!lines.data?.next_cursor || lines.isPlaceholderData}
          onClick={() => {
            const next = lines.data?.next_cursor;
            if (next) setCursors([...cursors, next]);
          }}
        >
          {t("journals.next")}
        </Button>
      </nav>
    </>
  );
}
