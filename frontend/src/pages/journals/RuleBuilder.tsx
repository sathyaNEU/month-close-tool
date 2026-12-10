// A journal rule built on screen (Stage 16b-3, ADR-0041): what it reads (a match set's differences or open items, or
// a reconciliation's adjustments), the journal it makes of each (its template, owner, header values and two lines with
// the chart's accounts and required dimensions), how its journals are dated and whether they are posted directly,
// with the specification as JSON beside them (BuilderFrame). Saving makes a draft, which goes through maker-checker;
// the server checks the rule against the live configuration as it does any other.

import { Alert, Group, List, NumberInput, Radio, Select, Stack, Text, Textarea, TextInput, Button, ActionIcon } from "@mantine/core";
import { useState } from "react";
import { useNavigate } from "react-router";

import { newId } from "../../api/ids";
import { useConfigChanges, useMatchSetLibrary, useProfileChoices, useSetup } from "../../api/queries";
import type { ConfigVersion, JournalSetup } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { PersonName } from "../../components/common";
import { amountInput, currencyExponent, parseAmount } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import {
  PERIODS,
  POSTINGS,
  SIDES,
  SOURCE_KINDS,
  asRuleSpec,
  ruleSpecProblems,
  sourceOf,
  type RuleLineSpec,
  type RuleSpec,
  type SourceKind,
} from "../../journals/ruleSpecs";
import { slugOk } from "../../journals/specs";
import { Add, TrashCan } from "../../ui/icons";
import { Panel, type Crumb } from "../../ui/page";
import { BuilderFrame } from "../matching/BuilderFrame";
import { allowedAccounts, requiredDimensions, templateOf } from "./editorModel";

const MONO = { input: { fontFamily: "var(--mantine-font-family-monospace)" } };
/** ``values`` with ``key`` set to ``value``, or without ``key`` when ``value`` is empty. */
const withValue = (values: Record<string, string>, key: string, value: string | null): Record<string, string> =>
  value === null || value === ""
    ? Object.fromEntries(Object.entries(values).filter(([k]) => k !== key))
    : { ...values, [key]: value };
type Template = JournalSetup["templates"][number]["template"];

