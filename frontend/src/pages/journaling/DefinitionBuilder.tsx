// The automated journal definition builder (Stage 16e-3, ADR-0044): which events a definition journals, and the lines
// it writes for each, built on screen.
//
// - **General:** its id, name, the event types it covers (picked from the live ones), and a condition on the event.
// - **Its lines,** 2 to 40. Each has an id, a side, and an account: one from the chart, or one a mapping finds by key
//   expressions, each labelled with what the key means. Each has an amount in the event's minor units (a zero amount
//   writes no line), a condition, dimensions from the dimension set (the ones its account's type requires marked), and
//   a description.
// - **In words:** the period each journal books in, for every source of every event type it covers, and its lines.
//
// The expressions offer the fields every chosen event type has, the event's code and the policy switches. The server
// checks each expression against each event type when the draft is saved.

import { ActionIcon, Button, Group, MultiSelect, SegmentedControl, Select, SimpleGrid, Stack, Text, TextInput } from "@mantine/core";
import { useState } from "react";

import { newId } from "../../api/ids";
import { useJournalingCatalog, useJournalingSetup } from "../../api/queries";
import type { ChartOfAccounts, JournalingSetup } from "../../api/types";
import { Loading, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import {
  asDefinition,
  definitionFields,
  definitionProblems,
  eventTypesByCode,
  type DefinitionSpec,
  type LineSpec,
  type Problem,
  UNWRITTEN,
} from "../../journals/journalingSpecs";
import { ExprInput } from "../../matching/ExprInput";
import { Add, TrashCan } from "../../ui/icons";
import { Panel } from "../../ui/page";
import { BuilderFrame, useUnreadable, type Validity } from "../matching/BuilderFrame";
import { InWords } from "./DefinitionWords";
import { builderTitle, MONO, said, saidUnder, useSaveDraft, type BuilderProps } from "./shared";

/** A new line: the next free id, the other side from the line before it, an account still to choose. */
export function newLine(spec: DefinitionSpec): LineSpec {
  const taken = new Set(spec.lines.map((l) => l.line_id));
  let n = spec.lines.length + 1;
  while (taken.has(`line_${String(n)}`)) n += 1;
  return {
    line_id: `line_${String(n)}`,
    condition: null,
    side: spec.lines.at(-1)?.side === "DR" ? "CR" : "DR",
    account: { account: "", mapping: null, keys: [] },
    amount: UNWRITTEN,
    dimensions: {},
    description: null,
  };
}

/** A new definition: two lines, a debit and a credit. */
export function newDefinition(start: unknown): DefinitionSpec {
  const read = asDefinition(start);
  if (read.lines.length > 0) return read;
  const first = newLine(read);
  return { ...read, lines: [first, newLine({ ...read, lines: [first] })] };
}

/** The account reference for a line taking its account from the chart, or from a mapping with one key each. */
export function accountFrom(kind: "chart" | "mapping", mapping: JournalingSetup["mappings"][number] | undefined): LineSpec["account"] {
  if (kind === "chart") return { account: "", mapping: null, keys: [] };
  return { account: null, mapping: mapping?.mapping_id ?? "", keys: (mapping?.keys ?? []).map(() => UNWRITTEN) };
}

/** The dimensions an account's type or code requires, from the dimension set. */
export function requiredDimensions(code: string | null, chart: ChartOfAccounts | null, setup: JournalingSetup): Set<string> {
  const account = code === null ? undefined : chart?.accounts.find((a) => a.code === code);
  const out = new Set<string>();
  if (account === undefined) return out;
  for (const d of setup.dimensions?.dimensions ?? []) {
    if (d.required_on.includes(account.account_type) || d.required_accounts.includes(account.code)) out.add(d.code);
  }
  return out;
}

export function DefinitionBuilder(props: BuilderProps) {
  const catalog = useJournalingCatalog();
  const setup = useJournalingSetup();
  const [spec, setSpec] = useState<DefinitionSpec>(() => newDefinition(props.start));
  const [effective, setEffective] = useState(props.effective);
  const [unreadable, onValidity] = useUnreadable();
  const [key] = useState(newId); // one key for this draft: saving again can't make a second one
  const { save, run } = useSaveDraft("auto-journal-definitions", props, key);
  if (catalog.isPending || setup.isPending) return <Loading />;
  if (catalog.isError) return <ProblemNotice error={catalog.error} onRetry={() => void catalog.refetch()} />;
  if (setup.isError) return <ProblemNotice error={setup.error} onRetry={() => void setup.refetch()} />;
  const title = builderTitle(props, "definitionBuilder.newTitle");
  const problems = definitionProblems(spec, setup.data);
  const fields = definitionFields(spec.event_types, setup.data, catalog.data).map((f) => f.name);
  const codes = [...eventTypesByCode(setup.data).keys()].sort();
  const set = (change: Partial<DefinitionSpec>) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  const putLine = (i: number, line: LineSpec) => {
    setSpec((was) => ({ ...was, lines: was.lines.map((l, j) => (j === i ? line : l)) }));
  };
  return (
    <BuilderFrame
      id="definition"
      title={title}
      crumbs={[...props.crumbs, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asDefinition(read));
      }}
      unreadable={unreadable}
      saving={save.isPending}
      error={save.error}
      saveLabel={t(props.editing !== undefined ? "matching.builder.saveDraft" : "matching.builder.save")}
      onSave={(body) => {
        run(effective, body);
      }}
    >
      <Panel title={t("definitionBuilder.general")}>
        <Stack gap="md">
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
            <TextInput
              id="definition-id"
              label={t("definitionBuilder.id")}
              description={t("matching.builder.idHelp")}
              value={spec.definition_id}
              disabled={props.configId !== undefined}
              required
              styles={MONO}
              error={spec.definition_id === "" ? undefined : said(problems, "/definition_id")}
              onChange={(event) => {
                set({ definition_id: event.currentTarget.value.trim().toLowerCase() });
              }}
            />
            <TextInput
              id="definition-name"
              label={t("definitionBuilder.name")}
              value={spec.name}
              required
              maxLength={catalog.data.limits.name}
              onChange={(event) => {
                set({ name: event.currentTarget.value });
              }}
            />
            <MultiSelect
              id="definition-event-types"
              label={t("definitionBuilder.eventTypes")}
              description={t("definitionBuilder.eventTypesHelp")}
              data={[...new Set([...codes, ...spec.event_types])]}
              value={spec.event_types}
              searchable
              required
              maxValues={catalog.data.limits.event_types}
              styles={MONO}
              error={saidUnder(problems, "/event_types")}
              onChange={(eventTypes) => {
                set({ event_types: eventTypes });
              }}
            />
            <TextInput
              id="definition-effective"
              type="date"
              label={t("editor.config.effective")}
              description={t("editor.config.effectiveHelp")}
              value={effective}
              onChange={(event) => {
                setEffective(event.currentTarget.value);
              }}
            />
          </SimpleGrid>
          <ExprInput
            id="definition-condition"
            label={t("definitionBuilder.condition")}
            description={t("definitionBuilder.conditionHelp")}
            value={spec.condition}
            optional
            fields={fields}
            onValidity={onValidity}
            onChange={(condition) => {
              set({ condition });
            }}
          />
        </Stack>
      </Panel>
      {spec.lines.map((line, i) => (
        <LinePanel
          key={i}
          index={i}
          line={line}
          fields={fields}
          setup={setup.data}
          problems={problems}
          removable={spec.lines.length > catalog.data.limits.lines_min}
          onValidity={onValidity}
          onChange={(next) => {
            putLine(i, next);
          }}
          onRemove={() => {
            setSpec((was) => ({ ...was, lines: was.lines.filter((_, j) => j !== i) }));
          }}
        />
      ))}
      <Group gap="sm">
        <Button
          variant="default"
          leftSection={<Add size={16} />}
          disabled={spec.lines.length >= catalog.data.limits.lines_max}
          onClick={() => {
            setSpec((was) => ({ ...was, lines: [...was.lines, newLine(was)] }));
          }}
        >
          {t("definitionBuilder.addLine")}
        </Button>
        {said(problems, "/lines") !== undefined && (
          <Text size="sm" c="red">
            {said(problems, "/lines")}
          </Text>
        )}
      </Group>
      <InWords spec={spec} setup={setup.data} catalog={catalog.data} />
    </BuilderFrame>
  );
}

