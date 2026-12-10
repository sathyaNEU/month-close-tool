// A journal template built on screen (Stage 16a): its general fields, its header and line columns, the accounts its
// journals may use and its limits, with the specification as JSON beside them, as the matching builders have it
// (BuilderFrame). The server checks the draft on save as any other; saving never activates anything.

import {
  ActionIcon,
  Button,
  Checkbox,
  Group,
  MultiSelect,
  NumberInput,
  Paper,
  Select,
  Stack,
  Switch,
  TagsInput,
  Text,
  Textarea,
  TextInput,
  Title,
} from "@mantine/core";
import { useState } from "react";
import { useNavigate } from "react-router";

import { newId } from "../../api/ids";
import { useConfigChanges, useSetup } from "../../api/queries";
import type { ConfigVersion } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { t } from "../../i18n/i18n";
import {
  ACCOUNT_TYPES,
  COLUMN_TYPES,
  RESERVED_HEADER,
  RESERVED_LINE,
  asTemplate,
  columnProblems,
  newColumn,
  slugOk,
  type ColumnSpec,
  type TemplateSpec,
} from "../../journals/specs";
import { Add, TrashCan } from "../../ui/icons";
import { Panel, type Crumb } from "../../ui/page";
import { BuilderFrame } from "../matching/BuilderFrame";

const MONO = { input: { fontFamily: "var(--mantine-font-family-monospace)" } };