export function RuleBuilder({ start, effective: startEffective, configId, editing, crumbs }: {
  start: unknown;
  effective: string;
  configId: string | undefined;
  editing?: ConfigVersion;
  crumbs: Crumb[];
}) {
  const navigate = useNavigate();
  const workspace = useWorkspace();
  const { save } = useConfigChanges("journal-rules");
  const [spec, setSpec] = useState<RuleSpec>(() => {
    const read = asRuleSpec(start);
    return read.entity_id === "" && workspace.entity !== undefined ? { ...read, entity_id: workspace.entity } : read;
  });
  const [effective, setEffective] = useState(startEffective);
  const [key] = useState(newId); // one key for this draft: saving again can't make a second one
  const set = (change: Partial<RuleSpec>) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  const setup = useSetup(spec.entity_id === "" ? undefined : spec.entity_id);
  const template = templateOf(setup.data, spec.template_id);
  const problems = ruleSpecProblems(spec);
  const title =
    editing !== undefined
      ? t("editor.config.edit", { id: editing.config_id, version: editing.version })
      : configId !== undefined
        ? t("editor.config.next", { id: configId })
        : t("ruleBuilder.newTitle");
  const entities = workspace.entitiesWhere("config.author");
  return (
    <BuilderFrame
      id="rule"
      title={title}
      crumbs={[...crumbs, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asRuleSpec(read));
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
              `/admin/configurations/journal-rules/${encodeURIComponent(saved.config_id)}?version=${String(saved.version)}`,
            );
          },
        });
      }}
    >
      <Panel title={t("ruleBuilder.general")}>
        <Stack gap="sm">
          <Group align="flex-start" grow>
            <TextInput
              id="rule-id"
              label={t("ruleBuilder.id")}
              description={t("ruleBuilder.idHelp")}
              value={spec.rule_id}
              styles={MONO}
              required
              disabled={configId !== undefined}
              error={spec.rule_id !== "" && !slugOk(spec.rule_id) ? t("templateBuilder.problem.slug") : undefined}
              onChange={(event) => {
                set({ rule_id: event.currentTarget.value.trim() });
              }}
            />
            <TextInput
              id="rule-name"
              label={t("ruleBuilder.name")}
              value={spec.name}
              required
              maxLength={200}
              onChange={(event) => {
                set({ name: event.currentTarget.value });
              }}
            />
            <TextInput
              id="rule-effective"
              type="date"
              label={t("editor.config.effective")}
              description={t("editor.config.effectiveHelp")}
              value={effective}
              onChange={(event) => {
                setEffective(event.currentTarget.value);
              }}
            />
          </Group>
          <Group align="flex-start" grow>
            <Select
              id="rule-entity"
              label={t("ruleBuilder.entity")}
              description={t("ruleBuilder.entityHelp")}
              data={[...new Set([...entities, ...(spec.entity_id === "" ? [] : [spec.entity_id])])].sort()}
              value={spec.entity_id === "" ? null : spec.entity_id}
              required
              allowDeselect={false}
              comboboxProps={{ withinPortal: true }}
              onChange={(value) => {
                set({ entity_id: value ?? "" });
              }}
            />
            <Stack gap={4}>
              <TextInput
                id="rule-owner"
                label={t("ruleBuilder.owner")}
                description={t("ruleBuilder.ownerHelp")}
                value={spec.owner}
                required
                maxLength={255}
                onChange={(event) => {
                  set({ owner: event.currentTarget.value.trim() });
                }}
              />
              {spec.owner !== "" && (
                <Text size="xs" c="dimmed">
                  <PersonName id={spec.owner} />
                </Text>
              )}
            </Stack>
            <Select
              id="rule-template"
              label={t("ruleBuilder.template")}
              description={t("ruleBuilder.templateHelp")}
              data={(setup.data?.templates ?? []).map((tv) => ({
                value: tv.template.template_id,
                label: `${tv.template.name} (${tv.template.template_id})`,
              }))}
              value={spec.template_id === "" ? null : spec.template_id}
              required
              searchable
              allowDeselect={false}
              nothingFoundMessage={t("ruleBuilder.noTemplate")}
              comboboxProps={{ withinPortal: true }}
              onChange={(value) => {
                set({ template_id: value ?? "", header: {} });
              }}
            />
          </Group>
          <Textarea
            id="rule-description"
            label={t("ruleBuilder.description")}
            description={t("ruleBuilder.descriptionHelp")}
            value={spec.description}
            required
            maxLength={400}
            autosize
            minRows={2}
            onChange={(event) => {
              set({ description: event.currentTarget.value });
            }}
          />
        </Stack>
      </Panel>
      <SourcePanel spec={spec} set={set} />
      <Panel title={t("ruleBuilder.journal")}>
        <Stack gap="md">
          <Text size="sm" c="dimmed">
            {t("ruleBuilder.journalHelp")}
          </Text>
          {template !== undefined && template.header_columns.length > 0 && (
            <Group align="flex-start" grow>
              {template.header_columns.map((column) => (
                <ColumnValue
                  key={column.column_id}
                  id={`rule-header-${column.column_id}`}
                  column={column}
                  value={spec.header[column.column_id] ?? ""}
                  onChange={(value) => {
                    set({ header: withValue(spec.header, column.column_id, value) });
                  }}
                />
              ))}
            </Group>
          )}
          {setup.data !== undefined && (
            <>
              <LineFields
                id="rule-amount"
                title={t("ruleBuilder.amountLine")}
                help={t("ruleBuilder.amountLineHelp")}
                line={spec.amount_line}
                setup={setup.data}
                template={template}
                entity={spec.entity_id}
                onChange={(amount_line) => {
                  set({ amount_line });
                }}
              />
              <LineFields
                id="rule-balancing"
                title={t("ruleBuilder.balancingLine")}
                help={t("ruleBuilder.balancingLineHelp")}
                line={spec.balancing_line}
                setup={setup.data}
                template={template}
                entity={spec.entity_id}
                onChange={(balancing_line) => {
                  set({ balancing_line });
                }}
              />
            </>
          )}
        </Stack>
      </Panel>
      <Panel title={t("ruleBuilder.dating")}>
        <Group align="flex-start" grow>
          <Radio.Group
            id="rule-period"
            label={t("ruleBuilder.period")}
            description={t("ruleBuilder.periodHelp")}
            value={spec.period}
            onChange={(value) => {
              set({ period: PERIODS.find((p) => p === value) ?? "source_date" });
            }}
          >
            <Stack gap={6} mt={6}>
              {PERIODS.map((p) => (
                <Radio
                  key={p}
                  value={p}
                  label={t(`rules.period.${p}`)}
                  disabled={p === "reconciliation_period" && spec.source.kind !== "reconciliation_adjustments"}
                />
              ))}
            </Stack>
          </Radio.Group>
          <Radio.Group
            id="rule-posting"
            label={t("ruleBuilder.posting")}
            description={t("ruleBuilder.postingHelp")}
            value={spec.posting}
            onChange={(value) => {
              set({ posting: POSTINGS.find((p) => p === value) ?? "review" });
            }}
          >
            <Stack gap={6} mt={6}>
              {POSTINGS.map((p) => (
                <Radio key={p} value={p} label={t(`rules.posting.${p}`)} />
              ))}
            </Stack>
          </Radio.Group>
        </Group>
      </Panel>
      {problems.length > 0 && (
        <Alert color="orange" variant="light" title={t("ruleBuilder.problems")}>
          <List size="sm" spacing={4}>
            {problems.map((problem) => (
              <List.Item key={problem}>{t(`ruleBuilder.problem.${problem}`)}</List.Item>
            ))}
          </List>
        </Alert>
      )}
    </BuilderFrame>
  );
}

