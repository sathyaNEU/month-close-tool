// The event type builder (Stage 16e-2, ADR-0044): how landing rows become accounting events, built on screen.
//
// - **General:** its id, the code definitions name it by, and what it is.
// - **Its fields:** the amounts it declares (each `amount_<name>`, in minor units) and its attributes (`attr_<name>`),
//   beside the standard ones every event has.
// - **Its sources,** 1 to 10. Each reads a landing table from the catalog and keeps the rows its filter passes. Up to 4
//   lookups find one row of another table each, by that table's identity key; its columns are read as
//   `<alias>_<column>`. Its mapping gives each of the event's fields from the row: the three every source maps are
//   required.
// - **Its identities:** conditions every event must satisfy; one that breaks them is a data problem.
//
// The catalog says what each table holds, and the server checks every expression's types when the draft is saved.

import { ActionIcon, Badge, Button, Code, Group, Paper, Select, SimpleGrid, Stack, Table, TagsInput, Text, Textarea, TextInput } from "@mantine/core";
import { useState } from "react";

import { newId } from "../../api/ids";
import { useJournalingCatalog } from "../../api/queries";
import type { JournalingCatalog } from "../../api/types";
import { Loading, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import {
  asEventType,
  eventFields,
  eventTypeProblems,
  lookupInto,
  sourceColumns,
  type EventSourceSpec,
  type EventTypeSpec,
  type LookupSpec,
  type Problem,
} from "../../journals/journalingSpecs";
import { ExprInput } from "../../matching/ExprInput";
import type { Expr } from "../../matching/expr";
import { Add, TrashCan } from "../../ui/icons";
import { Panel } from "../../ui/page";
import { BuilderFrame, useUnreadable, type Validity } from "../matching/BuilderFrame";
import { builderTitle, MONO, said, saidUnder, useSaveDraft, type BuilderProps } from "./shared";

/** The event type with these amounts and attributes: a field no longer declared leaves every source's mapping. */
export function withDeclared(spec: EventTypeSpec, amounts: string[], attributes: string[]): EventTypeSpec {
  const kept = new Set(eventFields({ amounts, attributes }));
  return {
    ...spec,
    amounts,
    attributes,
    sources: spec.sources.map((s) => ({
      ...s,
      mapping: Object.fromEntries(Object.entries(s.mapping).filter(([field]) => kept.has(field) || !isDeclared(field))),
    })),
  };
}

const isDeclared = (field: string): boolean => field.startsWith("amount_") || field.startsWith("attr_");

/** A new source: the next free id, no table yet, and the three fields every source maps left to write. */
export function newSource(spec: EventTypeSpec): EventSourceSpec {
  const taken = new Set(spec.sources.map((s) => s.source_id));
  let n = spec.sources.length + 1;
  while (taken.has(`source_${String(n)}`)) n += 1;
  return { source_id: `source_${String(n)}`, landing_table: "", lookups: [], filter: null, mapping: {} };
}

export function EventTypeBuilder(props: BuilderProps) {
  const catalog = useJournalingCatalog();
  const [spec, setSpec] = useState<EventTypeSpec>(() => {
    const read = asEventType(props.start);
    return read.sources.length === 0 ? { ...read, sources: [newSource(read)] } : read; // a new one starts with a source
  });
  const [effective, setEffective] = useState(props.effective);
  const [unreadable, onValidity] = useUnreadable();
  const [key] = useState(newId); // one key for this draft: saving again can't make a second one
  const { save, run } = useSaveDraft("event-types", props, key);
  if (catalog.isPending) return <Loading />;
  if (catalog.isError) return <ProblemNotice error={catalog.error} onRetry={() => void catalog.refetch()} />;
  const title = builderTitle(props, "eventTypeBuilder.newTitle");
  const problems = eventTypeProblems(spec, catalog.data);
  const limits = catalog.data.limits;
  const set = (change: Partial<EventTypeSpec>) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  const putSource = (i: number, source: EventSourceSpec) => {
    setSpec((was) => ({ ...was, sources: was.sources.map((s, j) => (j === i ? source : s)) }));
  };
  return (
    <BuilderFrame
      id="event-type"
      title={title}
      crumbs={[...props.crumbs, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asEventType(read));
      }}
      unreadable={unreadable}
      saving={save.isPending}
      error={save.error}
      saveLabel={t(props.editing !== undefined ? "matching.builder.saveDraft" : "matching.builder.save")}
      onSave={(body) => {
        run(effective, body);
      }}
    >
      <Panel title={t("eventTypeBuilder.general")}>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
          <TextInput
            id="event-type-id"
            label={t("eventTypeBuilder.id")}
            description={t("matching.builder.idHelp")}
            value={spec.type_id}
            disabled={props.configId !== undefined}
            required
            styles={MONO}
            error={spec.type_id === "" ? undefined : said(problems, "/type_id")}
            onChange={(event) => {
              set({ type_id: event.currentTarget.value.trim().toLowerCase() });
            }}
          />
          <TextInput
            id="event-type-code"
            label={t("eventTypeBuilder.code")}
            description={t("eventTypeBuilder.codeHelp")}
            value={spec.event_type}
            required
            styles={MONO}
            error={spec.event_type === "" ? undefined : said(problems, "/event_type")}
            onChange={(event) => {
              set({ event_type: event.currentTarget.value.trim().toUpperCase() });
            }}
          />
          <Textarea
            id="event-type-description"
            label={t("eventTypeBuilder.description")}
            value={spec.description}
            required
            autosize
            minRows={1}
            maxRows={4}
            maxLength={limits.description}
            onChange={(event) => {
              set({ description: event.currentTarget.value });
            }}
          />
          <TextInput
            id="event-type-effective"
            type="date"
            label={t("editor.config.effective")}
            description={t("editor.config.effectiveHelp")}
            value={effective}
            onChange={(event) => {
              setEffective(event.currentTarget.value);
            }}
          />
        </SimpleGrid>
      </Panel>
      <Panel title={t("eventTypeBuilder.fields")}>
        <Stack gap="sm">
          <Text size="sm" c="dimmed">
            {t("eventTypeBuilder.fieldsHelp", { standard: catalog.data.event_fields.map((f) => f.name).join(", ") })}
          </Text>
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
            <TagsInput
              id="event-type-amounts"
              label={t("eventTypeBuilder.amounts")}
              description={t("eventTypeBuilder.amountsHelp")}
              value={spec.amounts}
              maxTags={limits.amounts}
              required
              styles={MONO}
              error={saidUnder(problems, "/amounts")}
              onChange={(amounts) => {
                setSpec((was) => withDeclared(was, amounts, was.attributes));
              }}
            />
            <TagsInput
              id="event-type-attributes"
              label={t("eventTypeBuilder.attributes")}
              description={t("eventTypeBuilder.attributesHelp")}
              value={spec.attributes}
              maxTags={limits.attributes}
              styles={MONO}
              error={saidUnder(problems, "/attributes")}
              onChange={(attributes) => {
                setSpec((was) => withDeclared(was, was.amounts, attributes));
              }}
            />
          </SimpleGrid>
        </Stack>
      </Panel>
      {spec.sources.map((source, i) => (
        <SourcePanel
          key={i}
          index={i}
          source={source}
          spec={spec}
          catalog={catalog.data}
          problems={problems}
          removable={spec.sources.length > 1}
          onValidity={onValidity}
          onChange={(next) => {
            putSource(i, next);
          }}
          onRemove={() => {
            setSpec((was) => ({ ...was, sources: was.sources.filter((_, j) => j !== i) }));
          }}
        />
      ))}
      <Group gap="sm">
        <Button
          variant="default"
          leftSection={<Add size={16} />}
          disabled={spec.sources.length >= limits.sources}
          onClick={() => {
            setSpec((was) => ({ ...was, sources: [...was.sources, newSource(was)] }));
          }}
        >
          {t("eventTypeBuilder.addSource")}
        </Button>
        {said(problems, "/sources") !== undefined && (
          <Text size="sm" c="red">
            {said(problems, "/sources")}
          </Text>
        )}
      </Group>
      <Identities spec={spec} set={set} problems={problems} max={limits.identities} onValidity={onValidity} />
    </BuilderFrame>
  );
}

