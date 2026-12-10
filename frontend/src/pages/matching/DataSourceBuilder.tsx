// The data source builder (Stage 15c): how one landing table becomes matching items, built on screen. It names the
// table, the columns that identify a row, each canonical field's mapping from the table's columns, the rows kept, the
// sign and how new rows are found. The landing tables and their columns come from the catalog, as do the canonical
// fields; the server checks every mapping against both when it saves the draft. Stage 15e-1: a data source may read
// files people upload instead, whose layout (each column's header, name, type, and whether it is required) the
// builder lays out; its expressions read those columns and the upload's entity. Stage 15e-2: it may read a table
// registered from Databricks instead, offered beside the landing tables; that table's columns are read as it is picked.

import {
  ActionIcon,
  Badge,
  Button,
  Checkbox,
  Code,
  Group,
  Loader,
  MultiSelect,
  NumberInput,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Textarea,
  TextInput,
} from "@mantine/core";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";

import { newId } from "../../api/ids";
import {
  useConfigChanges,
  useConfigVersion,
  useFetchMatchingTable,
  useMatchingCatalog,
  useMatchingTable,
  useMatchingTables,
} from "../../api/queries";
import type { CatalogTable, ConfigVersion, MatchingCatalog } from "../../api/types";
import { Loading, ProblemNotice } from "../../components/common";
import { t, type MessageKey } from "../../i18n/i18n";
import { slugProblem } from "../../matching/builder";
import { ExprInput } from "../../matching/ExprInput";
import type { Expr } from "../../matching/expr";
import { asDataSource, type DataSourceSpec, type FileColumnSpec } from "../../matching/spec";
import { asCatalogTable, isRegistered } from "../../matching/tables";
import { layoutProblems, nameFor, readable, uploadTable, withColumns, withKind } from "../../matching/uploads";
import { Add, TrashCan } from "../../ui/icons";
import { Panel } from "../../ui/page";
import { BuilderFrame, useUnreadable, type Validity } from "./BuilderFrame";
import { MATCHING } from "./shared";

const today = (): string => new Date().toISOString().slice(0, 10);
const MONO = { input: { fontFamily: "var(--mantine-font-family-monospace)" } };

/** A mapping that takes each canonical field from the landing column of the same name, where there is one. */
export function sameNames(table: CatalogTable | undefined, catalog: MatchingCatalog): Record<string, Expr> {
  const columns = new Set(table?.columns.map((c) => c.name) ?? []);
  const mapping: Record<string, Expr> = {};
  for (const field of catalog.item_fields) {
    if (columns.has(field.name)) mapping[field.name] = { col: field.name };
  }
  return mapping;
}

/** The data source reading another landing table: its row identity starts from the table's own, and a mapping the
 * person hasn't written yet starts from the columns that share a field's name. */
export function onTable(spec: DataSourceSpec, table: CatalogTable | undefined, catalog: MatchingCatalog): DataSourceSpec {
  const columns = new Set(table?.columns.map((c) => c.name) ?? []);
  const kept = spec.identity_key.filter((c) => columns.has(c));
  const mapped = Object.keys(spec.mapping).length > 0;
  return {
    ...spec,
    landing_table: table?.table ?? "",
    identity_key: kept.length > 0 ? kept : [...(table?.identity_hint ?? [])],
    mapping: mapped ? spec.mapping : sameNames(table, catalog),
    incremental:
      spec.incremental.mode === "column" && !columns.has(spec.incremental.column ?? "")
        ? { mode: "cdf", column: null, lookback_days: spec.incremental.lookback_days }
        : spec.incremental,
  };
}

function blank(): DataSourceSpec {
  return {
    source_id: "",
    description: "",
    landing_table: "",
    identity_key: [],
    mapping: {},
    filter: null,
    sign: "as_is",
    incremental: { mode: "cdf", column: null, lookback_days: 3 },
  };
}

export function NewDataSource() {
  const [start] = useState(blank);
  return <Builder start={start} effective={today()} configId={undefined} />;
}

export function NextDataSourceVersion() {
  const { configId = "" } = useParams();
  const [params] = useSearchParams();
  const from = useConfigVersion("data-sources", configId, Number(params.get("from") ?? 0));
  if (from.isPending) return <Loading />;
  if (from.isError) return <ProblemNotice error={from.error} onRetry={() => void from.refetch()} />;
  return <Builder start={asDataSource(from.data.spec)} effective={today()} configId={configId} />;
}

