// The journaling definitions (Stage 16e-3, ADR-0044): what decides most of the subledger, in one place. The automated
// journal definitions, the event types they journal, and the account mappings their lines look accounts up in, each
// with its latest live version and status, what it uses and what uses it, and links to its page and builder. They
// are configurations: built on screen, and changed through maker-checker on Administration's pages.

import { Anchor, Badge, Button, Group, Paper, Tabs, Text } from "@mantine/core";
import { Link } from "react-router";

import { useJournalingSetup } from "../../api/queries";
import type { JournalingSetup, SetupDefinition, SetupEventType, SetupMapping } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import { Add } from "../../ui/icons";
import { Empty, RecordTable, type Crumb } from "../../ui/page";
import { ConfigStatusTag } from "../admin/ConfigurationsPage";

const CRUMBS: Crumb[] = [{ label: t("nav.module.journals") }, { label: t("definitions.title") }];

const pageOf = (resource: string, id: string): string => `/admin/configurations/${resource}/${encodeURIComponent(id)}`;

/** How many definitions name each event type and each mapping: what uses it. */
export function usedBy(setup: JournalingSetup): { eventTypes: Map<string, number>; mappings: Map<string, number> } {
  const eventTypes = new Map<string, number>();
  const mappings = new Map<string, number>();
  for (const d of setup.definitions) {
    for (const code of d.event_types) eventTypes.set(code, (eventTypes.get(code) ?? 0) + 1);
    for (const id of d.mappings) mappings.set(id, (mappings.get(id) ?? 0) + 1);
  }
  return { eventTypes, mappings };
}

function Codes({ values }: { values: string[] }) {
  return (
    <Group gap={4}>
      {values.map((v) => (
        <Badge key={v} variant="outline" color="gray" radius="sm" tt="none" className="column-name">
          {v}
        </Badge>
      ))}
    </Group>
  );
}

/** Says so when a kind has more than the page reads. */
function Bounded({ shown, total }: { shown: number; total: number }) {
  if (total <= shown) return null;
  return (
    <Text size="sm" c="dimmed" mb="xs">
      {t("definitions.firstOf", { shown, total })}
    </Text>
  );
}