function SourcePanel({ index, source, spec, catalog, problems, removable, onValidity, onChange, onRemove }: {
  index: number;
  source: EventSourceSpec;
  spec: EventTypeSpec;
  catalog: JournalingCatalog;
  problems: readonly Problem[];
  removable: boolean;
  onValidity: Validity;
  onChange: (source: EventSourceSpec) => void;
  onRemove: () => void;
}) {
  const at = `/sources/${String(index)}`;
  const id = `source-${String(index)}`;
  const tables = catalog.landing_tables.map((tb) => tb.table);
  const table = catalog.landing_tables.find((tb) => tb.table === source.landing_table);
  const own = (table?.columns ?? []).map((c) => c.name);
  const columns = sourceColumns(source, catalog);
  const put = (change: Partial<EventSourceSpec>) => {
    onChange({ ...source, ...change });
  };
  return (
    <Panel
      title={t("eventTypeBuilder.source", { n: index + 1, id: source.source_id })}
      action={
        <ActionIcon
          variant="subtle"
          color="red"
          disabled={!removable}
          aria-label={t("eventTypeBuilder.removeSource", { n: index + 1 })}
          onClick={onRemove}
        >
          <TrashCan size={16} />
        </ActionIcon>
      }
    >
      <Stack gap="md">
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
          <TextInput
            id={`${id}-id`}
            label={t("eventTypeBuilder.sourceId")}
            value={source.source_id}
            required
            styles={MONO}
            error={said(problems, `${at}/source_id`)}
            onChange={(event) => {
              put({ source_id: event.currentTarget.value.trim().toLowerCase() });
            }}
          />
          <Select
            id={`${id}-table`}
            label={t("eventTypeBuilder.table")}
            description={t("eventTypeBuilder.tableHelp")}
            data={tables}
            value={source.landing_table === "" ? null : source.landing_table}
            searchable
            required
            allowDeselect={false}
            error={source.landing_table === "" ? undefined : said(problems, `${at}/landing_table`)}
            onChange={(name) => {
              put({ landing_table: name ?? "" });
            }}
          />
        </SimpleGrid>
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
        <ExprInput
          id={`${id}-filter`}
          label={t("eventTypeBuilder.filter")}
          description={t("eventTypeBuilder.filterHelp")}
          value={source.filter}
          optional
          fields={columns}
          onValidity={onValidity}
          onChange={(filter) => {
            put({ filter });
          }}
        />
        <Lookups source={source} at={at} id={id} own={own} catalog={catalog} problems={problems} onValidity={onValidity} put={put} />
        <Mapping source={source} at={at} id={id} spec={spec} catalog={catalog} columns={columns} problems={problems} onValidity={onValidity} put={put} />
      </Stack>
    </Panel>
  );
}