export function EditDataSourceVersion() {
  const { configId = "" } = useParams();
  const [params] = useSearchParams();
  const editing = useConfigVersion("data-sources", configId, Number(params.get("version") ?? 0));
  if (editing.isPending) return <Loading />;
  if (editing.isError) return <ProblemNotice error={editing.error} onRetry={() => void editing.refetch()} />;
  return (
    <Builder
      start={asDataSource(editing.data.spec)}
      effective={editing.data.effective_from}
      configId={configId}
      editing={editing.data}
    />
  );
}

function Builder({ start, effective: startEffective, configId, editing }: {
  start: DataSourceSpec;
  effective: string;
  configId: string | undefined;
  editing?: ConfigVersion;
}) {
  const navigate = useNavigate();
  const catalog = useMatchingCatalog();
  const { save } = useConfigChanges("data-sources");
  const [spec, setSpec] = useState(start);
  const registered = useMatchingTables(); // Stage 15e-2: the names; a picked table's columns are read on their own
  const reading = spec.kind !== "upload" && isRegistered(spec.landing_table) ? spec.landing_table : undefined;
  const picked = useMatchingTable(reading);
  const fetchTable = useFetchMatchingTable();
  const [effective, setEffective] = useState(startEffective);
  const [unreadable, onValidity] = useUnreadable();
  const [key] = useState(newId); // one key for this draft: saving again can't make a second one
  if (catalog.isPending) return <Loading />;
  if (catalog.isError) return <ProblemNotice error={catalog.error} onRetry={() => void catalog.refetch()} />;
  const title =
    editing !== undefined
      ? t("matching.sourceBuilder.editTitle", { id: editing.config_id, version: editing.version })
      : configId !== undefined
        ? t("matching.sourceBuilder.nextTitle", { id: configId })
        : t("matching.sourceBuilder.newTitle");
  const set = (change: Partial<DataSourceSpec>) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  const upload = spec.kind === "upload";
  const table = upload
    ? uploadTable(spec)
    : reading !== undefined
      ? picked.data === undefined
        ? undefined
        : asCatalogTable(picked.data)
      : catalog.data.landing_tables.find((tb) => tb.table === spec.landing_table);
  return (
    <BuilderFrame
      id="data-source"
      title={title}
      crumbs={[MATCHING, { label: t("nav.dataSources"), to: "/matching/data-sources" }, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asDataSource(read));
      }}
      unreadable={unreadable}
      saving={save.isPending}
      error={save.error}
      saveLabel={t(editing !== undefined ? "matching.builder.saveDraft" : "matching.builder.save")}
      onSave={(body) => {
        const change = { body: { effective_from: effective, spec: body } };
        save.mutate(editing !== undefined ? { ...change, editing } : { ...change, configId, key }, {
          onSuccess: (saved) => {
            void navigate(`/admin/configurations/data-sources/${encodeURIComponent(saved.config_id)}?version=${String(saved.version)}`);
          },
        });
      }}
    >
      <Reads
        spec={spec}
        set={set}
        catalog={catalog.data}
        registered={(registered.data?.items ?? []).map((tb) => tb.table_name)}
        table={table}
        tableLoading={reading !== undefined && picked.isPending}
        effective={effective}
        setEffective={setEffective}
        fixedId={configId !== undefined}
        onTableChange={(name) => {
          if (name !== null && isRegistered(name)) {
            void fetchTable(name).then(
              (found) => {
                setSpec((was) => onTable(was, asCatalogTable(found), catalog.data));
              },
              () => {
                setSpec((was) => ({ ...was, landing_table: name })); // its problem shows beside the field
              },
            );
            return;
          }
          setSpec((was) => onTable(was, catalog.data.landing_tables.find((tb) => tb.table === name), catalog.data));
        }}
        onValidity={onValidity}
        onKindChange={(kind) => {
          setSpec((was) => withKind(was, kind));
        }}
      />
      {upload && (
        <FileLayout
          columns={spec.file_columns ?? []}
          onChange={(columns) => {
            setSpec((was) => withColumns(was, columns));
          }}
        />
      )}
      <Mapping spec={spec} set={set} catalog={catalog.data} table={table} onValidity={onValidity} />
    </BuilderFrame>
  );
}

