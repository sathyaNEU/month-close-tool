// The tie-outs (Stage 9b; Closewise's design since Stage 14): the Databricks GL against the ERP's trial balance for the
// working period, every ERP upload for that period (accepted or not, with its problems), and posted journals in
// Postgres against the Delta ledger. A difference is listed as the server reports it, never smoothed over. Uploads come
// from the ERP's integration client, not from people, so this page only reads.

import { Badge, Group, Paper, Stack, Switch, Tabs, Text, Title } from "@mantine/core";
import { useState } from "react";

import { isApiError } from "../../api/problem";
import { useErpExtracts, useErpTieOut, usePeriods, usePostingTieOut } from "../../api/queries";
import type { ErpExtract, ErpTieOutLine } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, RecordTable, type Crumb } from "../../ui/page";
import { inFileOrder } from "../journals/importModel";
import { useAccounts } from "./accounts";

const CRUMBS: Crumb[] = [{ label: t("nav.module.reporting") }, { label: t("tieouts.title") }];

export function TieOutsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods();
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("tieouts.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  if (!workspace.can("journal.export", entity)) {
    return <PageHeader title={t("tieouts.title")} subtitle={t("tieouts.notAllowed", { entity })} crumbs={CRUMBS} />;
  }
  if (period === undefined) return <PageHeader title={t("tieouts.title")} subtitle={t("context.pickPeriod")} crumbs={CRUMBS} />;
  return (
    <>
      <PageHeader
        title={t("tieouts.title")}
        subtitle={t("tieouts.intro", { entity, period: formatPeriod(period) })}
        crumbs={CRUMBS}
      />
      <Tabs defaultValue="erp" keepMounted={false}>
        <Tabs.List aria-label={t("tieouts.title")} mb="md">
          <Tabs.Tab value="erp">{t("tieouts.tab.erp")}</Tabs.Tab>
          <Tabs.Tab value="uploads">{t("tieouts.tab.uploads")}</Tabs.Tab>
          <Tabs.Tab value="posting">{t("tieouts.tab.posting")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="erp">
          <ErpTab entity={entity} period={period} />
        </Tabs.Panel>
        <Tabs.Panel value="uploads">
          <UploadsTab entity={entity} period={period} />
        </Tabs.Panel>
        <Tabs.Panel value="posting">
          <PostingTab entity={entity} />
        </Tabs.Panel>
      </Tabs>
    </>
  );
}

const STATUS_COLOUR: Record<ErpTieOutLine["status"], string> = {
  ties: "teal",
  differs: "red",
  gl_only: "orange",
  erp_only: "violet",
};

function Verdict({ ties, label }: { ties: boolean; label: string }) {
  return (
    <Group aria-live="polite">
      <Badge color={ties ? "teal" : "red"} variant="light" radius="sm" tt="none" size="lg">
        {label}
      </Badge>
    </Group>
  );
}

function ErpTab({ entity, period }: { entity: string; period: string }) {
  const tie = useErpTieOut(entity, period);
  const { names, currency, exponent } = useAccounts(entity);
  const [all, setAll] = useState(false);
  if (tie.isPending) return <Loading />;
  if (tie.isError) {
    if (isApiError(tie.error) && tie.error.status === 404) {
      return (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("tieouts.erp.none", { entity, period: formatPeriod(period) })}</Empty>
        </Paper>
      );
    }
    return <ProblemNotice error={tie.error} onRetry={() => void tie.refetch()} />;
  }
  const r = tie.data;
  const shown = all ? r.items : r.items.filter((i) => i.status !== "ties");
  const money = (minor: bigint) => <Money minor={minor} currency={currency} exponent={exponent} bare />;
  return (
    <Stack gap="md">
      <Text size="sm" c="dimmed">
        {t("tieouts.erp.intro", { version: r.extract.version, uploaded: formatDateTime(r.extract.uploaded_at), currency })}
      </Text>
      <Group justify="space-between">
        <Verdict ties={r.ties} label={r.ties ? t("tieouts.ties") : t("tieouts.differences", { count: r.differences })} />
        <Switch
          id="tieout-all"
          label={t("tieouts.erp.showAll")}
          checked={all}
          onChange={(event) => {
            setAll(event.currentTarget.checked);
          }}
        />
      </Group>
      {shown.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("tieouts.erp.allTie")}</Empty>
        </Paper>
      ) : (
        <Paper withBorder radius="md" p="md" shadow="xs">
          <RecordTable
            label={t("tieouts.tab.erp")}
            rows={shown}
            rowKey={(line) => line.account}
            columns={[
              {
                key: "account",
                header: t("tieouts.col.account"),
                cell: (line) => (
                  <>
                    <Text span ff="monospace" fw={600} size="sm">
                      {line.account}
                    </Text>{" "}
                    {names.get(line.account) ?? ""}
                  </>
                ),
              },
              { key: "gl", header: t("tieouts.col.gl"), numeric: true, cell: (line) => money(line.gl_closing_minor) },
              { key: "erp", header: t("tieouts.col.erp"), numeric: true, cell: (line) => money(line.erp_balance_minor) },
              {
                key: "difference",
                header: t("tieouts.col.difference"),
                numeric: true,
                cell: (line) => money(line.difference_minor),
              },
              {
                key: "status",
                header: t("tieouts.col.status"),
                cell: (line) => (
                  <Badge color={STATUS_COLOUR[line.status]} variant="light" radius="sm" tt="none">
                    {t(`tieouts.status.${line.status}`)}
                  </Badge>
                ),
              },
            ]}
          />
        </Paper>
      )}
    </Stack>
  );
}