/** What the rule reads: its kind, and that kind's match set and side, days and caps, or reconciliation profile. */
function SourcePanel({ spec, set }: { spec: RuleSpec; set: (change: Partial<RuleSpec>) => void }) {
  const library = useMatchSetLibrary();
  const profiles = useProfileChoices();
  const source = spec.source;
  const sets = (library.data?.items ?? []).filter((card) => spec.entity_id === "" || card.entity_ids.includes(spec.entity_id));
  const chosen = sets.find((card) => source.kind !== "reconciliation_adjustments" && card.match_set_id === source.match_set_id);
  const offered = profiles.filter((p) => p.entities.length === 0 || p.entities.includes(spec.entity_id));
  return (
    <Panel title={t("ruleBuilder.source")}>
      <Stack gap="sm">
        <Radio.Group
          id="rule-source-kind"
          label={t("ruleBuilder.sourceKind")}
          value={source.kind}
          onChange={(value) => {
            const kind: SourceKind = SOURCE_KINDS.find((k) => k === value) ?? "match_differences";
            const period = kind !== "reconciliation_adjustments" && spec.period === "reconciliation_period" ? "source_date" : spec.period;
            set({ source: sourceOf(kind, source), period });
          }}
        >
          <Stack gap={6} mt={6}>
            {SOURCE_KINDS.map((k) => (
              <Radio key={k} value={k} label={t(`ruleBuilder.kind.${k}`)} />
            ))}
          </Stack>
        </Radio.Group>
        {source.kind === "reconciliation_adjustments" ? (
          <Select
            id="rule-profile"
            label={t("ruleBuilder.profile")}
            description={t("ruleBuilder.profileHelp")}
            data={[
              ...offered.map((p) => ({ value: p.profile_id, label: `${p.name} (${p.profile_id})` })),
              ...(source.profile_id !== "" && !offered.some((p) => p.profile_id === source.profile_id)
                ? [{ value: source.profile_id, label: source.profile_id }]
                : []),
            ]}
            value={source.profile_id === "" ? null : source.profile_id}
            searchable
            allowDeselect={false}
            nothingFoundMessage={t("ruleBuilder.noProfile")}
            comboboxProps={{ withinPortal: true }}
            onChange={(value) => {
              set({ source: { ...source, profile_id: value ?? "" } });
            }}
          />
        ) : (
          <Select
            id="rule-match-set"
            label={t("ruleBuilder.matchSet")}
            description={t("ruleBuilder.matchSetHelp")}
            data={[
              ...sets.map((card) => ({ value: card.match_set_id, label: `${card.name} (${card.match_set_id})` })),
              ...(source.match_set_id !== "" && chosen === undefined
                ? [{ value: source.match_set_id, label: source.match_set_id }]
                : []),
            ]}
            value={source.match_set_id === "" ? null : source.match_set_id}
            searchable
            allowDeselect={false}
            nothingFoundMessage={t("ruleBuilder.noMatchSet")}
            comboboxProps={{ withinPortal: true }}
            onChange={(value) => {
              set({ source: { ...source, match_set_id: value ?? "" } });
            }}
          />
        )}
        {source.kind === "match_open_items" && (
          <Stack gap="sm">
            <Group align="flex-start" grow>
              <Select
                id="rule-side"
                label={t("ruleBuilder.side")}
                description={t("ruleBuilder.sideHelp")}
                data={SIDES.map((side) => ({
                  value: side,
                  label: chosen?.sources.find((s) => s.startsWith(`${side}:`)) ?? side,
                }))}
                value={source.side}
                allowDeselect={false}
                comboboxProps={{ withinPortal: true }}
                onChange={(value) => {
                  set({ source: { ...source, side: SIDES.find((s) => s === value) ?? "a" } });
                }}
              />
              <NumberInput
                id="rule-days"
                label={t("ruleBuilder.days")}
                description={t("ruleBuilder.daysHelp")}
                min={1}
                max={3650}
                allowDecimal={false}
                value={source.older_than_days}
                onChange={(value) => {
                  set({ source: { ...source, older_than_days: typeof value === "number" ? value : 0 } });
                }}
              />
            </Group>
            <Caps
              caps={source.up_to_minor}
              onChange={(up_to_minor) => {
                set({ source: { ...source, up_to_minor } });
              }}
            />
          </Stack>
        )}
      </Stack>
    </Panel>
  );
}

