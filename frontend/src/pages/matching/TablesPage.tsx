// Registered tables (Stage 15e-2): tables already in Databricks that data sources may read. A platform administrator
// registers one by its three-part name, and the app reads its columns from the workspace: only a Delta table the app
// may read, outside the install's own catalog. Anyone who reads configuration sees the list and, table by table, its
// columns and which of them the matching rules read. An administrator reads a table's columns again after it changed,
// or removes one that no data source still names.

import { Badge, Button, Group, Paper, Stack, Text, TextInput } from "@mantine/core";
import { useState } from "react";

import { newId } from "../../api/ids";
import {
  useMatchingTable,
  useMatchingTables,
  useRefreshMatchingTable,
  useRegisterMatchingTable,
  useRemoveMatchingTable,
} from "../../api/queries";
import type { MatchingTableColumn, MatchingTableSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { isTableName, readableCount } from "../../matching/tables";
import { Add, Renew, TrashCan, View } from "../../ui/icons";
import { ConfirmDialog, Empty, Notice, Panel, RecordTable } from "../../ui/page";
import { MATCHING } from "./shared";

const MONO = { input: { fontFamily: "var(--mantine-font-family-monospace)" } }; // the name, not its label

export function TablesPage() {
  const workspace = useWorkspace();
  const reads = workspace.can("config.read");
  const administers = workspace.can("matching.tables", "GLOBAL");
  const tables = useMatchingTables(reads);
  const refreshing = useRefreshMatchingTable();
  const removal = useRemoveMatchingTable();
  const [shown, setShown] = useState<string>();
  const [removing, setRemoving] = useState<MatchingTableSummary>();
  const [done, setDone] = useState<string>();
  const crumbs = [MATCHING, { label: t("nav.matchingTables") }];
  if (!reads) return <PageHeader title={t("matching.tables.title")} subtitle={t("configs.notAllowed")} crumbs={crumbs} />;

  const refresh = (table: MatchingTableSummary) => {
    refreshing.mutate(table, {
      onSuccess: (found) => {
        setDone(t("matching.tables.refreshed", { table: found.table_name, count: found.column_count }));
        setShown(found.table_name);
      },
    });
  };
  const remove = (table: MatchingTableSummary) => {
    removal.mutate(table, {
      onSuccess: () => {
        setDone(t("matching.tables.removed", { table: table.table_name }));
        if (shown === table.table_name) setShown(undefined);
      },
      onSettled: () => {
        setRemoving(undefined);
      },
    });
  };

  return (
    <>
      <PageHeader title={t("matching.tables.title")} subtitle={t("matching.tables.intro")} crumbs={crumbs} />
      <Stack gap="lg">
        {done !== undefined && (
          <Notice
            onClose={() => {
              setDone(undefined);
            }}
          >
            {done}
          </Notice>
        )}
        {administers && (
          <Register
            onRegistered={(name, count) => {
              setDone(t("matching.tables.registered", { table: name, count }));
              setShown(name);
            }}
          />
        )}
        {refreshing.isError && <ProblemNotice error={refreshing.error} />}
        {removal.isError && <ProblemNotice error={removal.error} />}
        {tables.isPending ? (
          <Loading />
        ) : tables.isError ? (
          <ProblemNotice error={tables.error} onRetry={() => void tables.refetch()} />
        ) : tables.data.items.length === 0 ? (
          <Empty>{t(administers ? "matching.tables.emptyAdmin" : "matching.tables.empty")}</Empty>
        ) : (
          <Paper withBorder radius="md">
            <RecordTable<MatchingTableSummary>
              label={t("matching.tables.title")}
              rows={tables.data.items}
              rowKey={(row) => row.table_name}
              columns={[
                {
                  key: "name",
                  header: t("matching.tables.col.name"),
                  cell: (row) => <span className="column-name">{row.table_name}</span>,
                },
                {
                  key: "columns",
                  header: t("matching.tables.col.columns"),
                  numeric: true,
                  cell: (row) => row.column_count,
                },
                {
                  key: "registered",
                  header: t("matching.tables.col.registered"),
                  cell: (row) => <Who by={row.registered_by} at={row.registered_at} />,
                },
                {
                  key: "refreshed",
                  header: t("matching.tables.col.refreshed"),
                  cell: (row) =>
                    row.refreshed_by === null || row.refreshed_at === null ? (
                      <Text size="sm" c="dimmed">
                        {t("matching.tables.never")}
                      </Text>
                    ) : (
                      <Who by={row.refreshed_by} at={row.refreshed_at} />
                    ),
                },
                {
                  key: "actions",
                  header: t("matching.tables.col.actions"),
                  cell: (row) => (
                    <Group gap="xs" wrap="nowrap">
                      <Button
                        size="xs"
                        variant="default"
                        leftSection={<View size={14} />}
                        aria-pressed={shown === row.table_name}
                        aria-label={t("matching.tables.showColumnsOf", { table: row.table_name })}
                        onClick={() => {
                          setShown(shown === row.table_name ? undefined : row.table_name);
                        }}
                      >
                        {t("matching.tables.showColumns")}
                      </Button>
                      {administers && (
                        <>
                          <Button
                            size="xs"
                            variant="default"
                            leftSection={<Renew size={14} />}
                            aria-label={t("matching.tables.refreshOf", { table: row.table_name })}
                            loading={refreshing.isPending && refreshing.variables.table_name === row.table_name}
                            onClick={() => {
                              refresh(row);
                            }}
                          >
                            {t("matching.tables.refresh")}
                          </Button>
                          <Button
                            size="xs"
                            variant="default"
                            color="red"
                            leftSection={<TrashCan size={14} />}
                            aria-label={t("matching.tables.removeOf", { table: row.table_name })}
                            onClick={() => {
                              setRemoving(row);
                            }}
                          >
                            {t("matching.tables.remove")}
                          </Button>
                        </>
                      )}
                    </Group>
                  ),
                },
              ]}
            />
          </Paper>
        )}
        {shown !== undefined && <Columns tableName={shown} />}
      </Stack>
      <ConfirmDialog
        opened={removing !== undefined}
        title={t("matching.tables.removeTitle", { table: removing?.table_name ?? "" })}
        confirmLabel={t("matching.tables.remove")}
        busy={removal.isPending}
        onConfirm={() => {
          if (removing !== undefined) remove(removing);
        }}
        onClose={() => {
          setRemoving(undefined);
        }}
      >
        {t("matching.tables.removeBody")}
      </ConfirmDialog>
    </>
  );
}

function Who({ by, at }: { by: string; at: string }) {
  return (
    <Stack gap={0}>
      <Text size="sm">
        <PersonName id={by} />
      </Text>
      <Text size="xs" c="dimmed">
        {formatDateTime(at)}
      </Text>
    </Stack>
  );
}

/** Register a table by its name. The key is made with the name, so sending the same name twice registers it once. */
function Register({ onRegistered }: { onRegistered: (name: string, count: number) => void }) {
  const register = useRegisterMatchingTable();
  const [name, setName] = useState("");
  const [key, setKey] = useState(newId);
  const wanted = name.trim();
  const malformed = wanted !== "" && !isTableName(wanted);
  const send = () => {
    register.mutate(
      { tableName: wanted, key },
      {
        onSuccess: (table) => {
          onRegistered(table.table_name, table.column_count);
          setName("");
          setKey(newId());
        },
      },
    );
  };
  return (
    <Panel title={t("matching.tables.register")}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (wanted !== "" && !malformed) send();
        }}
      >
        <Stack gap="sm">
          <Group align="flex-end" gap="sm" wrap="wrap">
            <TextInput
              label={t("matching.tables.name")}
              description={t("matching.tables.nameHelp")}
              placeholder="finance.bank.statement_lines"
              value={name}
              onChange={(event) => {
                setName(event.currentTarget.value);
                setKey(newId()); // another name is another request
                register.reset();
              }}
              error={malformed ? t("matching.tables.malformed") : undefined}
              styles={MONO}
              autoComplete="off"
              spellCheck={false}
              w={420}
            />
            <Button type="submit" leftSection={<Add size={16} />} loading={register.isPending} disabled={wanted === "" || malformed}>
              {t("matching.tables.registerButton")}
            </Button>
          </Group>
          <Text size="sm" c="dimmed">
            {t("matching.tables.grants")}
          </Text>
          {register.isError && <ProblemNotice error={register.error} />}
        </Stack>
      </form>
    </Panel>
  );
}