export function TemplateBuilder({ start, effective: startEffective, configId, editing, crumbs }: {
  start: unknown;
  effective: string;
  configId: string | undefined;
  editing?: ConfigVersion;
  crumbs: Crumb[];
}) {
  const navigate = useNavigate();
  const workspace = useWorkspace();
  const setup = useSetup(workspace.entity); // the chart's accounts and the currencies, offered as choices
  const { save } = useConfigChanges("journal-templates");
  const [spec, setSpec] = useState<TemplateSpec>(() => asTemplate(start));
  const [effective, setEffective] = useState(startEffective);
  const [key] = useState(newId); // one key for this draft: saving again can't make a second one
  const set = (change: Partial<TemplateSpec>) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  const title =
    editing !== undefined
      ? t("editor.config.edit", { id: editing.config_id, version: editing.version })
      : configId !== undefined
        ? t("editor.config.next", { id: configId })
        : t("templateBuilder.newTitle");
  const accounts = (setup.data?.chart.accounts ?? []).map((a) => ({ value: a.code, label: `${a.code} ${a.name}` }));
  const currencies = Object.keys(setup.data?.currency_exponents ?? {}).sort();
  return (
    <BuilderFrame
      id="template"
      title={title}
      crumbs={[...crumbs, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asTemplate(read));
      }}
      unreadable={0}
      saving={save.isPending}
      error={save.error}
      saveLabel={t(editing !== undefined ? "matching.builder.saveDraft" : "matching.builder.save")}
      onSave={(body) => {
        const change = { body: { effective_from: effective, spec: body } };
        save.mutate(editing !== undefined ? { ...change, editing } : { ...change, configId, key }, {
          onSuccess: (saved) => {
            void navigate(
              `/admin/configurations/journal-templates/${encodeURIComponent(saved.config_id)}?version=${String(saved.version)}`,
            );
          },
        });
      }}
    >
      <Panel title={t("templateBuilder.general")}>
        <Stack gap="sm">
          <Group align="flex-start" grow>
            <TextInput
              id="template-id"
              label={t("templateBuilder.id")}
              description={t("templateBuilder.idHelp")}
              value={spec.template_id}
              styles={MONO}
              required
              disabled={configId !== undefined}
              error={spec.template_id !== "" && !slugOk(spec.template_id) ? t("templateBuilder.problem.slug") : undefined}
              onChange={(event) => {
                set({ template_id: event.currentTarget.value.trim() });
              }}
            />
            <TextInput
              id="template-name"
              label={t("templateBuilder.name")}
              value={spec.name}
              required
              maxLength={200}
              onChange={(event) => {
                set({ name: event.currentTarget.value });
              }}
            />
            <TextInput
              id="template-effective"
              type="date"
              label={t("editor.config.effective")}
              description={t("editor.config.effectiveHelp")}
              value={effective}
              onChange={(event) => {
                setEffective(event.currentTarget.value);
              }}
            />
          </Group>
          <Textarea
            id="template-description"
            label={t("templateBuilder.description")}
            value={spec.description}
            maxLength={1000}
            autosize
            minRows={2}
            onChange={(event) => {
              set({ description: event.currentTarget.value });
            }}
          />
        </Stack>
      </Panel>
      <Columns
        which="header"
        columns={spec.header_columns}
        reserved={RESERVED_HEADER}
        onChange={(header_columns) => {
          set({ header_columns });
        }}
      />
      <Columns
        which="line"
        columns={spec.line_columns}
        reserved={RESERVED_LINE}
        onChange={(line_columns) => {
          set({ line_columns });
        }}
      />
      <Panel title={t("templateBuilder.accounts")}>
        <Stack gap="sm">
          <Text size="sm" c="dimmed">
            {t("templateBuilder.accountsHelp")}
          </Text>
          <MultiSelect
            id="template-account-types"
            label={t("templateBuilder.accountTypes")}
            data={ACCOUNT_TYPES.map((a) => ({ value: a, label: t(`templateBuilder.accountType.${a}`) }))}
            value={spec.allowed_accounts.account_types}
            onChange={(values) => {
              const account_types = ACCOUNT_TYPES.filter((a) => values.includes(a));
              set({ allowed_accounts: { ...spec.allowed_accounts, account_types } });
            }}
          />
          <TagsInput
            id="template-codes"
            label={t("templateBuilder.codes")}
            description={t("templateBuilder.codesHelp")}
            data={accounts}
            value={spec.allowed_accounts.codes}
            maxTags={1000}
            onChange={(codes) => {
              set({ allowed_accounts: { ...spec.allowed_accounts, codes } });
            }}
          />
          <Ranges
            ranges={spec.allowed_accounts.ranges}
            onChange={(ranges) => {
              set({ allowed_accounts: { ...spec.allowed_accounts, ranges } });
            }}
          />
        </Stack>
      </Panel>
      <Panel title={t("templateBuilder.limits")}>
        <Stack gap="sm">
          <Group align="flex-start" grow>
            <NumberInput
              id="template-max-lines"
              label={t("templateBuilder.maxLines")}
              min={2}
              max={10_000}
              allowDecimal={false}
              value={spec.max_lines}
              onChange={(value) => {
                set({ max_lines: typeof value === "number" ? value : 500 });
              }}
            />
            <NumberInput
              id="template-min-description"
              label={t("templateBuilder.minDescription")}
              min={1}
              max={500}
              allowDecimal={false}
              value={spec.min_description_length}
              onChange={(value) => {
                set({ min_description_length: typeof value === "number" ? value : 1 });
              }}
            />
            <NumberInput
              id="template-attachment"
              label={t("templateBuilder.attachmentFrom")}
              description={t("templateBuilder.attachmentFromHelp")}
              min={0}
              allowDecimal={false}
              thousandSeparator=","
              value={spec.attachment_required_from_minor === null ? "" : Number(spec.attachment_required_from_minor)}
              onChange={(value) => {
                set({ attachment_required_from_minor: typeof value === "number" ? BigInt(value) : null });
              }}
            />
          </Group>
          <TagsInput
            id="template-currencies"
            label={t("templateBuilder.currencies")}
            description={t("templateBuilder.currenciesHelp")}
            data={currencies}
            value={spec.currencies}
            maxTags={40}
            onChange={(values) => {
              set({ currencies: values.map((v) => v.trim().toUpperCase()) });
            }}
          />
          <Switch
            id="template-auto-reverse"
            label={t("templateBuilder.autoReverse")}
            description={t("templateBuilder.autoReverseHelp")}
            checked={spec.auto_reverse}
            onChange={(event) => {
              set({ auto_reverse: event.currentTarget.checked });
            }}
          />
        </Stack>
      </Panel>
    </BuilderFrame>
  );
}

