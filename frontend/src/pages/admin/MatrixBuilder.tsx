// The approval matrix built on screen (Stage 16a): the amounts from which levels 2 and 3 approve, in each functional
// currency; the routing rules, which may also ask for an amount and header values (the workflow scenarios' other
// fields); the risk score's weights and bands; reminders; and the journals that may skip approval. The specification
// is beside them as JSON (BuilderFrame). The server checks the draft on save as any other.

import {
  ActionIcon,
  Button,
  Group,
  NumberInput,
  Paper,
  SegmentedControl,
  Stack,
  Switch,
  TagsInput,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useState } from "react";
import { useNavigate } from "react-router";

import { newId } from "../../api/ids";
import { useConfigChanges, useConfigs, useSetup } from "../../api/queries";
import type { ConfigVersion } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { t, type MessageKey } from "../../i18n/i18n";
import {
  RISK_FACTORS,
  asMatrix,
  newRule,
  ruleProblems,
  thresholdProblems,
  type MatrixSpec,
  type RoutingRuleSpec,
  type ThresholdSpec,
} from "../../journals/specs";
import { Add, TrashCan } from "../../ui/icons";
import { Panel, type Crumb } from "../../ui/page";
import { BuilderFrame } from "../matching/BuilderFrame";

const MONO = { input: { fontFamily: "var(--mantine-font-family-monospace)" } };
const whole = (value: number | string, fallback: number): number => (typeof value === "number" ? value : fallback);

export function MatrixBuilder({ start, effective: startEffective, configId, editing, crumbs }: {
  start: unknown;
  effective: string;
  configId: string | undefined;
  editing?: ConfigVersion;
  crumbs: Crumb[];
}) {
  const navigate = useNavigate();
  const workspace = useWorkspace();
  const setup = useSetup(workspace.entity);
  const templates = useConfigs("journal-templates");
  const { save } = useConfigChanges("approval-matrices");
  const [spec, setSpec] = useState<MatrixSpec>(() => asMatrix(start));
  const [effective, setEffective] = useState(startEffective);
  const [key] = useState(newId);
  const set = (change: Partial<MatrixSpec>) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  const title =
    editing !== undefined
      ? t("editor.config.edit", { id: editing.config_id, version: editing.version })
      : configId !== undefined
        ? t("editor.config.next", { id: configId })
        : t("matrixBuilder.newTitle");
  const accounts = (setup.data?.chart.accounts ?? []).map((a) => ({ value: a.code, label: `${a.code} ${a.name}` }));
  const choices = {
    accounts,
    templates: [...new Set((templates.data?.items ?? []).map((v) => v.config_id))],
    currencies: Object.keys(setup.data?.currency_exponents ?? {}).sort(),
    entities: workspace.entities,
  };
  return (
    <BuilderFrame
      id="matrix"
      title={title}
      crumbs={[...crumbs, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asMatrix(read));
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
              `/admin/configurations/approval-matrices/${encodeURIComponent(saved.config_id)}?version=${String(saved.version)}`,
            );
          },
        });
      }}
    >
      <Panel title={t("matrixBuilder.general")}>
        <Group align="flex-start" grow>
          <TextInput
            id="matrix-id"
            label={t("matrixBuilder.id")}
            value={spec.matrix_id}
            styles={MONO}
            required
            disabled={configId !== undefined}
            onChange={(event) => {
              set({ matrix_id: event.currentTarget.value.trim() });
            }}
          />
          <TextInput
            id="matrix-effective"
            type="date"
            label={t("editor.config.effective")}
            description={t("editor.config.effectiveHelp")}
            value={effective}
            onChange={(event) => {
              setEffective(event.currentTarget.value);
            }}
          />
        </Group>
      </Panel>
      <Thresholds
        rows={spec.thresholds}
        currencies={choices.currencies}
        onChange={(thresholds) => {
          set({ thresholds });
        }}
      />
      <Rules
        rules={spec.rules}
        choices={choices}
        onChange={(rules) => {
          set({ rules });
        }}
      />
      <Risk spec={spec} set={set} accounts={accounts} />
      <Panel title={t("matrixBuilder.reminders")}>
        <Group align="flex-start" grow>
          {(["first_after_hours", "repeat_every_hours", "escalate_after"] as const).map((field) => (
            <NumberInput
              key={field}
              id={`matrix-${field}`}
              label={t(`matrixBuilder.reminder.${field}`)}
              min={1}
              max={field === "escalate_after" ? 20 : 720}
              allowDecimal={false}
              value={spec.reminders[field]}
              onChange={(value) => {
                set({ reminders: { ...spec.reminders, [field]: whole(value, spec.reminders[field]) } });
              }}
            />
          ))}
        </Group>
      </Panel>
      <Panel title={t("matrixBuilder.bypass")}>
        <Stack gap="sm">
          <Text size="sm" c="dimmed">
            {t("matrixBuilder.bypassHelp")}
          </Text>
          <Switch
            id="matrix-bypass-recurring"
            label={t("matrixBuilder.bypassRecurring")}
            checked={spec.bypass.recurring}
            onChange={(event) => {
              set({ bypass: { ...spec.bypass, recurring: event.currentTarget.checked } });
            }}
          />
          <Switch
            id="matrix-bypass-reversals"
            label={t("matrixBuilder.bypassReversals")}
            checked={spec.bypass.reversals}
            onChange={(event) => {
              set({ bypass: { ...spec.bypass, reversals: event.currentTarget.checked } });
            }}
          />
          <Switch
            id="matrix-bypass-rules"
            label={t("matrixBuilder.bypassRules")}
            checked={spec.bypass.rules}
            onChange={(event) => {
              set({ bypass: { ...spec.bypass, rules: event.currentTarget.checked } });
            }}
          />
          <CurrencyAmounts
            id="matrix-bypass-cap"
            label="matrixBuilder.bypassCaps"
            amounts={spec.bypass.up_to_minor}
            currencies={choices.currencies}
            onChange={(up_to_minor) => {
              set({ bypass: { ...spec.bypass, up_to_minor } });
            }}
          />
        </Stack>
      </Panel>
    </BuilderFrame>
  );
}

