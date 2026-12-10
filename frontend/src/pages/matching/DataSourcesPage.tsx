// Data sources (Stage 15c): how each landing table becomes matching items. The list shows every source and its
// latest version; a source's page shows the version that runs: its table, the columns that identify a row, each
// canonical field's mapping in words, its filter, sign and incremental reads. An upload source (Stage 15e-1) shows
// its file layout instead of a table, and the files uploaded to it in the working entity: a match preparer uploads
// one there, and sees each one's rows accepted and rejected (the rejects as CSV) and whether its rows have landed.

import { Alert, Anchor, Badge, Button, Group, List, Paper, Stack, Table, Text } from "@mantine/core";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { uploadRejectsUrl } from "../../api/endpoints";
import { newId } from "../../api/ids";
import { isApiError, type Problem } from "../../api/problem";
import { useConfigs, useConfigVersion, useConfigVersions, useMatchingUploads, useUploadToDataSource } from "../../api/queries";
import type { ConfigVersionSummary, MatchingUpload, MatchingUploadStatus } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { printExpr } from "../../matching/expr";
import { asDataSource, type DataSourceSpec } from "../../matching/spec";
import { Add, Download } from "../../ui/icons";
import { Empty, Facts, FilePicker, Panel, RecordTable } from "../../ui/page";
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
              spec.kind === "upload"
                ? { label: t("matching.sourceBuilder.kind"), value: t("matching.sourceBuilder.kindUpload") }
                : { label: t("matching.source.table"), value: <span className="column-name">{spec.landing_table}</span> },
              { label: t("matching.source.identity"), value: <span className="column-name">{spec.identity_key.join(", ")}</span> },
              {
                label: t("matching.source.filter"),
                value: spec.filter ? <code className="digest">{printExpr(spec.filter)}</code> : t("matching.source.everyRow"),
              },
              { label: t("matching.source.sign"), value: t(`matching.sign.${spec.sign === "negate" ? "negate" : "as_is"}`) },
              ...(spec.kind === "upload"
                ? []
                : [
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
                  ]),
            ]}
          />
        </Panel>
        {spec.kind === "upload" && <Layout spec={spec} />}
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
        {spec.kind === "upload" &&
          (shown.status !== "active" ? (
            <Panel title={t("matching.uploads.title")}>
              <Empty>{t("matching.uploads.notActive")}</Empty>
            </Panel>
          ) : workspace.entity === undefined ? (
            <Panel title={t("matching.uploads.title")}>
              <Empty>{t("context.pickEntity")}</Empty>
            </Panel>
          ) : (
            <Uploads key={workspace.entity} sourceId={configId} entity={workspace.entity} />
          ))}
      </Stack>
    </>
  );
}