function Lookups({ source, at, id, own, catalog, problems, onValidity, put }: {
  source: EventSourceSpec;
  at: string;
  id: string;
  own: string[];
  catalog: JournalingCatalog;
  problems: readonly Problem[];
  onValidity: Validity;
  put: (change: Partial<EventSourceSpec>) => void;
}) {
  const lookable = catalog.landing_tables.filter((tb) => tb.identity_key.length > 0).map((tb) => tb.table);
  const putLookup = (j: number, lookup: LookupSpec) => {
    put({ lookups: source.lookups.map((lk, k) => (k === j ? lookup : lk)) });
  };
  return (
    <Stack gap="xs">
      <Text size="sm" fw={600}>
        {t("eventTypeBuilder.lookups")}
      </Text>
      <Text size="sm" c="dimmed">
        {t("eventTypeBuilder.lookupsHelp")}
      </Text>
      {source.lookups.map((lookup, j) => {
        const where = `${at}/lookups/${String(j)}`;
        const key = catalog.landing_tables.find((tb) => tb.table === lookup.table)?.identity_key ?? [];
        return (
          <Paper key={j} withBorder radius="md" p="sm">
            <Stack gap="xs">
              <Group align="flex-start" gap="sm" wrap="nowrap">
                <TextInput
                  id={`${id}-lookup-${String(j)}-alias`}
                  label={t("eventTypeBuilder.alias")}
                  value={lookup.alias}
                  required
                  styles={MONO}
                  w={200}
                  error={said(problems, `${where}/alias`)}
                  onChange={(event) => {
                    putLookup(j, { ...lookup, alias: event.currentTarget.value.trim().toLowerCase() });
                  }}
                />
                <Select
                  id={`${id}-lookup-${String(j)}-table`}
                  label={t("eventTypeBuilder.lookupTable")}
                  data={lookable}
                  value={lookup.table === "" ? null : lookup.table}
                  searchable
                  required
                  allowDeselect={false}
                  style={{ flex: 1 }}
                  error={lookup.table === "" ? undefined : said(problems, `${where}/table`)}
                  onChange={(name) => {
                    putLookup(j, lookupInto(name ?? "", lookup.alias, catalog));
                  }}
                />
                <ActionIcon
                  variant="subtle"
                  color="red"
                  mt={28}
                  aria-label={t("eventTypeBuilder.removeLookup", { alias: lookup.alias })}
                  onClick={() => {
                    put({ lookups: source.lookups.filter((_, k) => k !== j) });
                  }}
                >
                  <TrashCan size={16} />
                </ActionIcon>
              </Group>
              {key.map((column) => (
                <ExprInput
                  key={column}
                  id={`${id}-lookup-${String(j)}-on-${column}`}
                  label={t("eventTypeBuilder.lookupOn", { table: lookup.table, column })}
                  value={lookup.on[column]}
                  fields={own}
                  onValidity={onValidity}
                  onChange={(expr) => {
                    if (expr !== null) putLookup(j, { ...lookup, on: { ...lookup.on, [column]: expr } });
                  }}
                />
              ))}
              {said(problems, `${where}/on`) !== undefined && (
                <Text size="sm" c="red">
                  {said(problems, `${where}/on`)}
                </Text>
              )}
            </Stack>
          </Paper>
        );
      })}
      <Group>
        <Button
          variant="subtle"
          size="compact-sm"
          leftSection={<Add size={14} />}
          disabled={source.lookups.length >= catalog.limits.lookups}
          onClick={() => {
            put({ lookups: [...source.lookups, { alias: `lookup_${String(source.lookups.length + 1)}`, table: "", on: {} }] });
          }}
        >
          {t("eventTypeBuilder.addLookup")}
        </Button>
      </Group>
    </Stack>
  );
}