function Thresholds({ rows, currencies, onChange }: {
  rows: ThresholdSpec[];
  currencies: string[];
  onChange: (rows: ThresholdSpec[]) => void;
}) {
  const problems = thresholdProblems(rows);
  const put = (i: number, change: Partial<ThresholdSpec>) => {
    onChange(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
  };
  return (
    <Panel title={t("matrixBuilder.thresholds")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("matrixBuilder.thresholdsHelp")}
        </Text>
        {rows.map((row, i) => {
          const problem = problems.get(i);
          return (
            <Group key={i} gap="sm" align="flex-start">
              <TextInput
                id={`matrix-threshold-currency-${String(i)}`}
                label={t("matrixBuilder.currency", { n: i + 1 })}
                value={row.currency}
                styles={MONO}
                w={120}
                list={currencies.length > 0 ? "matrix-currencies" : undefined}
                error={problem === "currency" || problem === "twice" ? t(`matrixBuilder.problem.${problem}`) : undefined}
                onChange={(event) => {
                  put(i, { currency: event.currentTarget.value.trim().toUpperCase() });
                }}
              />
              <NumberInput
                id={`matrix-threshold-level2-${String(i)}`}
                label={t("matrixBuilder.level2From", { n: i + 1 })}
                min={1}
                allowDecimal={false}
                thousandSeparator=","
                value={Number(row.level_2_from_minor)}
                onChange={(value) => {
                  put(i, { level_2_from_minor: BigInt(whole(value, 1)) });
                }}
              />
              <NumberInput
                id={`matrix-threshold-level3-${String(i)}`}
                label={t("matrixBuilder.level3From", { n: i + 1 })}
                min={1}
                allowDecimal={false}
                thousandSeparator=","
                value={Number(row.level_3_from_minor)}
                error={problem === "order" ? t("matrixBuilder.problem.order") : undefined}
                onChange={(value) => {
                  put(i, { level_3_from_minor: BigInt(whole(value, 1)) });
                }}
              />
              <ActionIcon
                variant="subtle"
                color="red"
                size="lg"
                mt={24}
                disabled={rows.length === 1}
                aria-label={t("matrixBuilder.removeThreshold", { currency: row.currency || String(i + 1) })}
                onClick={() => {
                  onChange(rows.filter((_, j) => j !== i));
                }}
              >
                <TrashCan size={16} />
              </ActionIcon>
            </Group>
          );
        })}
        <datalist id="matrix-currencies">
          {currencies.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
        <Group>
          <Button
            variant="default"
            leftSection={<Add size={16} />}
            onClick={() => {
              onChange([...rows, { currency: "", level_2_from_minor: 1n, level_3_from_minor: 1n }]);
            }}
          >
            {t("matrixBuilder.addThreshold")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

interface Choices {
  accounts: { value: string; label: string }[];
  templates: string[];
  currencies: string[];
  entities: string[];
}

function Rules({ rules, choices, onChange }: {
  rules: RoutingRuleSpec[];
  choices: Choices;
  onChange: (rules: RoutingRuleSpec[]) => void;
}) {
  const problems = ruleProblems(rules);
  const put = (i: number, change: Partial<RoutingRuleSpec>) => {
    onChange(rules.map((r, j) => (j === i ? { ...r, ...change } : r)));
  };
  const move = (i: number, by: number) => {
    const next = [...rules];
    const [moved] = next.splice(i, 1);
    if (moved !== undefined) next.splice(i + by, 0, moved);
    onChange(next);
  };
  return (
    <Panel title={t("matrixBuilder.rules")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("matrixBuilder.rulesHelp")}
        </Text>
        {rules.length === 0 && <Text size="sm">{t("matrixBuilder.noRules")}</Text>}
        {rules.map((rule, i) => {
          const problem = problems.get(i);
          const name = rule.rule_id || String(i + 1);
          const id = `matrix-rule-${String(i)}`;
          return (
            <Paper key={i} withBorder radius="md" p="md" component="section" aria-labelledby={`${id}-title`}>
              <Stack gap="xs">
                <Group justify="space-between" wrap="nowrap">
                  <Title order={3} fz={15} fw={650} id={`${id}-title`}>
                    {t("matrixBuilder.ruleTitle", { position: i + 1, name })}
                  </Title>
                  <Group gap={4} wrap="nowrap">
                    <Button
                      size="compact-sm"
                      variant="subtle"
                      disabled={i === 0}
                      aria-label={t("matching.builder.moveUp", { name })}
                      onClick={() => {
                        move(i, -1);
                      }}
                    >
                      {t("matching.builder.up")}
                    </Button>
                    <Button
                      size="compact-sm"
                      variant="subtle"
                      disabled={i === rules.length - 1}
                      aria-label={t("matching.builder.moveDown", { name })}
                      onClick={() => {
                        move(i, 1);
                      }}
                    >
                      {t("matching.builder.down")}
                    </Button>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label={t("matrixBuilder.removeRule", { name })}
                      onClick={() => {
                        onChange(rules.filter((_, j) => j !== i));
                      }}
                    >
                      <TrashCan size={16} />
                    </ActionIcon>
                  </Group>
                </Group>
                <Group align="flex-start" grow>
                  <TextInput
                    id={`${id}-id`}
                    label={t("matrixBuilder.ruleId")}
                    value={rule.rule_id}
                    styles={MONO}
                    required
                    error={problem === "id" || problem === "twice" ? t(`matrixBuilder.problem.rule.${problem}`) : undefined}
                    onChange={(event) => {
                      put(i, { rule_id: event.currentTarget.value.trim() });
                    }}
                  />
                  <Stack gap={4}>
                    <Text size="sm" fw={500} id={`${id}-levels`}>
                      {t("matrixBuilder.minLevels")}
                    </Text>
                    <SegmentedControl
                      aria-labelledby={`${id}-levels`}
                      data={["1", "2", "3"]}
                      value={String(rule.min_levels)}
                      onChange={(value) => {
                        put(i, { min_levels: value === "1" ? 1 : value === "3" ? 3 : 2 });
                      }}
                      style={{ alignSelf: "flex-start" }}
                    />
                  </Stack>
                </Group>
                <Group align="flex-start" grow>
                  <TagsInput
                    id={`${id}-entities`}
                    label={t("matrixBuilder.entities")}
                    data={choices.entities}
                    value={rule.entities}
                    onChange={(entities) => {
                      put(i, { entities });
                    }}
                  />
                  <TagsInput
                    id={`${id}-templates`}
                    label={t("matrixBuilder.templates")}
                    data={choices.templates}
                    value={rule.templates}
                    onChange={(templates) => {
                      put(i, { templates });
                    }}
                  />
                  <TagsInput
                    id={`${id}-accounts`}
                    label={t("matrixBuilder.accounts")}
                    data={choices.accounts}
                    value={rule.accounts}
                    onChange={(accounts) => {
                      put(i, { accounts });
                    }}
                  />
                </Group>
                <CurrencyAmounts
                  id={`${id}-amount`}
                  label="matrixBuilder.amountFrom"
                  amounts={rule.amount_from_minor}
                  currencies={choices.currencies}
                  error={problem === "currency" ? t("matrixBuilder.problem.rule.currency") : undefined}
                  onChange={(amount_from_minor) => {
                    put(i, { amount_from_minor });
                  }}
                />
                <HeaderConditions
                  id={`${id}-header`}
                  header={rule.header}
                  error={problem === "headerColumn" || problem === "headerValues"
                    ? t(`matrixBuilder.problem.rule.${problem}`)
                    : undefined}
                  onChange={(header) => {
                    put(i, { header });
                  }}
                />
              </Stack>
            </Paper>
          );
        })}
        <Group>
          <Button
            variant="default"
            leftSection={<Add size={16} />}
            disabled={rules.length >= 200}
            onClick={() => {
              onChange([...rules, newRule()]);
            }}
          >
            {t("matrixBuilder.addRule")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

/** Amounts by currency, in minor units: a rule's "from" amounts, or the bypass caps. */
function CurrencyAmounts({ id, label, amounts, currencies, error, onChange }: {
  id: string;
  label: MessageKey;
  amounts: Record<string, number>;
  currencies: string[];
  error?: string | undefined;
  onChange: (amounts: Record<string, number>) => void;
}) {
  const rows = Object.entries(amounts);
  const write = (next: [string, number][]) => {
    onChange(Object.fromEntries(next));
  };
  return (
    <Stack gap={6}>
      <Text size="sm" fw={500}>
        {t(label)}
      </Text>
      {rows.length === 0 && (
        <Text size="sm" c="dimmed">
          {t("matrixBuilder.noAmounts")}
        </Text>
      )}
      {rows.map(([currency, amount], i) => (
        <Group key={i} gap="sm" align="flex-end">
          <TextInput
            id={`${id}-currency-${String(i)}`}
            label={t("matrixBuilder.currency", { n: i + 1 })}
            value={currency}
            styles={MONO}
            w={120}
            error={i === 0 ? error : undefined}
            onChange={(event) => {
              const next = event.currentTarget.value.trim().toUpperCase();
              write(rows.map(([c, a], j) => (j === i ? [next, a] : [c, a])));
            }}
          />
          <NumberInput
            id={`${id}-minor-${String(i)}`}
            label={t("matrixBuilder.amountMinor", { n: i + 1 })}
            min={1}
            allowDecimal={false}
            thousandSeparator=","
            value={amount}
            onChange={(value) => {
              write(rows.map(([c, a], j) => (j === i ? [c, whole(value, a)] : [c, a])));
            }}
          />
          <ActionIcon
            variant="subtle"
            color="red"
            size="lg"
            aria-label={t("matrixBuilder.removeAmount", { currency: currency || String(i + 1) })}
            onClick={() => {
              write(rows.filter((_, j) => j !== i));
            }}
          >
            <TrashCan size={16} />
          </ActionIcon>
        </Group>
      ))}
      <Group>
        <Button
          variant="default"
          size="xs"
          leftSection={<Add size={14} />}
          disabled={rows.some(([c]) => c === "")}
          onClick={() => {
            write([...rows, [currencies.find((c) => !(c in amounts)) ?? "", 1]]);
          }}
        >
          {t("matrixBuilder.addAmount")}
        </Button>
      </Group>
    </Stack>
  );
}

/** A rule's header conditions: a header column, and the values that make the rule apply. */
function HeaderConditions({ id, header, error, onChange }: {
  id: string;
  header: Record<string, string[]>;
  error?: string | undefined;
  onChange: (header: Record<string, string[]>) => void;
}) {
  const rows = Object.entries(header);
  const write = (next: [string, string[]][]) => {
    onChange(Object.fromEntries(next));
  };
  return (
    <Stack gap={6}>
      <Text size="sm" fw={500}>
        {t("matrixBuilder.header")}
      </Text>
      {rows.length === 0 && (
        <Text size="sm" c="dimmed">
          {t("matrixBuilder.noHeader")}
        </Text>
      )}
      {rows.map(([column, values], i) => (
        <Group key={i} gap="sm" align="flex-end">
          <TextInput
            id={`${id}-column-${String(i)}`}
            label={t("matrixBuilder.headerColumn", { n: i + 1 })}
            value={column}
            styles={MONO}
            w={200}
            error={i === 0 ? error : undefined}
            onChange={(event) => {
              const next = event.currentTarget.value.trim();
              write(rows.map(([c, v], j) => (j === i ? [next, v] : [c, v])));
            }}
          />
          <TagsInput
            id={`${id}-values-${String(i)}`}
            label={t("matrixBuilder.headerValues", { n: i + 1 })}
            value={values}
            maxTags={100}
            style={{ flex: 1 }}
            onChange={(next) => {
              write(rows.map(([c, v], j) => (j === i ? [c, next] : [c, v])));
            }}
          />
          <ActionIcon
            variant="subtle"
            color="red"
            size="lg"
            aria-label={t("matrixBuilder.removeHeader", { column: column || String(i + 1) })}
            onClick={() => {
              write(rows.filter((_, j) => j !== i));
            }}
          >
            <TrashCan size={16} />
          </ActionIcon>
        </Group>
      ))}
      <Group>
        <Button
          variant="default"
          size="xs"
          leftSection={<Add size={14} />}
          disabled={rows.length >= 10 || rows.some(([c]) => c === "")}
          onClick={() => {
            write([...rows, ["", []]]);
          }}
        >
          {t("matrixBuilder.addHeader")}
        </Button>
      </Group>
    </Stack>
  );
}

function Risk({ spec, set, accounts }: {
  spec: MatrixSpec;
  set: (change: Partial<MatrixSpec>) => void;
  accounts: { value: string; label: string }[];
}) {
  const risk = spec.risk;
  const put = (change: Partial<MatrixSpec["risk"]>) => {
    set({ risk: { ...risk, ...change } });
  };
  const windows = [
    ["seldom_used_days", 1, 730],
    ["infrequent_preparer_below", 1, 1000],
    ["infrequent_preparer_days", 1, 730],
    ["period_end_days", 0, 15],
    ["thin_description_below", 1, 500],
  ] as const;
  return (
    <Panel title={t("matrixBuilder.risk")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("matrixBuilder.riskHelp")}
        </Text>
        <Group align="flex-start" grow>
          {RISK_FACTORS.map((factor) => (
            <NumberInput
              key={factor}
              id={`matrix-weight-${factor}`}
              label={t(`matrixBuilder.factor.${factor}`)}
              min={0}
              max={100}
              allowDecimal={false}
              value={risk.weights[factor]}
              onChange={(value) => {
                put({ weights: { ...risk.weights, [factor]: whole(value, 0) } });
              }}
            />
          ))}
        </Group>
        <Group align="flex-start" grow>
          <NumberInput
            id="matrix-risk-level2"
            label={t("matrixBuilder.riskLevel2")}
            min={1}
            allowDecimal={false}
            value={risk.level_2_from}
            onChange={(value) => {
              put({ level_2_from: whole(value, risk.level_2_from) });
            }}
          />
          <NumberInput
            id="matrix-risk-level3"
            label={t("matrixBuilder.riskLevel3")}
            min={1}
            allowDecimal={false}
            value={risk.level_3_from}
            error={risk.level_3_from < risk.level_2_from ? t("matrixBuilder.problem.order") : undefined}
            onChange={(value) => {
              put({ level_3_from: whole(value, risk.level_3_from) });
            }}
          />
          <NumberInput
            id="matrix-risk-round"
            label={t("matrixBuilder.roundAmount")}
            min={100}
            allowDecimal={false}
            thousandSeparator=","
            value={Number(risk.round_amount_minor)}
            onChange={(value) => {
              put({ round_amount_minor: BigInt(whole(value, 100_000)) });
            }}
          />
        </Group>
        <Group align="flex-start" grow>
          {windows.map(([field, min, max]) => (
            <NumberInput
              key={field}
              id={`matrix-risk-${field}`}
              label={t(`matrixBuilder.window.${field}`)}
              min={min}
              max={max}
              allowDecimal={false}
              value={risk[field]}
              onChange={(value) => {
                put({ [field]: whole(value, risk[field]) });
              }}
            />
          ))}
        </Group>
        <TagsInput
          id="matrix-sensitive"
          label={t("matrixBuilder.sensitive")}
          data={accounts}
          value={risk.sensitive_accounts}
          onChange={(sensitive_accounts) => {
            put({ sensitive_accounts });
          }}
        />
      </Stack>
    </Panel>
  );
}