function Reads(props: {
  spec: DataSourceSpec;
  set: (change: Partial<DataSourceSpec>) => void;
  catalog: MatchingCatalog;
  registered: string[];
  table: CatalogTable | undefined;
  tableLoading: boolean;
  effective: string;
  setEffective: (day: string) => void;
  fixedId: boolean;
  onTableChange: (name: string | null) => void;
  onValidity: Validity;
  onKindChange: (kind: "table" | "upload") => void;
}) {
  const { spec, set, catalog, registered, table, tableLoading, effective, setEffective, fixedId } = props;
  const { onTableChange, onValidity, onKindChange } = props;
  const upload = spec.kind === "upload";
  const columns = (table?.columns ?? []).map((c) => c.name);
  const keyColumns = upload ? readable(spec.file_columns ?? []).map((c) => c.name) : columns;
  const unknownTable = !upload && spec.landing_table !== "" && table === undefined && !tableLoading;
  const tableProblem = isRegistered(spec.landing_table)
    ? t("matching.sourceBuilder.unregisteredTable", { table: spec.landing_table })
    : t("matching.sourceBuilder.unknownTable", { table: spec.landing_table });
  return (
    <Panel title={t("matching.source.reads")}>
      <Stack gap={4} mb="md">
        <Text size="sm" fw={500} id="data-source-kind-label">
          {t("matching.sourceBuilder.kind")}
        </Text>
        <SegmentedControl
          aria-labelledby="data-source-kind-label"
          value={upload ? "upload" : "table"}
          data={[
            { value: "table", label: t("matching.sourceBuilder.kindTable") },
            { value: "upload", label: t("matching.sourceBuilder.kindUpload") },
          ]}
          onChange={(value) => {
            onKindChange(value === "upload" ? "upload" : "table");
          }}
          style={{ alignSelf: "flex-start" }}
        />
      </Stack>
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <TextInput
          id="data-source-id"
          label={t("matching.sourceBuilder.id")}
          description={t("matching.builder.idHelp")}
          value={spec.source_id}
          disabled={fixedId}
          required
          error={slugProblem(spec.source_id)}
          styles={MONO}
          onChange={(event) => {
            set({ source_id: event.currentTarget.value.trim().toLowerCase() });
          }}
        />
        {upload ? (
          <Text size="sm" c="dimmed" mt="lg">
            {t("matching.sourceBuilder.uploadHelp")}
          </Text>
        ) : (
          <Select
            id="data-source-table"
            label={t("matching.source.table")}
            description={t("matching.sourceBuilder.tableHelp")}
            data={[
              { group: t("matching.sourceBuilder.landingTables"), items: catalog.landing_tables.map((tb) => tb.table) },
              ...(registered.length === 0 ? [] : [{ group: t("matching.sourceBuilder.registeredTables"), items: registered }]),
            ]}
            value={spec.landing_table === "" ? null : spec.landing_table}
            searchable
            required
            allowDeselect={false}
            rightSection={tableLoading ? <Loader size="xs" /> : undefined}
            error={unknownTable ? tableProblem : undefined}
            onChange={(name) => {
              onTableChange(name);
            }}
          />
        )}
        <Textarea
          id="data-source-description"
          label={t("matching.sourceBuilder.description")}
          value={spec.description}
          autosize
          minRows={1}
          maxRows={4}
          maxLength={500}
          onChange={(event) => {
            set({ description: event.currentTarget.value });
          }}
        />
        <MultiSelect
          id="data-source-identity"
          label={t("matching.source.identity")}
          description={t("matching.sourceBuilder.identityHelp")}
          data={keyColumns}
          value={spec.identity_key}
          searchable
          required
          maxValues={8}
          disabled={table === undefined || keyColumns.length === 0}
          onChange={(identity_key) => {
            set({ identity_key });
          }}
        />
        <ExprInput
          id="data-source-filter"
          label={t("matching.source.filter")}
          description={t("matching.sourceBuilder.filterHelp")}
          value={spec.filter}
          optional
          fields={columns}
          onValidity={onValidity}
          onChange={(filter) => {
            set({ filter });
          }}
        />
        <Select
          id="data-source-sign"
          label={t("matching.source.sign")}
          data={catalog.sign_conventions.map((s) => ({ value: s, label: t(s === "negate" ? "matching.sign.negate" : "matching.sign.as_is") }))}
          value={spec.sign}
          allowDeselect={false}
          onChange={(sign) => {
            if (sign !== null) set({ sign });
          }}
        />
        {!upload && (
          <Select
            id="data-source-incremental"
            label={t("matching.source.incremental")}
            data={[
              { value: "cdf", label: t("matching.source.byChanges") },
              { value: "column", label: t("matching.sourceBuilder.byColumn") },
            ]}
            value={spec.incremental.mode}
            allowDeselect={false}
            onChange={(mode) => {
              set({
                incremental:
                  mode === "column"
                    ? { ...spec.incremental, mode: "column", column: spec.incremental.column ?? columns[0] ?? null }
                    : { ...spec.incremental, mode: "cdf", column: null },
              });
            }}
          />
        )}
        {!upload && spec.incremental.mode === "column" && (
          <SimpleGrid cols={2} spacing="sm">
            <Select
              id="data-source-incremental-column"
              label={t("matching.sourceBuilder.column")}
              data={columns}
              value={spec.incremental.column ?? null}
              searchable
              required
              allowDeselect={false}
              onChange={(column) => {
                set({ incremental: { ...spec.incremental, column } });
              }}
            />
            <NumberInput
              id="data-source-lookback"
              label={t("matching.sourceBuilder.lookback")}
              value={spec.incremental.lookback_days}
              min={0}
              max={90}
              clampBehavior="strict"
              allowDecimal={false}
              allowNegative={false}
              onChange={(value) => {
                set({ incremental: { ...spec.incremental, lookback_days: typeof value === "number" ? value : Number(value) || 0 } });
              }}
            />
          </SimpleGrid>
        )}
        <TextInput
          id="data-source-effective"
          type="date"
          label={t("editor.config.effective")}
          description={t("editor.config.effectiveHelp")}
          value={effective}
          required
          onChange={(event) => {
            setEffective(event.currentTarget.value);
          }}
        />
      </SimpleGrid>
    </Panel>
  );
}

