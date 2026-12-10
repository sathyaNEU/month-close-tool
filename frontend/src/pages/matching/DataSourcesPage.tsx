// Data sources (Stage 15c): how each landing table becomes matching items. The list shows every source and its
// latest version; a source's page shows the version that runs: its table, the columns that identify a row, each
// canonical field's mapping in words, its filter, sign and incremental reads.

import { Alert, Anchor, Button, Group, Paper, Stack, Table, Text } from "@mantine/core";
import { Link, useParams } from "react-router";

import { useConfigs, useConfigVersion, useConfigVersions } from "../../api/queries";
import type { ConfigVersionSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { formatDate } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { printExpr } from "../../matching/expr";
import { asDataSource } from "../../matching/spec";
import { Add } from "../../ui/icons";
import { Empty, Facts, Panel, RecordTable } from "../../ui/page";
import { ConfigStatusTag } from "../admin/ConfigurationsPage";
import { MATCHING, VersionActions } from "./shared";

export function DataSourcesPage() {
  const workspace = useWorkspace();
  const sources = useConfigs("data-sources");
  const crumbs = [MATCHING, { label: t("nav.dataSources") }];
  if (!workspace.can("config.read")) {
    return <PageHeader title={t("matching.sources.title")} subtitle={t("configs.notAllowed")} crumbs={crumbs} />;
  }
  return (
    <>
      <PageHeader
        title={t("matching.sources.title")}
        subtitle={t("matching.sources.intro")}
        crumbs={crumbs}
        actions={
          workspace.can("config.author", "GLOBAL") && (
            <Button leftSection={<Add size={16} />} component={Link} to="/matching/data-sources/new">
              {t("matching.sources.new")}
            </Button>
          )
        }
      />
      {sources.isPending ? (
        <Loading />
      ) : sources.isError ? (
        <ProblemNotice error={sources.error} />
      ) : sources.data.items.length === 0 ? (
        <Empty>{t("matching.sources.empty")}</Empty>
      ) : (
        <Paper withBorder radius="md">
          <RecordTable<ConfigVersionSummary>
            label={t("matching.sources.title")}
            rows={sources.data.items}
            rowKey={(row) => row.config_id}
            columns={[
              {
                key: "id",
                header: t("matching.col.name"),
                cell: (row) => (
                  <Anchor component={Link} to={`/matching/data-sources/${row.config_id}`} className="column-name">
                    {row.config_id}
                  </Anchor>
                ),
              },
              {
                key: "version",
                header: t("matching.col.version"),
                cell: (row) => (
                  <Group gap="xs" wrap="nowrap">
                    <ConfigStatusTag status={row.status} />
                    <Text size="sm">{t("matching.sets.version", { version: row.version })}</Text>
                  </Group>
                ),
              },
              { key: "from", header: t("matching.col.effective"), cell: (row) => formatDate(row.effective_from) },
            ]}
          />
        </Paper>
      )}
    </>
  );
}

export function DataSourcePage() {
  const { configId = "" } = useParams();
  const workspace = useWorkspace();
  const versions = useConfigVersions("data-sources", configId);
  const items = versions.data?.items ?? [];
  const shown = items.find((v) => v.status === "active") ?? items.at(-1);
  const version = useConfigVersion("data-sources", configId, shown?.version);
  const crumbs = [MATCHING, { label: t("nav.dataSources"), to: "/matching/data-sources" }, { label: configId }];
  if (versions.isPending || (shown !== undefined && version.isPending)) return <Loading />;
  if (versions.isError) return <ProblemNotice error={versions.error} />;
  if (version.isError) return <ProblemNotice error={version.error} />;
  if (shown === undefined || version.data === undefined) {
    return <PageHeader title={configId} subtitle={t("matching.set.missing")} crumbs={crumbs} />;
  }
  const spec = asDataSource(version.data.spec);
  const latest = items.at(-1);
  return (
    <>
      <PageHeader
        title={configId}
        subtitle={spec.description || t("matching.source.subtitle", { version: shown.version })}
        crumbs={crumbs}
        status={<ConfigStatusTag status={shown.status} />}
        actions={
          <>
            <VersionActions resource="data-sources" configId={configId} latest={latest} />
            {workspace.can("config.read") && (
              <Button variant="default" component={Link} to={`/admin/configurations/data-sources/${configId}`}>
                {t("matching.set.versions")}
              </Button>
            )}
          </>
        }
      />
      {latest !== undefined && latest.version !== shown.version && (
        <Alert color="blue" mb="lg">
          {t("matching.set.inProgress", { version: latest.version, status: t(`config.status.${latest.status}`) })}
        </Alert>
      )}
      <Stack gap="lg">
        <Panel title={t("matching.source.reads")}>
          <Facts
            items={[
              { label: t("matching.source.table"), value: <span className="column-name">{spec.landing_table}</span> },
              { label: t("matching.source.identity"), value: <span className="column-name">{spec.identity_key.join(", ")}</span> },
              {
                label: t("matching.source.filter"),
                value: spec.filter ? <code className="digest">{printExpr(spec.filter)}</code> : t("matching.source.everyRow"),
              },
              { label: t("matching.source.sign"), value: t(`matching.sign.${spec.sign === "negate" ? "negate" : "as_is"}`) },
              {
                label: t("matching.source.incremental"),
                value:
                  spec.incremental.mode === "column"
                    ? t("matching.source.byColumn", {
                        column: spec.incremental.column ?? "",
                        days: spec.incremental.lookback_days,
                      })
                    : t("matching.source.byChanges"),
              },
            ]}
          />
        </Panel>
        <Panel title={t("matching.source.mapping")}>
          <Table striped verticalSpacing="xs" aria-label={t("matching.source.mapping")}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th scope="col">{t("matching.source.field")}</Table.Th>
                <Table.Th scope="col">{t("matching.source.from")}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {Object.entries(spec.mapping).map(([field, expr]) => (
                <Table.Tr key={field}>
                  <Table.Td className="column-name">{field}</Table.Td>
                  <Table.Td>
                    <code className="digest">{printExpr(expr)}</code>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Panel>
      </Stack>
    </>
  );
}