/** One table's columns as the workspace gave them, and which the rules read. */
function Columns({ tableName }: { tableName: string }) {
  const table = useMatchingTable(tableName);
  return (
    <Panel title={t("matching.tables.columnsOf", { table: tableName })}>
      {table.isPending ? (
        <Loading />
      ) : table.isError ? (
        <ProblemNotice error={table.error} onRetry={() => void table.refetch()} />
      ) : (
        <Stack gap="sm">
          <Text size="sm">
            {t("matching.tables.readable", { readable: readableCount(table.data), count: table.data.columns.length })}
          </Text>
          <RecordTable<MatchingTableColumn>
            label={t("matching.tables.columnsOf", { table: tableName })}
            rows={table.data.columns}
            rowKey={(row) => row.name}
            columns={[
              { key: "name", header: t("matching.tables.col.column"), cell: (row) => <span className="column-name">{row.name}</span> },
              { key: "type", header: t("matching.tables.col.type"), cell: (row) => <code className="digest">{row.type}</code> },
              {
                key: "nullable",
                header: t("matching.tables.col.nullable"),
                cell: (row) => t(row.nullable ? "matching.uploads.yes" : "matching.uploads.no"),
              },
              {
                key: "rules",
                header: t("matching.tables.col.rules"),
                cell: (row) =>
                  row.dsl_type ? (
                    <Badge variant="light" color="teal">
                      {row.dsl_type}
                    </Badge>
                  ) : (
                    <Text size="sm" c="dimmed">
                      {t("matching.tables.notRead")}
                    </Text>
                  ),
              },
            ]}
          />
        </Stack>
      )}
    </Panel>
  );
}