/** An open-items rule's caps per currency, in each currency's major units on screen and minor units in the rule. */
function Caps({ caps, onChange }: { caps: Record<string, number>; onChange: (caps: Record<string, number>) => void }) {
  const [rows, setRows] = useState(() =>
    Object.entries(caps).map(([currency, amount]) => ({
      key: newId(),
      currency,
      amount: amountInput(BigInt(amount), currencyExponent(currency)),
    })),
  );
  const publish = (next: typeof rows) => {
    setRows(next);
    const out: Record<string, number> = {};
    for (const row of next) {
      const minor = parseAmount(row.amount, currencyExponent(row.currency));
      out[row.currency] = minor === null ? 0 : Number(minor);
    }
    onChange(out);
  };
  return (
    <Stack gap={6}>
      <Text size="sm" fw={500}>
        {t("ruleBuilder.caps")}
      </Text>
      <Text size="xs" c="dimmed">
        {t("ruleBuilder.capsHelp")}
      </Text>
      {rows.map((row, i) => (
        <Group key={row.key} gap="sm" align="flex-end" wrap="nowrap">
          <TextInput
            id={`rule-cap-${String(i)}-currency`}
            label={t("ruleBuilder.capCurrency", { n: i + 1 })}
            value={row.currency}
            maxLength={3}
            w={120}
            styles={MONO}
            onChange={(event) => {
              const currency = event.currentTarget.value.toUpperCase();
              publish(rows.map((r) => (r.key === row.key ? { ...r, currency } : r)));
            }}
          />
          <TextInput
            id={`rule-cap-${String(i)}-amount`}
            label={t("ruleBuilder.capAmount", { n: i + 1 })}
            value={row.amount}
            w={180}
            inputMode="decimal"
            onChange={(event) => {
              const amount = event.currentTarget.value;
              publish(rows.map((r) => (r.key === row.key ? { ...r, amount } : r)));
            }}
          />
          <ActionIcon
            variant="subtle"
            color="gray"
            size="lg"
            aria-label={t("ruleBuilder.removeCap", { n: i + 1 })}
            onClick={() => {
              publish(rows.filter((r) => r.key !== row.key));
            }}
          >
            <TrashCan size={16} />
          </ActionIcon>
        </Group>
      ))}
      <Group>
        <Button
          variant="subtle"
          size="xs"
          leftSection={<Add size={14} />}
          onClick={() => {
            publish([...rows, { key: newId(), currency: "", amount: "" }]);
          }}
        >
          {t("ruleBuilder.addCap")}
        </Button>
      </Group>
    </Stack>
  );
}

