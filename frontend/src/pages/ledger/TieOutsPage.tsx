// The tie-outs (Stage 9b): the Databricks GL against the ERP's trial balance for the working period, every ERP upload
// for that period (accepted or not, with its problems), and posted journals in Postgres against the Delta ledger.
// A difference is listed as the server reports it, never smoothed over. Uploads come from the ERP's integration
// client, not from people, so this page only reads.

import {
  Checkbox,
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

import { isApiError } from "../../api/problem";
import { useErpExtracts, useErpTieOut, usePeriods, usePostingTieOut } from "../../api/queries";
import type { ErpExtract, ErpTieOutLine } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { inFileOrder } from "../journals/importModel";
import { useAccounts } from "./accounts";

export function TieOutsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods();
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("tieouts.title")} subtitle={t("context.pickEntity")} />;
  if (!workspace.can("journal.export", entity)) {
    return <PageHeader title={t("tieouts.title")} subtitle={t("tieouts.notAllowed", { entity })} />;
  }
  if (period === undefined) return <PageHeader title={t("tieouts.title")} subtitle={t("context.pickPeriod")} />;
  return (
    <>
      <PageHeader title={t("tieouts.title")} subtitle={t("tieouts.intro", { entity, period: formatPeriod(period) })} />
      <Tabs>
        <TabList aria-label={t("tieouts.title")}>
          <Tab>{t("tieouts.tab.erp")}</Tab>
          <Tab>{t("tieouts.tab.uploads")}</Tab>
          <Tab>{t("tieouts.tab.posting")}</Tab>
        </TabList>
        <TabPanels>
          <TabPanel>
            <ErpTab entity={entity} period={period} />
          </TabPanel>
          <TabPanel>
            <UploadsTab entity={entity} period={period} />
          </TabPanel>
          <TabPanel>
            <PostingTab entity={entity} />
          </TabPanel>
        </TabPanels>
      </Tabs>
    </>
  );
}

const STATUS_TAG: Record<ErpTieOutLine["status"], "green" | "red" | "magenta" | "purple"> = {
  ties: "green",
  differs: "red",
  gl_only: "magenta",
  erp_only: "purple",
};