function Mapping({ spec, set, catalog, table, onValidity }: {
  spec: DataSourceSpec;
  set: (change: Partial<DataSourceSpec>) => void;
  catalog: MatchingCatalog;
  table: CatalogTable | undefined;
  onValidity: Validity;
}) {
  const columns = (table?.columns ?? []).map((c) => c.name);
  // Required fields first, then the rest in the catalog's order; a field the catalog no longer has stays visible.
  const fields = [...catalog.item_fields].sort((x, y) => Number(y.required) - Number(x.required));
  const unknown = Object.keys(spec.mapping).filter((name) => !catalog.item_fields.some((f) => f.name === name));
  const put = (field: string, expr: Expr | null) => {
    // In the catalog's order, so the JSON reads the same way the forms do; an emptied field leaves the mapping.
    const mapping: Record<string, Expr> = {};
    for (const name of [...catalog.item_fields.map((f) => f.name), ...unknown]) {
      const e = name === field ? expr : spec.mapping[name];
      if (e !== null && e !== undefined) mapping[name] = e;
    }
    set({ mapping });
  };
  return (
    <Panel title={t("matching.source.mapping")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("matching.sourceBuilder.mappingHelp")}
        </Text>
        {table !== undefined && (
          <Paper withBorder radius="md" p="xs">
            <Text size="xs" fw={600} mb={4}>
              {t("matching.sourceBuilder.columns", { table: table.table })}
            </Text>
            <Group gap={6}>
              {table.columns.map((c) => (
                <Code key={c.name}>
                  {c.name}: {c.type}
                </Code>
              ))}
            </Group>
          </Paper>
        )}
        <Table verticalSpacing="xs" aria-label={t("matching.source.mapping")}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th scope="col" w="28%">
                {t("matching.source.field")}
              </Table.Th>
              <Table.Th scope="col">{t("matching.source.from")}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {[...fields.map((f) => ({ name: f.name, type: f.type, required: f.required })), ...unknown.map((name) => ({ name, type: "?", required: false }))].map(
              (field) => (
                <Table.Tr key={field.name}>
                  <Table.Td>
                    <Stack gap={2}>
                      <Text size="sm" className="column-name">
                        {field.name}
                      </Text>
                      <Group gap={4}>
                        <Badge size="xs" variant="outline" color="gray" radius="sm" tt="none">
                          {field.type}
                        </Badge>
                        {field.required && (
                          <Badge size="xs" variant="light" radius="sm" tt="none">
                            {t("matching.sourceBuilder.required")}
                          </Badge>
                        )}
                      </Group>
                    </Stack>
                  </Table.Td>
                  <Table.Td>
                    <ExprInput
                      id={`mapping-${field.name}`}
                      label={t("matching.sourceBuilder.mapTo", { field: field.name })}
                      hideLabel
                      value={spec.mapping[field.name]}
                      optional={!field.required}
                      fields={columns}
                      onValidity={onValidity}
                      onChange={(expr) => {
                        put(field.name, expr);
                      }}
                    />
                  </Table.Td>
                </Table.Tr>
              ),
            )}
          </Table.Tbody>
        </Table>
      </Stack>
    </Panel>
  );
}