/** An upload source's file layout: each column's header in the file, its name, its type, and whether it's required. */
function Layout({ spec }: { spec: DataSourceSpec }) {
  const columns = spec.file_columns ?? [];
  return (
    <Panel title={t("matching.sourceBuilder.layout")}>
      <Table striped verticalSpacing="xs" aria-label={t("matching.sourceBuilder.layout")}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th scope="col">{t("matching.sourceBuilder.header")}</Table.Th>
            <Table.Th scope="col">{t("matching.sourceBuilder.columnName")}</Table.Th>
            <Table.Th scope="col">{t("matching.sourceBuilder.columnType")}</Table.Th>
            <Table.Th scope="col">{t("matching.sourceBuilder.columnRequired")}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {columns.map((c) => (
            <Table.Tr key={c.name}>
              <Table.Td>{c.header}</Table.Td>
              <Table.Td className="column-name">{c.name}</Table.Td>
              <Table.Td>{t(`matching.sourceBuilder.type.${c.type}`)}</Table.Td>
              <Table.Td>{c.required ? t("matching.uploads.yes") : t("matching.uploads.no")}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Panel>
  );
}

const UPLOAD_MAX_BYTES = 10 * 1024 * 1024;

const STATUS_COLOR: Record<MatchingUploadStatus, string> = {
  received: "gray",
  ingesting: "blue",
  ingested: "teal",
  refused: "red",
  failed: "red",
};

function refusedFile(error: unknown): Problem | undefined {
  return isApiError(error) && error.status === 422 ? error.problem : undefined;
}

/** The files uploaded to the source in an entity, and, for a match preparer of the entity, a file to upload. */
function Uploads({ sourceId, entity }: { sourceId: string; entity: string }) {
  const workspace = useWorkspace();
  const pager = usePager({ sourceId, entity });
  const mayRead = workspace.can("matching.read", entity);
  const list = useMatchingUploads(mayRead ? entity : undefined, sourceId, pager.cursor);
  const uploading = useUploadToDataSource(sourceId, entity);
  const [chosen, setChosen] = useState<{ file: File; key: string } | null>(null);
  const [tooBig, setTooBig] = useState(false);
  const mayUpload = workspace.can("matching.upload", entity);
  const refused = refusedFile(uploading.error);
  const title = t("matching.uploads.titleIn", { entity });
  return (
    <Panel title={title}>
      <Stack gap="sm">
        {mayUpload && (
          <Stack gap="xs">
            <Group gap="sm">
              <FilePicker
                id="upload-file"
                label={t("matching.uploads.choose")}
                accept=".csv,.xlsx"
                disabled={uploading.isPending}
                onFile={(file) => {
                  if (file === undefined) return;
                  uploading.reset();
                  setTooBig(file.size > UPLOAD_MAX_BYTES);
                  setChosen(file.size > UPLOAD_MAX_BYTES ? null : { file, key: newId() });
                }}
              />
              <Button
                disabled={chosen === null || uploading.isPending}
                loading={uploading.isPending}
                onClick={() => {
                  if (chosen === null) return;
                  uploading.mutate(chosen, {
                    onSuccess: () => {
                      setChosen(null);
                    },
                  });
                }}
              >
                {t("matching.uploads.upload")}
              </Button>
            </Group>
            <Text size="sm" c="dimmed" aria-live="polite">
              {chosen === null
                ? t("matching.uploads.chooseHelp")
                : t("matching.uploads.chosen", { name: chosen.file.name, size: Math.max(1, Math.ceil(chosen.file.size / 1024)) })}
            </Text>
            {tooBig && (
              <Alert color="red" variant="light">
                {t("matching.uploads.tooBig")}
              </Alert>
            )}
            {uploading.isSuccess && (
              <Alert color="teal" variant="light">
                {t("matching.uploads.received", {
                  name: uploading.data.file_name,
                  accepted: uploading.data.rows_accepted,
                  rejected: uploading.data.rows_rejected,
                })}
              </Alert>
            )}
            {refused !== undefined ? (
              <Alert color="red" variant="light" title={t("matching.uploads.refused")}>
                <Stack gap="xs">
                  <Text size="sm">{refused.detail}</Text>
                  {(refused.issues ?? []).some((issue) => issue.path.startsWith("/line/")) && (
                    <List size="sm" spacing={2}>
                      {(refused.issues ?? []).map((issue) => (
                        <List.Item key={issue.path}>
                          {t("matching.uploads.lineIssue", { line: issue.path.slice("/line/".length), problem: issue.message })}
                        </List.Item>
                      ))}
                    </List>
                  )}
                </Stack>
              </Alert>
            ) : (
              uploading.isError && <ProblemNotice error={uploading.error} />
            )}
          </Stack>
        )}
        {!mayRead ? (
          <Empty>{t("matching.uploads.notAllowed", { entity })}</Empty>
        ) : list.isPending ? (
          <Loading />
        ) : list.isError ? (
          <ProblemNotice error={list.error} onRetry={() => void list.refetch()} />
        ) : list.data.items.length === 0 ? (
          <Empty>{t("matching.uploads.empty")}</Empty>
        ) : (
          <>
            <RecordTable<MatchingUpload>
              label={title}
              rows={list.data.items}
              rowKey={(u) => u.upload_id}
              columns={[
                { key: "file", header: t("matching.uploads.col.file"), cell: (u) => u.file_name },
                {
                  key: "uploaded",
                  header: t("matching.uploads.col.uploaded"),
                  cell: (u) => (
                    <Stack gap={0}>
                      <Text size="sm">{formatDateTime(u.uploaded_at)}</Text>
                      <Text size="xs" c="dimmed">
                        <PersonName id={u.uploaded_by} />
                      </Text>
                    </Stack>
                  ),
                },
                { key: "accepted", header: t("matching.uploads.col.accepted"), numeric: true, cell: (u) => u.rows_accepted },
                {
                  key: "rejected",
                  header: t("matching.uploads.col.rejected"),
                  numeric: true,
                  cell: (u) =>
                    u.rows_rejected === 0 ? (
                      "0"
                    ) : (
                      <Anchor href={uploadRejectsUrl(u.upload_id)} download size="sm" fw={600}>
                        <Group gap={4} wrap="nowrap" component="span" justify="flex-end">
                          <Download size={14} />
                          {t("matching.uploads.rejects", { count: u.rows_rejected })}
                        </Group>
                      </Anchor>
                    ),
                },
                {
                  key: "status",
                  header: t("matching.uploads.col.status"),
                  cell: (u) => (
                    <Stack gap={2}>
                      <Badge color={STATUS_COLOR[u.status]} variant="light" radius="sm" tt="none">
                        {t(`matching.uploads.status.${u.status}`)}
                      </Badge>
                      {u.reason !== null && (
                        <Text size="xs" c="dimmed">
                          {u.reason}
                        </Text>
                      )}
                    </Stack>
                  ),
                },
              ]}
            />
            <Pager pager={pager} nextCursor={list.data.next_cursor} busy={list.isFetching} label={title} />
          </>
        )}
      </Stack>
    </Panel>
  );
}