function ErpTab({ entity, period }: { entity: string; period: string }) {
  const tie = useErpTieOut(entity, period);
  const { names, currency, exponent } = useAccounts(entity);
  const [all, setAll] = useState(false);
  if (tie.isPending) return <Loading />;
  if (tie.isError) {
    if (isApiError(tie.error) && tie.error.status === 404) {
      return <p className="empty-state">{t("tieouts.erp.none", { entity, period: formatPeriod(period) })}</p>;
    }
    return <ProblemNotice error={tie.error} onRetry={() => void tie.refetch()} />;
  }
  const r = tie.data;
  const shown = all ? r.items : r.items.filter((i) => i.status !== "ties");
  const money = (minor: bigint) => <Money minor={minor} currency={currency} exponent={exponent} bare />;
  return (
    <>
      <p className="ledger-intro">
        {t("tieouts.erp.intro", { version: r.extract.version, uploaded: formatDateTime(r.extract.uploaded_at), currency })}
      </p>
      <p className="helper-block" aria-live="polite">
        {r.ties ? (
          <Tag type="green">{t("tieouts.ties")}</Tag>
        ) : (
          <Tag type="red">{t("tieouts.differences", { count: r.differences })}</Tag>
        )}
      </p>
      <Checkbox
        id="tieout-all"
        labelText={t("tieouts.erp.showAll")}
        checked={all}
        onChange={(_e, { checked }) => {
          setAll(checked);
        }}
      />
      {shown.length === 0 ? (
        <p className="empty-state">{t("tieouts.erp.allTie")}</p>
      ) : (
        <TableContainer>
          <div className="table-scroll" role="region" aria-label={t("tieouts.tab.erp")} tabIndex={0}>
            <Table size="md" aria-label={t("tieouts.tab.erp")}>
              <TableHead>
                <TableRow>
                  <TableHeader>{t("tieouts.col.account")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.gl")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.erp")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.difference")}</TableHeader>
                  <TableHeader>{t("tieouts.col.status")}</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {shown.map((line) => (
                  <TableRow key={line.account}>
                    <TableCell>
                      <span className="account-code">{line.account}</span> {names.get(line.account) ?? ""}
                    </TableCell>
                    <TableCell className="cell-number">{money(line.gl_closing_minor)}</TableCell>
                    <TableCell className="cell-number">{money(line.erp_balance_minor)}</TableCell>
                    <TableCell className="cell-number">{money(line.difference_minor)}</TableCell>
                    <TableCell>
                      <Tag type={STATUS_TAG[line.status]} size="sm">
                        {t(`tieouts.status.${line.status}`)}
                      </Tag>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TableContainer>
      )}
    </>
  );
}

function UploadsTab({ entity, period }: { entity: string; period: string }) {
  const extracts = useErpExtracts(entity, period);
  if (extracts.isPending) return <Loading />;
  if (extracts.isError) return <ProblemNotice error={extracts.error} onRetry={() => void extracts.refetch()} />;
  const items = [...extracts.data.items].reverse(); // the latest first
  if (items.length === 0) {
    return <p className="empty-state">{t("tieouts.uploads.none", { entity, period: formatPeriod(period) })}</p>;
  }
  return (
    <>
      <p className="ledger-intro">{t("tieouts.uploads.intro")}</p>
      <ul className="upload-list">
        {items.map((x) => (
          <Upload key={x.extract_id} extract={x} />
        ))}
      </ul>
    </>
  );
}

function Upload({ extract }: { extract: ErpExtract }) {
  const accepted = extract.status === "accepted";
  const issues = inFileOrder(extract.issues);
  const heading = `upload-${extract.extract_id}`;
  return (
    <li className="upload-list__item" aria-labelledby={heading}>
      <h3 id={heading} className="upload-list__title">
        {t("tieouts.uploads.version", { version: extract.version })}{" "}
        <Tag type={accepted ? "green" : "red"} size="sm">
          {accepted ? t("tieouts.uploads.accepted") : t("tieouts.uploads.rejected")}
        </Tag>
      </h3>
      <p className="muted">
        {t("tieouts.uploads.meta", { lines: extract.line_count, at: formatDateTime(extract.uploaded_at) })}{" "}
        <PersonName id={extract.uploaded_by} />
      </p>
      <p className="muted">
        {t("tieouts.uploads.sha256")} <code className="digest">{extract.sha256}</code>
      </p>
      {issues.length > 0 && (
        <Table size="sm" aria-labelledby={heading}>
          <TableHead>
            <TableRow>
              <TableHeader className="cell-number">{t("imports.col.line")}</TableHeader>
              <TableHeader>{t("imports.col.problem")}</TableHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {issues.map((issue, i) => (
              <TableRow key={`${issue.path}-${String(i)}`}>
                <TableCell className="cell-number">{issue.line ?? t("imports.wholeFile")}</TableCell>
                <TableCell className="prewrap">{issue.message}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </li>
  );
}

function PostingTab({ entity }: { entity: string }) {
  const tie = usePostingTieOut(entity);
  const { currency, exponent } = useAccounts(entity);
  if (tie.isPending) return <Loading />;
  if (tie.isError) return <ProblemNotice error={tie.error} onRetry={() => void tie.refetch()} />;
  const r = tie.data;
  const money = (minor: bigint) => <Money minor={minor} currency={currency} exponent={exponent} bare />;
  return (
    <>
      <p className="ledger-intro">{t("tieouts.posting.intro", { entity, currency })}</p>
      <p className="helper-block" aria-live="polite">
        {r.ties ? <Tag type="green">{t("tieouts.ties")}</Tag> : <Tag type="red">{t("tieouts.posting.differs")}</Tag>}
      </p>
      {r.items.length === 0 ? (
        <p className="empty-state">{t("tieouts.posting.none", { entity })}</p>
      ) : (
        <TableContainer>
          <div className="table-scroll" role="region" aria-label={t("tieouts.tab.posting")} tabIndex={0}>
            <Table size="md" aria-label={t("tieouts.tab.posting")}>
              <TableHead>
                <TableRow>
                  <TableHeader>{t("tieouts.col.period")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.pgLines")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.ledgerLines")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.pgDebits")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.ledgerDebits")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.pgCredits")}</TableHeader>
                  <TableHeader className="cell-number">{t("tieouts.col.ledgerCredits")}</TableHeader>
                  <TableHeader>{t("tieouts.col.status")}</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {r.items.map((line) => (
                  <TableRow key={`${line.entity_id}-${line.period}`}>
                    <TableCell className="cell-date">{formatPeriod(line.period)}</TableCell>
                    <TableCell className="cell-number">{line.postgres.lines}</TableCell>
                    <TableCell className="cell-number">{line.ledger.lines}</TableCell>
                    <TableCell className="cell-number">{money(line.postgres.debit_minor)}</TableCell>
                    <TableCell className="cell-number">{money(line.ledger.debit_minor)}</TableCell>
                    <TableCell className="cell-number">{money(line.postgres.credit_minor)}</TableCell>
                    <TableCell className="cell-number">{money(line.ledger.credit_minor)}</TableCell>
                    <TableCell>
                      <Tag type={line.ties ? "green" : "red"} size="sm">
                        {line.ties ? t("tieouts.status.ties") : t("tieouts.status.differs")}
                      </Tag>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TableContainer>
      )}
    </>
  );
}