function Mapping({ source, at, id, spec, catalog, columns, problems, onValidity, put }: {
  source: EventSourceSpec;
  at: string;
  id: string;
  spec: EventTypeSpec;
  catalog: JournalingCatalog;
  columns: string[];
  problems: readonly Problem[];
  onValidity: Validity;
  put: (change: Partial<EventSourceSpec>) => void;
}) {
  const fields = eventFields(spec);
  const standard = new Map(catalog.event_fields.map((f) => [f.name, f]));
  const typeOf = (name: string): string =>
    standard.get(name)?.type ?? (name.startsWith("amount_") ? catalog.amount_type : catalog.attribute_type);
  const unknown = Object.keys(source.mapping).filter((name) => !fields.includes(name));
  const putField = (field: string, expr: Expr | null) => {
    // In the event's order, so the JSON reads the way the form does; an emptied field leaves the mapping.
    const mapping: Record<string, Expr> = {};
    for (const name of [...fields, ...unknown]) {
      const e = name === field ? expr : source.mapping[name];
      if (e !== null && e !== undefined) mapping[name] = e;
    }
    put({ mapping });
  };
  return (
    <Stack gap="xs">
      <Text size="sm" fw={600}>
        {t("eventTypeBuilder.mapping")}
      </Text>
      <Table verticalSpacing="xs" aria-label={t("eventTypeBuilder.mappingOf", { id: source.source_id })}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th scope="col" w="28%">
              {t("matching.source.field")}
            </Table.Th>
            <Table.Th scope="col">{t("matching.source.from")}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {[...fields, ...unknown].map((field) => {
            const required = standard.get(field)?.required ?? false;
            const problem = said(problems, `${at}/mapping/${field}`);
            return (
              <Table.Tr key={field}>
                <Table.Td>
                  <Stack gap={2}>
                    <Text size="sm" className="column-name">
                      {field}
                    </Text>
                    <Group gap={4}>
                      <Badge size="xs" variant="outline" color="gray" radius="sm" tt="none">
                        {unknown.includes(field) ? "?" : typeOf(field)}
                      </Badge>
                      {required && (
                        <Badge size="xs" variant="light" radius="sm" tt="none">
                          {t("matching.sourceBuilder.required")}
                        </Badge>
                      )}
                    </Group>
                  </Stack>
                </Table.Td>
                <Table.Td>
                  <ExprInput
                    id={`${id}-mapping-${field}`}
                    label={t("matching.sourceBuilder.mapTo", { field })}
                    hideLabel
                    value={source.mapping[field]}
                    optional={!required}
                    fields={columns}
                    onValidity={onValidity}
                    error={problem}
                    onChange={(expr) => {
                      putField(field, expr);
                    }}
                  />
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    </Stack>
  );
}

function Identities({ spec, set, problems, max, onValidity }: {
  spec: EventTypeSpec;
  set: (change: Partial<EventTypeSpec>) => void;
  problems: readonly Problem[];
  max: number;
  onValidity: Validity;
}) {
  const fields = eventFields(spec);
  return (
    <Panel title={t("eventTypeBuilder.identities")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("eventTypeBuilder.identitiesHelp")}
        </Text>
        {spec.identities.map((identity, k) => (
          <Group key={k} align="flex-start" gap="sm" wrap="nowrap">
            <TextInput
              id={`identity-${String(k)}-name`}
              label={t("eventTypeBuilder.identityName")}
              value={identity.name}
              required
              styles={MONO}
              w={220}
              error={said(problems, `/identities/${String(k)}/name`)}
              onChange={(event) => {
                const name = event.currentTarget.value.trim().toLowerCase();
                set({ identities: spec.identities.map((i, j) => (j === k ? { ...i, name } : i)) });
              }}
            />
            <div style={{ flex: 1 }}>
              <ExprInput
                id={`identity-${String(k)}-expr`}
                label={t("eventTypeBuilder.identityExpr")}
                value={identity.expr}
                fields={fields}
                onValidity={onValidity}
                onChange={(expr) => {
                  if (expr !== null) set({ identities: spec.identities.map((i, j) => (j === k ? { ...i, expr } : i)) });
                }}
              />
            </div>
            <ActionIcon
              variant="subtle"
              color="red"
              mt={28}
              aria-label={t("eventTypeBuilder.removeIdentity", { name: identity.name })}
              onClick={() => {
                set({ identities: spec.identities.filter((_, j) => j !== k) });
              }}
            >
              <TrashCan size={16} />
            </ActionIcon>
          </Group>
        ))}
        <Group>
          <Button
            variant="subtle"
            size="compact-sm"
            leftSection={<Add size={14} />}
            disabled={spec.identities.length >= max}
            onClick={() => {
              set({
                identities: [
                  ...spec.identities,
                  { name: `identity_${String(spec.identities.length + 1)}`, expr: { lit: true, type: "boolean" } },
                ],
              });
            }}
          >
            {t("eventTypeBuilder.addIdentity")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}
