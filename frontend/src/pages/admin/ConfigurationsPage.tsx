// Configurations (Stage 9c; Closewise's design since Stage 14): every kind the platform configures, and a kind's
// configurations with their latest versions. Each change goes through maker-checker: a draft, submitted, approved by
// someone else, then activated.

import { Add } from "../../ui/icons";
import { Anchor, Badge, Button, Group, Paper, Select, Stack } from "@mantine/core";
import { Link, useNavigate, useSearchParams } from "react-router";

import { useConfigs } from "../../api/queries";
import type { ConfigStatus, ConfigVersionSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, RecordTable, type Crumb } from "../../ui/page";
import { KINDS, kindOf, newPath, type Kind } from "./kinds";

const CRUMBS: Crumb[] = [{ label: t("nav.admin") }, { label: t("configs.title") }];

// The theme's colours (Stage 14): active reads as done, submitted and approved as waiting on someone.
export const STATUS_TAG: Record<ConfigStatus, string> = {
  draft: "gray",
  submitted: "blue",
  approved: "cyan",
  active: "teal",
  retired: "dark",
};

export function ConfigStatusTag({ status }: { status: ConfigStatus }) {
  return (
    <Badge color={STATUS_TAG[status]} variant="light" radius="sm" tt="none">
      {t(`config.status.${status}`)}
    </Badge>
  );
}

export function ConfigurationsPage() {
  const workspace = useWorkspace();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const kind = kindOf(params.get("kind") ?? undefined) ?? KINDS[0];
  if (!workspace.can("config.read") || kind === undefined) {
    return <PageHeader title={t("configs.title")} subtitle={t("configs.notAllowed")} crumbs={CRUMBS} />;
  }
  const authorsGlobally = workspace.can("config.author", "GLOBAL");
  return (
    <>
      <PageHeader
        title={t("configs.title")}
        subtitle={t("configs.intro")}
        crumbs={CRUMBS}
        actions={
          <Group gap="sm">
            <Button variant="default" component={Link} to="/admin/configurations/move">
              {t("transfer.link")}
            </Button>
            {(kind.entityScoped ? workspace.can("config.author") : authorsGlobally) && (
              <Button
                leftSection={<Add size={16} />}
                onClick={() => {
                  void navigate(newPath(kind));
                }}
              >
                {t("configs.new")}
              </Button>
            )}
          </Group>
        }
      />
      <Stack gap="lg">
        <Paper withBorder radius="md" p="md" component="section" aria-label={t("journals.filters")}>
          <Select
            id="config-kind"
            label={t("configs.kind")}
            w={320}
            allowDeselect={false}
            searchable
            data={KINDS.map((k) => ({ value: k.resource, label: t(k.label) }))}
            value={kind.resource}
            onChange={(value) => {
              if (value !== null) setParams({ kind: value }, { replace: true });
            }}
          />
        </Paper>
        <KindTable kind={kind} />
      </Stack>
    </>
  );
}

function waiting(v: ConfigVersionSummary): boolean {
  return v.allowed_actions.some((a) => a === "approve" || a === "activate");
}

function KindTable({ kind }: { kind: Kind }) {
  const configs = useConfigs(kind.resource);
  if (configs.isPending) return <Loading />;
  if (configs.isError) return <ProblemNotice error={configs.error} onRetry={() => void configs.refetch()} />;
  const items = configs.data.items;
  if (items.length === 0) {
    return (
      <Paper withBorder radius="md" p="xl">
        <Empty>{t("configs.none", { kind: t(kind.label) })}</Empty>
      </Paper>
    );
  }
  return (
    <Paper withBorder radius="md" p="md" shadow="xs">
      <RecordTable
        label={t(kind.label)}
        rows={items}
        rowKey={(v) => v.config_id}
        columns={[
          {
            key: "id",
            header: t("configs.col.id"),
            cell: (v) => (
              <Group gap={6} wrap="nowrap">
                <Anchor component={Link} to={`/admin/configurations/${kind.resource}/${encodeURIComponent(v.config_id)}`} size="sm">
                  <code className="column-name">{v.config_id}</code>
                </Anchor>
                {waiting(v) && (
                  <Badge color="violet" variant="light" radius="sm" tt="none" size="sm">
                    {t("configs.yourTurn")}
                  </Badge>
                )}
              </Group>
            ),
          },
          { key: "version", header: t("configs.col.version"), numeric: true, cell: (v) => v.version },
          { key: "status", header: t("configs.col.status"), cell: (v) => <ConfigStatusTag status={v.status} /> },
          ...(kind.entityScoped
            ? [{ key: "entities", header: t("configs.col.entities"), cell: (v: ConfigVersionSummary) => v.entity_ids.join(", ") }]
            : []),
          { key: "effective", header: t("configs.col.effective"), cell: (v) => formatDate(v.effective_from) },
          { key: "by", header: t("configs.col.changedBy"), cell: (v) => <PersonName id={v.authors.at(-1) ?? v.created_by} /> },
          { key: "at", header: t("configs.col.changed"), cell: (v) => formatDateTime(v.created_at) },
        ]}
      />
    </Paper>
  );
}