export function DefinitionsPage() {
  const workspace = useWorkspace();
  const setup = useJournalingSetup();
  const authors = workspace.can("config.author", "GLOBAL");
  const header = (
    <PageHeader
      title={t("definitions.title")}
      subtitle={t("definitions.intro")}
      crumbs={CRUMBS}
      actions={
        authors && (
          <Group gap="sm">
            <Button leftSection={<Add size={16} />} component={Link} to="/admin/configurations/auto-journal-definitions/new">
              {t("definitions.newDefinition")}
            </Button>
            <Button variant="default" component={Link} to="/admin/configurations/event-types/new">
              {t("definitions.newEventType")}
            </Button>
            <Button variant="default" component={Link} to="/admin/configurations/account-mappings/new">
              {t("definitions.newMapping")}
            </Button>
          </Group>
        )
      }
    />
  );
  if (!workspace.can("config.read")) {
    return <PageHeader title={t("definitions.title")} subtitle={t("configs.notAllowed")} crumbs={CRUMBS} />;
  }
  if (setup.isPending) return <>{header}<Loading /></>;
  if (setup.isError) {
    return (
      <>
        {header}
        <ProblemNotice error={setup.error} onRetry={() => void setup.refetch()} />
      </>
    );
  }
  const data = setup.data;
  const used = usedBy(data);
  return (
    <>
      {header}
      <Tabs defaultValue="definitions" keepMounted={false}>
        <Tabs.List mb="md" aria-label={t("definitions.title")}>
          <Tabs.Tab value="definitions">{t("definitions.tab.definitions", { count: data.definitions_total })}</Tabs.Tab>
          <Tabs.Tab value="event-types">{t("definitions.tab.eventTypes", { count: data.event_types_total })}</Tabs.Tab>
          <Tabs.Tab value="mappings">{t("definitions.tab.mappings", { count: data.mappings_total })}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="definitions">
          <Bounded shown={data.definitions.length} total={data.definitions_total} />
          <Paper withBorder radius="md">
            {data.definitions.length === 0 ? (
              <Empty>{t("definitions.noDefinitions")}</Empty>
            ) : (
              <RecordTable<SetupDefinition>
                label={t("definitions.definitions")}
                rows={data.definitions}
                rowKey={(d) => d.definition_id}
                columns={[
                  {
                    key: "name",
                    header: t("definitions.col.definition"),
                    cell: (d) => (
                      <Anchor component={Link} to={pageOf("auto-journal-definitions", d.definition_id)}>
                        {d.name}
                      </Anchor>
                    ),
                  },
                  { key: "id", header: t("definitions.col.id"), cell: (d) => <span className="column-name">{d.definition_id}</span> },
                  { key: "events", header: t("definitions.col.eventTypes"), cell: (d) => <Codes values={d.event_types} /> },
                  { key: "lines", header: t("definitions.col.lines"), numeric: true, cell: (d) => d.lines },
                  { key: "mappings", header: t("definitions.col.mappings"), cell: (d) => <Codes values={d.mappings} /> },
                  { key: "version", header: t("configs.col.version"), numeric: true, cell: (d) => d.version },
                  { key: "status", header: t("configs.col.status"), cell: (d) => <ConfigStatusTag status={d.status} /> },
                ]}
              />
            )}
          </Paper>
        </Tabs.Panel>
        <Tabs.Panel value="event-types">
          <Bounded shown={data.event_types.length} total={data.event_types_total} />
          <Paper withBorder radius="md">
            {data.event_types.length === 0 ? (
              <Empty>{t("definitions.noEventTypes")}</Empty>
            ) : (
              <RecordTable<SetupEventType>
                label={t("definitions.eventTypes")}
                rows={data.event_types}
                rowKey={(e) => e.type_id}
                columns={[
                  {
                    key: "code",
                    header: t("definitions.col.code"),
                    cell: (e) => (
                      <Anchor component={Link} to={pageOf("event-types", e.type_id)} className="column-name">
                        {e.event_type}
                      </Anchor>
                    ),
                  },
                  { key: "description", header: t("definitions.col.description"), cell: (e) => e.description },
                  { key: "reads", header: t("definitions.col.reads"), cell: (e) => <Codes values={[...new Set(e.sources.map((s) => s.landing_table))]} /> },
                  { key: "used", header: t("definitions.col.usedBy"), numeric: true, cell: (e) => used.eventTypes.get(e.event_type) ?? 0 },
                  { key: "version", header: t("configs.col.version"), numeric: true, cell: (e) => e.version },
                  { key: "status", header: t("configs.col.status"), cell: (e) => <ConfigStatusTag status={e.status} /> },
                ]}
              />
            )}
          </Paper>
        </Tabs.Panel>
        <Tabs.Panel value="mappings">
          <Bounded shown={data.mappings.length} total={data.mappings_total} />
          <Paper withBorder radius="md">
            {data.mappings.length === 0 ? (
              <Empty>{t("definitions.noMappings")}</Empty>
            ) : (
              <RecordTable<SetupMapping>
                label={t("definitions.mappings")}
                rows={data.mappings}
                rowKey={(m) => m.mapping_id}
                columns={[
                  {
                    key: "id",
                    header: t("definitions.col.mapping"),
                    cell: (m) => (
                      <Anchor component={Link} to={pageOf("account-mappings", m.mapping_id)} className="column-name">
                        {m.mapping_id}
                      </Anchor>
                    ),
                  },
                  { key: "description", header: t("definitions.col.description"), cell: (m) => m.description },
                  { key: "keys", header: t("definitions.col.keys"), cell: (m) => m.keys.join(", ") },
                  { key: "rows", header: t("definitions.col.rows"), numeric: true, cell: (m) => m.rows },
                  { key: "default", header: t("definitions.col.default"), cell: (m) => m.default_account ?? "" },
                  { key: "used", header: t("definitions.col.usedBy"), numeric: true, cell: (m) => used.mappings.get(m.mapping_id) ?? 0 },
                  { key: "version", header: t("configs.col.version"), numeric: true, cell: (m) => m.version },
                  { key: "status", header: t("configs.col.status"), cell: (m) => <ConfigStatusTag status={m.status} /> },
                ]}
              />
            )}
          </Paper>
        </Tabs.Panel>
      </Tabs>
    </>
  );
}