const FILE_TYPES: FileColumnSpec["type"][] = ["text", "amount", "date", "integer"];

/** An upload source's file layout: each column's header in the file, the name expressions use, its type, and whether
 * every row must give it (Stage 15e-1). */
function FileLayout({ columns, onChange }: { columns: FileColumnSpec[]; onChange: (columns: FileColumnSpec[]) => void }) {
  const problems = layoutProblems(columns);
  const put = (i: number, change: Partial<FileColumnSpec>) => {
    onChange(columns.map((c, j) => (j === i ? { ...c, ...change } : c)));
  };
  return (
    <Panel title={t("matching.sourceBuilder.layout")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("matching.sourceBuilder.layoutHelp")}
        </Text>
        {columns.map((column, i) => {
          const problem = problems.get(i);
          const of = (label: MessageKey) => t("matching.sourceBuilder.ofColumn", { label: t(label), n: i + 1 });
          return (
            <Group key={i} align="flex-start" gap="sm" wrap="nowrap">
              <TextInput
                id={`file-column-header-${String(i)}`}
                label={t("matching.sourceBuilder.header")}
                aria-label={of("matching.sourceBuilder.header")}
                value={column.header}
                style={{ flex: 1 }}
                maxLength={120}
                required
                error={problem === "header" || problem === "headerTwice" ? t(`matching.sourceBuilder.problem.${problem}`) : undefined}
                onChange={(event) => {
                  const header = event.currentTarget.value;
                  const named = column.name === "" || column.name === nameFor(column.header);
                  put(i, named ? { header, name: nameFor(header) } : { header });
                }}
              />
              <TextInput
                id={`file-column-name-${String(i)}`}
                label={t("matching.sourceBuilder.columnName")}
                aria-label={of("matching.sourceBuilder.columnName")}
                value={column.name}
                w={220}
                styles={MONO}
                maxLength={63}
                required
                error={problem === "name" || problem === "nameTwice" ? t(`matching.sourceBuilder.problem.${problem}`) : undefined}
                onChange={(event) => {
                  put(i, { name: event.currentTarget.value.trim() });
                }}
              />
              <Select
                id={`file-column-type-${String(i)}`}
                label={t("matching.sourceBuilder.columnType")}
                aria-label={of("matching.sourceBuilder.columnType")}
                data={FILE_TYPES.map((type) => ({ value: type, label: t(`matching.sourceBuilder.type.${type}`) }))}
                value={column.type}
                allowDeselect={false}
                w={150}
                onChange={(value) => {
                  const type = FILE_TYPES.find((ft) => ft === value);
                  if (type !== undefined) put(i, { type });
                }}
              />
              <Checkbox
                label={t("matching.sourceBuilder.columnRequired")}
                aria-label={of("matching.sourceBuilder.columnRequired")}
                checked={column.required}
                mt={32}
                onChange={(event) => {
                  put(i, { required: event.currentTarget.checked });
                }}
              />
              <ActionIcon
                variant="subtle"
                color="red"
                size="lg"
                mt={24}
                aria-label={t("matching.sourceBuilder.removeColumn", { header: column.header === "" ? String(i + 1) : column.header })}
                onClick={() => {
                  onChange(columns.filter((_, j) => j !== i));
                }}
              >
                <TrashCan size={16} />
              </ActionIcon>
            </Group>
          );
        })}
        <Group>
          <Button
            variant="default"
            leftSection={<Add size={16} />}
            disabled={columns.length >= 60}
            onClick={() => {
              onChange([...columns, { name: "", header: "", type: "text", required: false }]);
            }}
          >
            {t("matching.sourceBuilder.addColumn")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}