type Column = Template["header_columns"][number];

function ColumnValue({ id, column, value, onChange }: {
  id: string;
  column: Column;
  value: string;
  onChange: (value: string) => void;
}) {
  if (column.allowed_values.length > 0) {
    return (
      <Select
        id={id}
        label={column.label}
        data={column.allowed_values}
        value={value === "" ? null : value}
        clearable
        comboboxProps={{ withinPortal: true }}
        onChange={(chosen) => {
          onChange(chosen ?? "");
        }}
      />
    );
  }
  return (
    <TextInput
      id={id}
      label={column.label}
      value={value}
      maxLength={column.max_length}
      onChange={(event) => {
        onChange(event.currentTarget.value);
      }}
    />
  );
}

/** One of the rule's two lines: its account from the template's, the dimensions the chart asks of it, and the
 * template's line values. */
function LineFields({ id, title, help, line, setup, template, entity, onChange }: {
  id: string;
  title: string;
  help: string;
  line: RuleLineSpec;
  setup: JournalSetup;
  template: Template | undefined;
  entity: string;
  onChange: (line: RuleLineSpec) => void;
}) {
  const accounts = allowedAccounts(setup, template, entity);
  const account = setup.chart.accounts.find((a) => a.code === line.account);
  const choices = [
    ...accounts.map((a) => ({ value: a.code, label: `${a.code} ${a.name}` })),
    ...(line.account !== "" && !accounts.some((a) => a.code === line.account) ? [{ value: line.account, label: line.account }] : []),
  ];
  return (
    <Stack gap="xs">
      <Text size="sm" fw={600}>
        {title}
      </Text>
      <Text size="xs" c="dimmed">
        {help}
      </Text>
      <Group align="flex-start" grow>
        <Select
          id={`${id}-account`}
          label={t("ruleBuilder.account")}
          data={choices}
          value={line.account === "" ? null : line.account}
          searchable
          allowDeselect={false}
          nothingFoundMessage={t("editor.noAccount")}
          comboboxProps={{ withinPortal: true }}
          onChange={(code) => {
            onChange({ ...line, account: code ?? "", dimensions: {} });
          }}
        />
        {requiredDimensions(setup, account).map((d) =>
          d.open_values ? (
            <TextInput
              key={d.code}
              id={`${id}-dim-${d.code}`}
              label={d.name}
              value={line.dimensions[d.code] ?? ""}
              onChange={(event) => {
                const value = event.currentTarget.value;
                onChange({ ...line, dimensions: { ...line.dimensions, [d.code]: value } });
              }}
            />
          ) : (
            <Select
              key={d.code}
              id={`${id}-dim-${d.code}`}
              label={d.name}
              data={d.values.filter((v) => v.status === "active").map((v) => ({ value: v.code, label: `${v.code} ${v.name}` }))}
              value={line.dimensions[d.code] ?? null}
              searchable
              comboboxProps={{ withinPortal: true }}
              onChange={(value) => {
                onChange({ ...line, dimensions: withValue(line.dimensions, d.code, value) });
              }}
            />
          ),
        )}
      </Group>
      {template !== undefined && template.line_columns.length > 0 && (
        <Group align="flex-start" grow>
          {template.line_columns.map((column) => (
            <ColumnValue
              key={column.column_id}
              id={`${id}-col-${column.column_id}`}
              column={column}
              value={line.values[column.column_id] ?? ""}
              onChange={(value) => {
                onChange({ ...line, values: withValue(line.values, column.column_id, value) });
              }}
            />
          ))}
        </Group>
      )}
    </Stack>
  );
}