function LinePanel({ index, line, fields, setup, problems, removable, onValidity, onChange, onRemove }: {
  index: number;
  line: LineSpec;
  fields: string[];
  setup: JournalingSetup;
  problems: readonly Problem[];
  removable: boolean;
  onValidity: Validity;
  onChange: (line: LineSpec) => void;
  onRemove: () => void;
}) {
  const at = `/lines/${String(index)}`;
  const id = `line-${String(index)}`;
  const ref = line.account;
  const fromMapping = ref.mapping !== null;
  const mapping = setup.mappings.find((m) => m.mapping_id === ref.mapping);
  const accounts = (setup.chart?.accounts ?? [])
    .filter((a) => a.postable && a.status !== "inactive")
    .map((a) => ({ value: a.code, label: `${a.code} ${a.name}` }));
  const required = requiredDimensions(ref.account, setup.chart, setup);
  const put = (change: Partial<LineSpec>) => {
    onChange({ ...line, ...change });
  };
  return (
    <Panel
      title={t("definitionBuilder.line", { n: index + 1, id: line.line_id })}
      action={
        <ActionIcon
          variant="subtle"
          color="red"
          disabled={!removable}
          aria-label={t("definitionBuilder.removeLine", { n: index + 1 })}
          onClick={onRemove}
        >
          <TrashCan size={16} />
        </ActionIcon>
      }
    >
      <Stack gap="md">
        <SimpleGrid cols={{ base: 1, md: 3 }} spacing="md">
          <TextInput
            id={`${id}-id`}
            label={t("definitionBuilder.lineId")}
            value={line.line_id}
            required
            styles={MONO}
            error={said(problems, `${at}/line_id`)}
            onChange={(event) => {
              put({ line_id: event.currentTarget.value.trim().toLowerCase() });
            }}
          />
          <Stack gap={4}>
            <Text size="sm" fw={500} id={`${id}-side-label`}>
              {t("definitionBuilder.side")}
            </Text>
            <SegmentedControl
              aria-labelledby={`${id}-side-label`}
              value={line.side}
              data={[
                { value: "DR", label: t("definitionBuilder.debit") },
                { value: "CR", label: t("definitionBuilder.credit") },
              ]}
              onChange={(side) => {
                put({ side: side === "CR" ? "CR" : "DR" });
              }}
              style={{ alignSelf: "flex-start" }}
            />
          </Stack>
          <Stack gap={4}>
            <Text size="sm" fw={500} id={`${id}-account-from-label`}>
              {t("definitionBuilder.accountFrom")}
            </Text>
            <SegmentedControl
              aria-labelledby={`${id}-account-from-label`}
              value={fromMapping ? "mapping" : "chart"}
              data={[
                { value: "chart", label: t("definitionBuilder.fromChart") },
                { value: "mapping", label: t("definitionBuilder.fromMapping") },
              ]}
              onChange={(kind) => {
                put({ account: accountFrom(kind === "mapping" ? "mapping" : "chart", undefined) });
              }}
              style={{ alignSelf: "flex-start" }}
            />
          </Stack>
        </SimpleGrid>
        {fromMapping ? (
          <Stack gap="sm">
            <Select
              id={`${id}-mapping`}
              label={t("definitionBuilder.mapping")}
              data={setup.mappings.map((m) => ({ value: m.mapping_id, label: `${m.mapping_id}: ${m.description}` }))}
              value={ref.mapping === "" ? null : ref.mapping}
              searchable
              required
              allowDeselect={false}
              error={ref.mapping === "" ? undefined : said(problems, `${at}/account/mapping`)}
              onChange={(chosen) => {
                put({ account: accountFrom("mapping", setup.mappings.find((m) => m.mapping_id === chosen)) });
              }}
            />
            {said(problems, `${at}/account/keys`) !== undefined && (
              <Text size="sm" c="red">
                {said(problems, `${at}/account/keys`)}
              </Text>
            )}
            {(mapping?.keys ?? []).map((meaning, k) => (
              <ExprInput
                key={k}
                id={`${id}-key-${String(k)}`}
                label={t("definitionBuilder.key", { n: k + 1, meaning })}
                value={ref.keys[k]}
                fields={fields}
                onValidity={onValidity}
                error={said(problems, `${at}/account/keys/${String(k)}`)}
                onChange={(expr) => {
                  if (expr !== null) put({ account: { ...ref, keys: mapping?.keys.map((_, j) => (j === k ? expr : (ref.keys[j] ?? UNWRITTEN))) ?? [] } });
                }}
              />
            ))}
          </Stack>
        ) : (
          <Select
            id={`${id}-account`}
            label={t("definitionBuilder.account")}
            data={accounts}
            value={ref.account === "" ? null : ref.account}
            searchable
            required
            limit={50}
            nothingFoundMessage={t("mappingBuilder.noAccount")}
            error={ref.account === "" ? undefined : said(problems, `${at}/account/account`)}
            onChange={(code) => {
              put({ account: { account: code ?? "", mapping: null, keys: [] } });
            }}
          />
        )}
        <ExprInput
          id={`${id}-amount`}
          label={t("definitionBuilder.amount")}
          description={t("definitionBuilder.amountHelp")}
          value={line.amount}
          fields={fields}
          onValidity={onValidity}
          error={said(problems, `${at}/amount`)}
          onChange={(amount) => {
            if (amount !== null) put({ amount });
          }}
        />
        <ExprInput
          id={`${id}-condition`}
          label={t("definitionBuilder.lineCondition")}
          description={t("definitionBuilder.lineConditionHelp")}
          value={line.condition}
          optional
          fields={fields}
          onValidity={onValidity}
          onChange={(condition) => {
            put({ condition });
          }}
        />
        {(setup.dimensions?.dimensions.length ?? 0) > 0 && (
          <Stack gap="xs">
            <Text size="sm" fw={600}>
              {t("definitionBuilder.dimensions")}
            </Text>
            <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
              {(setup.dimensions?.dimensions ?? []).map((d) => (
                <ExprInput
                  key={d.code}
                  id={`${id}-dimension-${d.code}`}
                  label={required.has(d.code) ? t("definitionBuilder.dimensionRequired", { name: d.name }) : d.name}
                  value={line.dimensions[d.code] ?? null}
                  optional
                  fields={fields}
                  onValidity={onValidity}
                  error={said(problems, `${at}/dimensions/${d.code}`)}
                  onChange={(expr) => {
                    const others = Object.entries(line.dimensions).filter(([code]) => code !== d.code);
                    put({ dimensions: Object.fromEntries(expr === null ? others : [...others, [d.code, expr]]) });
                  }}
                />
              ))}
            </SimpleGrid>
          </Stack>
        )}
        <ExprInput
          id={`${id}-description`}
          label={t("definitionBuilder.lineDescription")}
          value={line.description}
          optional
          fields={fields}
          onValidity={onValidity}
          onChange={(description) => {
            put({ description });
          }}
        />
      </Stack>
    </Panel>
  );
}