function Columns({ which, columns, reserved, onChange }: {
  which: "header" | "line";
  columns: ColumnSpec[];
  reserved: ReadonlySet<string>;
  onChange: (columns: ColumnSpec[]) => void;
}) {
  const problems = columnProblems(columns, reserved);
  const put = (i: number, change: Partial<ColumnSpec>) => {
    onChange(columns.map((c, j) => (j === i ? { ...c, ...change } : c)));
  };
  const move = (i: number, by: number) => {
    const next = [...columns];
    const [moved] = next.splice(i, 1);
    if (moved !== undefined) next.splice(i + by, 0, moved);
    onChange(next);
  };
  return (
    <Panel title={t(`templateBuilder.${which}Columns`)}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t(`templateBuilder.${which}ColumnsHelp`)}
        </Text>
        {columns.length === 0 && <Text size="sm">{t("templateBuilder.noColumns")}</Text>}
        {columns.map((column, i) => {
          const problem = problems.get(i);
          const name = column.label || column.column_id || String(i + 1);
          const id = `template-${which}-${String(i)}`;
          return (
            <Paper key={i} withBorder radius="md" p="md" component="section" aria-labelledby={`${id}-title`}>
              <Stack gap="xs">
                <Group justify="space-between" wrap="nowrap">
                  <Title order={3} fz={15} fw={650} id={`${id}-title`}>
                    {t("templateBuilder.columnTitle", { position: i + 1, name })}
                  </Title>
                  <Group gap={4} wrap="nowrap">
                    <Button size="compact-sm" variant="subtle" disabled={i === 0}
                      aria-label={t("matching.builder.moveUp", { name })} onClick={() => { move(i, -1); }}>
                      {t("matching.builder.up")}
                    </Button>
                    <Button size="compact-sm" variant="subtle" disabled={i === columns.length - 1}
                      aria-label={t("matching.builder.moveDown", { name })} onClick={() => { move(i, 1); }}>
                      {t("matching.builder.down")}
                    </Button>
                    <ActionIcon variant="subtle" color="red" aria-label={t("templateBuilder.removeColumn", { name })}
                      onClick={() => { onChange(columns.filter((_, j) => j !== i)); }}>
                      <TrashCan size={16} />
                    </ActionIcon>
                  </Group>
                </Group>
                <Group align="flex-start" grow>
                  <TextInput
                    id={`${id}-id`}
                    label={t("templateBuilder.columnId")}
                    value={column.column_id}
                    styles={MONO}
                    required
                    error={problem === "id" || problem === "reserved" || problem === "twice"
                      ? t(`templateBuilder.problem.${problem}`) : undefined}
                    onChange={(event) => { put(i, { column_id: event.currentTarget.value.trim() }); }}
                  />
                  <TextInput
                    id={`${id}-label`}
                    label={t("templateBuilder.columnLabel")}
                    value={column.label}
                    required
                    maxLength={100}
                    error={problem === "label" ? t("templateBuilder.problem.label") : undefined}
                    onChange={(event) => { put(i, { label: event.currentTarget.value }); }}
                  />
                  <Select
                    id={`${id}-type`}
                    label={t("templateBuilder.columnType")}
                    data={COLUMN_TYPES.map((type) => ({ value: type, label: t(`templateBuilder.type.${type}`) }))}
                    value={column.data_type}
                    allowDeselect={false}
                    onChange={(value) => {
                      const data_type = COLUMN_TYPES.find((ct) => ct === value);
                      if (data_type === undefined) return;
                      const numeric = data_type === "decimal" || data_type === "integer";
                      put(i, {
                        data_type,
                        ...(data_type === "string" ? {} : { allowed_values: [], max_length: 500 }),
                        ...(numeric ? {} : { non_negative: false }),
                      });
                    }}
                  />
                </Group>
                <Group gap="lg">
                  <Checkbox label={t("templateBuilder.required")} checked={column.required}
                    onChange={(event) => { put(i, { required: event.currentTarget.checked }); }} />
                  <Checkbox label={t("templateBuilder.readOnly")} checked={column.read_only}
                    onChange={(event) => { put(i, { read_only: event.currentTarget.checked }); }} />
                  {(column.data_type === "decimal" || column.data_type === "integer") && (
                    <Checkbox label={t("templateBuilder.nonNegative")} checked={column.non_negative}
                      onChange={(event) => { put(i, { non_negative: event.currentTarget.checked }); }} />
                  )}
                </Group>
                <Group align="flex-start" grow>
                  <TextInput
                    id={`${id}-default`}
                    label={t("templateBuilder.default")}
                    description={t("templateBuilder.defaultHelp")}
                    value={column.default ?? ""}
                    maxLength={4000}
                    error={problem === "default" ? t("templateBuilder.problem.default") : undefined}
                    onChange={(event) => {
                      const value = event.currentTarget.value;
                      put(i, { default: value === "" ? null : value });
                    }}
                  />
                  {column.data_type === "string" && (
                    <NumberInput
                      id={`${id}-length`}
                      label={t("templateBuilder.maxLength")}
                      min={1}
                      max={4000}
                      allowDecimal={false}
                      value={column.max_length}
                      onChange={(value) => { put(i, { max_length: typeof value === "number" ? value : 500 }); }}
                    />
                  )}
                </Group>
                {column.data_type === "string" && (
                  <TagsInput
                    id={`${id}-values`}
                    label={t("templateBuilder.allowedValues")}
                    description={t("templateBuilder.allowedValuesHelp")}
                    value={column.allowed_values}
                    maxTags={500}
                    onChange={(allowed_values) => { put(i, { allowed_values }); }}
                  />
                )}
              </Stack>
            </Paper>
          );
        })}
        <Group>
          <Button
            variant="default"
            leftSection={<Add size={16} />}
            disabled={columns.length >= 40}
            onClick={() => {
              onChange([...columns, newColumn()]);
            }}
          >
            {t(`templateBuilder.add${which === "header" ? "Header" : "Line"}Column`)}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

function Ranges({ ranges, onChange }: {
  ranges: { first: string; last: string }[];
  onChange: (ranges: { first: string; last: string }[]) => void;
}) {
  const put = (i: number, change: Partial<{ first: string; last: string }>) => {
    onChange(ranges.map((r, j) => (j === i ? { ...r, ...change } : r)));
  };
  return (
    <Stack gap="xs">
      <Text size="sm" fw={500}>
        {t("templateBuilder.ranges")}
      </Text>
      {ranges.map((range, i) => (
        <Group key={i} gap="sm" align="flex-end">
          <TextInput
            id={`template-range-first-${String(i)}`}
            label={t("templateBuilder.rangeFirst", { n: i + 1 })}
            value={range.first}
            styles={MONO}
            w={160}
            error={range.first !== "" && range.last !== "" && range.first > range.last ? t("templateBuilder.problem.range") : undefined}
            onChange={(event) => { put(i, { first: event.currentTarget.value.trim() }); }}
          />
          <TextInput
            id={`template-range-last-${String(i)}`}
            label={t("templateBuilder.rangeLast", { n: i + 1 })}
            value={range.last}
            styles={MONO}
            w={160}
            onChange={(event) => { put(i, { last: event.currentTarget.value.trim() }); }}
          />
          <ActionIcon variant="subtle" color="red" size="lg" aria-label={t("templateBuilder.removeRange", { n: i + 1 })}
            onClick={() => { onChange(ranges.filter((_, j) => j !== i)); }}>
            <TrashCan size={16} />
          </ActionIcon>
        </Group>
      ))}
      <Group>
        <Button variant="default" size="xs" leftSection={<Add size={14} />} disabled={ranges.length >= 100}
          onClick={() => { onChange([...ranges, { first: "", last: "" }]); }}>
          {t("templateBuilder.addRange")}
        </Button>
      </Group>
    </Stack>
  );
}