function UploadsTab({ entity, period }: { entity: string; period: string }) {
  const extracts = useErpExtracts(entity, period);
  if (extracts.isPending) return <Loading />;
  if (extracts.isError) return <ProblemNotice error={extracts.error} onRetry={() => void extracts.refetch()} />;
  const items = [...extracts.data.items].reverse(); // the latest first
  if (items.length === 0) {
    return (
      <Paper withBorder radius="md" p="xl">
        <Empty>{t("tieouts.uploads.none", { entity, period: formatPeriod(period) })}</Empty>
      </Paper>
    );
  }
  return (
    <Stack gap="md">
      <Text size="sm" c="dimmed">
        {t("tieouts.uploads.intro")}
      </Text>
      <ul className="cw-card-list">
        {items.map((x) => (
          <Upload key={x.extract_id} extract={x} />
        ))}
      </ul>
    </Stack>
  );
}

function Upload({ extract }: { extract: ErpExtract }) {
  const accepted = extract.status === "accepted";
  const issues = inFileOrder(extract.issues);
  const heading = `upload-${extract.extract_id}`;
  const title = t("tieouts.uploads.version", { version: extract.version });
  return (
    <li aria-labelledby={heading}>
      <Paper withBorder radius="md" p="md" shadow="xs">
        <Stack gap="sm">
          <Group gap="sm">
            <Title order={3} fz={16} fw={650} id={heading}>
              {title}{" "}
              <Badge color={accepted ? "teal" : "red"} variant="light" radius="sm" tt="none" ml={6}>
                {accepted ? t("tieouts.uploads.accepted") : t("tieouts.uploads.rejected")}
              </Badge>
            </Title>
          </Group>
          <Text size="sm" c="dimmed">
            {t("tieouts.uploads.meta", { lines: extract.line_count, at: formatDateTime(extract.uploaded_at) })}{" "}
            <PersonName id={extract.uploaded_by} />
          </Text>
          <Text size="xs" c="dimmed">
            {t("tieouts.uploads.sha256")} <code className="digest">{extract.sha256}</code>
          </Text>
          {issues.length > 0 && (
            <RecordTable
              label={title}
              rows={issues.map((issue, i) => ({ issue, key: `${issue.path}-${String(i)}` }))}
              rowKey={(row) => row.key}
              columns={[
                {
                  key: "line",
                  header: t("imports.col.line"),
                  numeric: true,
                  width: 80,
                  cell: ({ issue }) => issue.line ?? t("imports.wholeFile"),
                },
                {
                  key: "problem",
                  header: t("imports.col.problem"),
                  cell: ({ issue }) => <span className="prewrap">{issue.message}</span>,
                },
              ]}
            />
          )}
        </Stack>
      </Paper>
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
    <Stack gap="md">
      <Text size="sm" c="dimmed">
        {t("tieouts.posting.intro", { entity, currency })}
      </Text>
      <Verdict ties={r.ties} label={r.ties ? t("tieouts.ties") : t("tieouts.posting.differs")} />
      {r.items.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("tieouts.posting.none", { entity })}</Empty>
        </Paper>
      ) : (
        <Paper withBorder radius="md" p="md" shadow="xs">
          <RecordTable
            label={t("tieouts.tab.posting")}
            rows={r.items}
            rowKey={(line) => `${line.entity_id}-${line.period}`}
            columns={[
              { key: "period", header: t("tieouts.col.period"), cell: (line) => formatPeriod(line.period) },
              { key: "pgLines", header: t("tieouts.col.pgLines"), numeric: true, cell: (line) => line.postgres.lines },
              { key: "ledgerLines", header: t("tieouts.col.ledgerLines"), numeric: true, cell: (line) => line.ledger.lines },
              {
                key: "pgDebits",
                header: t("tieouts.col.pgDebits"),
                numeric: true,
                cell: (line) => money(line.postgres.debit_minor),
              },
              {
                key: "ledgerDebits",
                header: t("tieouts.col.ledgerDebits"),
                numeric: true,
                cell: (line) => money(line.ledger.debit_minor),
              },
              {
                key: "pgCredits",
                header: t("tieouts.col.pgCredits"),
                numeric: true,
                cell: (line) => money(line.postgres.credit_minor),
              },
              {
                key: "ledgerCredits",
                header: t("tieouts.col.ledgerCredits"),
                numeric: true,
                cell: (line) => money(line.ledger.credit_minor),
              },
              {
                key: "status",
                header: t("tieouts.col.status"),
                cell: (line) => (
                  <Badge color={line.ties ? "teal" : "red"} variant="light" radius="sm" tt="none">
                    {line.ties ? t("tieouts.status.ties") : t("tieouts.status.differs")}
                  </Badge>
                ),
              },
            ]}
          />
        </Paper>
      )}
    </Stack>
  );
}
