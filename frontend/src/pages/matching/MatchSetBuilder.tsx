// The match set builder (Stage 15c): a match set built on screen, a new one, the next version of one, or a draft being
// edited. Its parts are forms (general details, the sources and their scopes, the pass rules in order with their
// conditions, the timing rules, owners and schedule); its specification as JSON is one tab away. Saving makes a draft,
// which the server checks and lists the problems of; activating it still goes through maker-checker.
//
// Rules, conditions, grouping keys and timing rules are keyed by their place: the place is what identifies one while
// it is being built, and every input follows its values when the rules move.

import {
  Accordion,
  ActionIcon,
  Alert,
  Badge,
  Button,
  Checkbox,
  Group,
  MultiSelect,
  NumberInput,
  Paper,
  Select,
  SimpleGrid,
  Stack,
  TagsInput,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";

import { newId } from "../../api/ids";
import { useConfigChanges, useConfigs, useConfigVersion, useMatchingCatalog } from "../../api/queries";
import type { ConfigVersion, MatchingCatalog } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, ProblemNotice } from "../../components/common";
import { type MessageKey, t } from "../../i18n/i18n";
import {
  ENTITY,
  freeRuleId,
  manySide,
  newRule,
  ownersProblem,
  slugProblem,
  timingOnSide,
  withKind,
  withPolicy,
  withSides,
} from "../../matching/builder";
import { reasonProblem, withReasonCodes } from "../../matching/commands";
import { calendarProblem, ConditionEditor, newCondition } from "../../matching/ConditionEditor";
import { ExprInput } from "../../matching/ExprInput";
import {
  asMatchSet,
  DEFAULT_MANUAL,
  WORKSPACE_FIELDS,
  type CommandName,
  type ManualMatchSpec,
  type MatchSetSpec,
  type PassRule,
  type Role,
  type TimingRule,
} from "../../matching/spec";
import { Add, TrashCan } from "../../ui/icons";
import { Panel } from "../../ui/page";
import { BuilderFrame, useUnreadable, type Validity } from "./BuilderFrame";
import { MATCHING } from "./shared";

const ROLES: readonly Role[] = ["a", "b", "c"];
const MONO = { input: { fontFamily: "var(--mantine-font-family-monospace)" } };
const today = (): string => new Date().toISOString().slice(0, 10);
const usualConditions = (left: Role, right: Role) => [
  newCondition("key_equals", left, right),
  newCondition("amount", left, right),
  newCondition("currency", left, right),
];

function blank(entity: string | undefined): MatchSetSpec {
  return {
    match_set_id: "",
    name: "",
    kind: "matching",
    entity_ids: entity === undefined ? [] : [entity],
    sources: [
      { role: "a", source_id: "", scope: null },
      { role: "b", source_id: "", scope: null },
    ],
    pass_rules: [newRule(1, ["a", "b"], usualConditions("a", "b"))],
    timing_rules: [],
    owners: { preparer: "", reviewer: "" },
    schedule: { mode: "manual", at_utc: null },
  };
}

export function NewMatchSet() {
  const workspace = useWorkspace();
  const [start] = useState(() => blank(workspace.entity));
  return <Builder start={start} effective={today()} configId={undefined} />;
}

export function NextMatchSetVersion() {
  const { configId = "" } = useParams();
  const [params] = useSearchParams();
  const from = useConfigVersion("match-sets", configId, Number(params.get("from") ?? 0));
  if (from.isPending) return <Loading />;
  if (from.isError) return <ProblemNotice error={from.error} onRetry={() => void from.refetch()} />;
  return <Builder start={asMatchSet(from.data.spec)} effective={today()} configId={configId} />;
}

export function EditMatchSetVersion() {
  const { configId = "" } = useParams();
  const [params] = useSearchParams();
  const editing = useConfigVersion("match-sets", configId, Number(params.get("version") ?? 0));
  if (editing.isPending) return <Loading />;
  if (editing.isError) return <ProblemNotice error={editing.error} onRetry={() => void editing.refetch()} />;
  return (
    <Builder
      start={asMatchSet(editing.data.spec)}
      effective={editing.data.effective_from}
      configId={configId}
      editing={editing.data}
    />
  );
}

type Setter = (change: Partial<MatchSetSpec>) => void;

function Builder({ start, effective: startEffective, configId, editing }: {
  start: MatchSetSpec;
  effective: string;
  configId: string | undefined;
  editing?: ConfigVersion;
}) {
  const navigate = useNavigate();
  const workspace = useWorkspace();
  const catalog = useMatchingCatalog();
  const sources = useConfigs("data-sources");
  const { save } = useConfigChanges("match-sets");
  const [spec, setSpec] = useState(start);
  const [effective, setEffective] = useState(startEffective);
  const [unreadable, onValidity] = useUnreadable();
  const [key] = useState(newId); // one key for this draft: saving again can't make a second one
  if (catalog.isPending || sources.isPending) return <Loading />;
  if (catalog.isError) return <ProblemNotice error={catalog.error} onRetry={() => void catalog.refetch()} />;
  if (sources.isError) return <ProblemNotice error={sources.error} onRetry={() => void sources.refetch()} />;
  const title =
    editing !== undefined
      ? t("matching.builder.editTitle", { name: spec.name || editing.config_id, version: editing.version })
      : configId !== undefined
        ? t("matching.builder.nextTitle", { name: spec.name || configId })
        : t("matching.builder.newTitle");
  const set: Setter = (change) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  const bound = spec.sources.map((s) => s.role);
  return (
    <BuilderFrame
      id="match-set"
      title={title}
      crumbs={[MATCHING, { label: t("nav.matchSets"), to: "/matching/sets" }, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asMatchSet(read));
      }}
      unreadable={unreadable}
      saving={save.isPending}
      error={save.error}
      saveLabel={t(editing !== undefined ? "matching.builder.saveDraft" : "matching.builder.save")}
      onSave={(body) => {
        const change = { body: { effective_from: effective, spec: body } };
        save.mutate(editing !== undefined ? { ...change, editing } : { ...change, configId, key }, {
          onSuccess: (saved) => {
            void navigate(`/admin/configurations/match-sets/${encodeURIComponent(saved.config_id)}?version=${String(saved.version)}`);
          },
        });
      }}
    >
      <General
        spec={spec}
        set={set}
        effective={effective}
        setEffective={setEffective}
        fixedId={configId !== undefined}
        entities={workspace.entities}
      />
      <Sources
        spec={spec}
        set={set}
        catalog={catalog.data}
        options={sources.data.items.map((s) => s.config_id)}
        onValidity={onValidity}
      />
      <Rules spec={spec} set={set} catalog={catalog.data} bound={bound} onValidity={onValidity} />
      <Timing spec={spec} set={set} catalog={catalog.data} bound={bound} onValidity={onValidity} />
      <Owners spec={spec} set={set} />
      <ByHand spec={spec} set={set} />
      <Reasons spec={spec} set={set} />
      <WorkspaceColumnsPanel spec={spec} set={set} />
    </BuilderFrame>
  );
}

function General({ spec, set, effective, setEffective, fixedId, entities }: {
  spec: MatchSetSpec;
  set: Setter;
  effective: string;
  setEffective: (day: string) => void;
  fixedId: boolean;
  entities: readonly string[];
}) {
  const badEntities = spec.entity_ids.filter((e) => !ENTITY.test(e));
  return (
    <Panel title={t("matching.builder.general")}>
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <TextInput
          id="match-set-id"
          label={t("matching.builder.id")}
          description={t("matching.builder.idHelp")}
          value={spec.match_set_id}
          disabled={fixedId}
          required
          error={slugProblem(spec.match_set_id)}
          styles={MONO}
          onChange={(event) => {
            set({ match_set_id: event.currentTarget.value.trim().toLowerCase() });
          }}
        />
        <TextInput
          id="match-set-name"
          label={t("matching.builder.name")}
          value={spec.name}
          required
          maxLength={200}
          onChange={(event) => {
            set({ name: event.currentTarget.value });
          }}
        />
        <TagsInput
          id="match-set-entities"
          label={t("matching.builder.entities")}
          description={t("matching.builder.entitiesHelp")}
          data={[...entities]}
          value={spec.entity_ids}
          required
          error={badEntities.length > 0 ? t("matching.builder.entityForm", { entities: badEntities.join(", ") }) : undefined}
          onChange={(values) => {
            set({ entity_ids: [...new Set(values.map((v) => v.trim().toUpperCase()))] });
          }}
        />
        <Select
          id="match-set-kind"
          label={t("matching.builder.kind")}
          data={[
            { value: "matching", label: t("matching.kind.matching") },
            { value: "intercompany", label: t("matching.kind.intercompany") },
          ]}
          value={spec.kind}
          allowDeselect={false}
          onChange={(kind) => {
            set({ kind: kind === "intercompany" ? "intercompany" : "matching" });
          }}
        />
        <TextInput
          id="match-set-effective"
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

function Sources({ spec, set, catalog, options, onValidity }: {
  spec: MatchSetSpec;
  set: Setter;
  catalog: MatchingCatalog;
  options: string[];
  onValidity: Validity;
}) {
  const fields = (role: Role) => catalog.item_fields.map((f) => `${role}.${f.name}`);
  const unbound = ROLES.filter((r) => !spec.sources.some((s) => s.role === r));
  return (
    <Panel
      title={t("matching.set.sources")}
      action={
        unbound.length > 0 && (
          <Button
            variant="default"
            leftSection={<Add size={16} />}
            onClick={() => {
              set({ sources: [...spec.sources, { role: unbound[0] ?? "c", source_id: "", scope: null }] });
            }}
          >
            {t("matching.builder.addSource")}
          </Button>
        )
      }
    >
      <Stack gap="sm">
        {spec.sources.map((binding, i) => (
          <Paper key={binding.role} withBorder radius="md" p="sm">
            <Group align="flex-start" wrap="nowrap" gap="md">
              <Badge variant="light" radius="sm" tt="none" mt={30} style={{ flexShrink: 0 }}>
                {t("matching.set.role", { role: binding.role })}
              </Badge>
              <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm" style={{ flex: 1 }}>
                <Select
                  id={`source-${binding.role}-id`}
                  label={t("matching.builder.dataSource", { role: binding.role })}
                  data={options}
                  searchable
                  required
                  nothingFoundMessage={t("matching.builder.noSource")}
                  value={binding.source_id === "" ? null : binding.source_id}
                  onChange={(sourceId) => {
                    const next = [...spec.sources];
                    next[i] = { ...binding, source_id: sourceId ?? "" };
                    set({ sources: next });
                  }}
                />
                <ExprInput
                  id={`source-${binding.role}-scope`}
                  label={t("matching.builder.scope", { role: binding.role })}
                  description={t("matching.builder.scopeHelp")}
                  value={binding.scope}
                  optional
                  fields={fields(binding.role)}
                  onValidity={onValidity}
                  onChange={(scope) => {
                    const next = [...spec.sources];
                    next[i] = { ...binding, scope };
                    set({ sources: next });
                  }}
                />
              </SimpleGrid>
              {spec.sources.length > 1 && (
                <ActionIcon
                  variant="subtle"
                  color="red"
                  mt={30}
                  aria-label={t("matching.builder.removeSource", { role: binding.role })}
                  onClick={() => {
                    set({ sources: spec.sources.filter((_, j) => j !== i) });
                  }}
                >
                  <TrashCan size={16} />
                </ActionIcon>
              )}
            </Group>
          </Paper>
        ))}
      </Stack>
    </Panel>
  );
}

function Rules({ spec, set, catalog, bound, onValidity }: {
  spec: MatchSetSpec;
  set: Setter;
  catalog: MatchingCatalog;
  bound: Role[];
  onValidity: Validity;
}) {
  const rules = spec.pass_rules;
  const put = (i: number, rule: PassRule) => {
    const next = [...rules];
    next[i] = rule;
    set({ pass_rules: next });
  };
  const move = (i: number, by: number) => {
    const next = [...rules];
    const [rule] = next.splice(i, 1);
    if (rule !== undefined) next.splice(i + by, 0, rule);
    set({ pass_rules: next });
  };
  return (
    <Panel
      title={t("matching.set.rules")}
      action={
        <Button
          variant="default"
          leftSection={<Add size={16} />}
          disabled={rules.length >= 50}
          onClick={() => {
            const left = bound[0] ?? "a";
            const right = bound[1] ?? "b";
            const rule = newRule(rules.length + 1, [left, right], usualConditions(left, right));
            set({ pass_rules: [...rules, { ...rule, rule_id: freeRuleId(spec, "rule") }] });
          }}
        >
          {t("matching.builder.addRule")}
        </Button>
      }
    >
      <Stack gap="md">
        {rules.map((rule, i) => (
          <RuleEditor
            key={i}
            rule={rule}
            position={i + 1}
            count={rules.length}
            catalog={catalog}
            bound={bound}
            onValidity={onValidity}
            onChange={(next) => {
              put(i, next);
            }}
            onMove={(by) => {
              move(i, by);
            }}
            onRemove={() => {
              set({ pass_rules: rules.filter((_, j) => j !== i) });
            }}
          />
        ))}
      </Stack>
    </Panel>
  );
}

const LIMITS = ["max_candidates_per_item", "max_block_pairs", "subset_max_candidates", "work_budget"] as const;
const LIMIT_RANGE: Record<(typeof LIMITS)[number], { min: number; max: number }> = {
  max_candidates_per_item: { min: 1, max: 1000 },
  max_block_pairs: { min: 1, max: 100_000_000 },
  subset_max_candidates: { min: 2, max: 24 },
  work_budget: { min: 1, max: 16_777_216 },
};

function RuleEditor({ rule, position, count, catalog, bound, onValidity, onChange, onMove, onRemove }: {
  rule: PassRule;
  position: number;
  count: number;
  catalog: MatchingCatalog;
  bound: Role[];
  onValidity: Validity;
  onChange: (rule: PassRule) => void;
  onMove: (by: number) => void;
  onRemove: () => void;
}) {
  const id = `rule-${String(position)}`;
  const single = rule.kind === "self_net";
  const left = rule.sides[0] ?? "a";
  const right = single ? left : (rule.sides[1] ?? "b");
  const many = manySide(rule.kind, rule.sides);
  const kinds = catalog.rule_kinds.map((k) => ({
    value: k.kind,
    label: k.stand_in ? k.kind : t("matching.builder.notStandIn", { kind: k.kind }),
  }));
  const standIn = catalog.rule_kinds.find((k) => k.kind === rule.kind)?.stand_in ?? false;
  const sideOptions = (bound.length > 0 ? bound : ROLES).map((r) => ({ value: r, label: t("matching.set.role", { role: r }) }));
  const name = rule.name || rule.rule_id;
  return (
    <Paper withBorder radius="md" p="md" component="section" aria-labelledby={`${id}-title`}>
      <Stack gap="sm">
        <Group justify="space-between" wrap="nowrap">
          <Title order={3} fz={15} fw={650} id={`${id}-title`}>
            {t("matching.set.ruleTitle", { position, name })}
          </Title>
          <Group gap={4} wrap="nowrap">
            <Button
              size="compact-sm"
              variant="subtle"
              disabled={position === 1}
              aria-label={t("matching.builder.moveUp", { name })}
              onClick={() => {
                onMove(-1);
              }}
            >
              {t("matching.builder.up")}
            </Button>
            <Button
              size="compact-sm"
              variant="subtle"
              disabled={position === count}
              aria-label={t("matching.builder.moveDown", { name })}
              onClick={() => {
                onMove(1);
              }}
            >
              {t("matching.builder.down")}
            </Button>
            <ActionIcon
              variant="subtle"
              color="red"
              disabled={count === 1}
              aria-label={t("matching.builder.removeRule", { name })}
              onClick={onRemove}
            >
              <TrashCan size={16} />
            </ActionIcon>
          </Group>
        </Group>
        {!standIn && (
          <Alert color="yellow" variant="light">
            {t("matching.builder.notStandInHelp", { kind: rule.kind })}
          </Alert>
        )}
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="sm">
          <TextInput
            id={`${id}-id`}
            label={t("matching.builder.ruleId")}
            value={rule.rule_id}
            required
            error={slugProblem(rule.rule_id)}
            styles={MONO}
            onChange={(e) => {
              onChange({ ...rule, rule_id: e.currentTarget.value.trim().toLowerCase() });
            }}
          />
          <TextInput
            id={`${id}-name`}
            label={t("matching.builder.name")}
            value={rule.name}
            required
            maxLength={200}
            onChange={(e) => {
              onChange({ ...rule, name: e.currentTarget.value });
            }}
          />
          <Select
            id={`${id}-kind`}
            label={t("matching.builder.ruleKind")}
            data={kinds}
            value={rule.kind}
            allowDeselect={false}
            onChange={(kind) => {
              if (kind !== null && kind !== rule.kind) onChange(withKind(rule, kind, bound));
            }}
          />
          <Select
            id={`${id}-from`}
            label={t(single ? "matching.builder.side" : "matching.builder.from")}
            data={sideOptions}
            value={left}
            allowDeselect={false}
            onChange={(role) => {
              if (role === null || role === left) return;
              onChange(withSides(rule, single ? [role] : role === right ? [right, left] : [role, right]));
            }}
          />
          {!single && (
            <Select
              id={`${id}-to`}
              label={t("matching.builder.to")}
              data={sideOptions}
              value={right}
              allowDeselect={false}
              onChange={(role) => {
                if (role === null || role === right) return;
                onChange(withSides(rule, role === left ? [right, left] : [left, role]));
              }}
            />
          )}
          <Select
            id={`${id}-outcome`}
            label={t("matching.builder.outcome")}
            data={catalog.outcomes.map((o) => ({ value: o, label: t(`matching.outcome.${o}` as MessageKey) }))}
            value={rule.outcome}
            allowDeselect={false}
            onChange={(outcome) => {
              if (outcome !== null) onChange(withPolicy(rule, { outcome }));
            }}
          />
          <Select
            id={`${id}-ambiguity`}
            label={t("matching.builder.ambiguity")}
            data={catalog.ambiguity.map((a) => ({ value: a, label: t(`matching.ambiguity.${a}` as MessageKey) }))}
            value={rule.ambiguity}
            allowDeselect={false}
            onChange={(ambiguity) => {
              if (ambiguity !== null) onChange(withPolicy(rule, { ambiguity }));
            }}
          />
          <Checkbox
            id={`${id}-ambiguous-auto`}
            mt={{ base: 0, sm: 30 }}
            label={t("matching.builder.allowAmbiguous")}
            description={t("matching.builder.allowAmbiguousHelp")}
            checked={rule.allow_ambiguous_auto}
            disabled={rule.outcome !== "auto" || rule.ambiguity !== "greedy_total_order"}
            onChange={(e) => {
              onChange({ ...rule, allow_ambiguous_auto: e.currentTarget.checked });
            }}
          />
        </SimpleGrid>
        <Title order={4} fz={14} fw={600} mt="xs">
          {t("matching.builder.conditions")}
        </Title>
        {rule.conditions.map((condition, c) => (
          <ConditionEditor
            key={c}
            id={`${id}-condition-${String(c + 1)}`}
            condition={condition}
            left={left}
            right={right}
            catalog={catalog}
            removable={rule.conditions.length > 1}
            onValidity={onValidity}
            onChange={(next) => {
              const conditions = [...rule.conditions];
              conditions[c] = next;
              onChange({ ...rule, conditions });
            }}
            onRemove={() => {
              onChange({ ...rule, conditions: rule.conditions.filter((_, j) => j !== c) });
            }}
          />
        ))}
        <Group>
          <Button
            variant="subtle"
            leftSection={<Add size={16} />}
            disabled={rule.conditions.length >= 20}
            onClick={() => {
              onChange({ ...rule, conditions: [...rule.conditions, newCondition("key_equals", left, right)] });
            }}
          >
            {t("matching.builder.addCondition")}
          </Button>
        </Group>
        {many !== undefined && (
          <Stack gap="xs">
            <Title order={4} fz={14} fw={600}>
              {t("matching.builder.groupBy", { role: many })}
            </Title>
            <Text size="xs" c="dimmed">
              {t("matching.builder.groupByHelp")}
            </Text>
            {rule.group_by.map((groupKey, g) => (
              <Group key={g} align="flex-end" wrap="nowrap">
                <div style={{ flex: 1 }}>
                  <ExprInput
                    id={`${id}-group-${String(g + 1)}`}
                    label={t("matching.where.groupBy", { n: g + 1 })}
                    value={groupKey}
                    fields={catalog.item_fields.map((f) => `${many}.${f.name}`)}
                    onValidity={onValidity}
                    onChange={(expr) => {
                      if (expr === null) return;
                      const group_by = [...rule.group_by];
                      group_by[g] = expr;
                      onChange({ ...rule, group_by });
                    }}
                  />
                </div>
                <ActionIcon
                  variant="subtle"
                  color="red"
                  mb={4}
                  disabled={rule.group_by.length === 1}
                  aria-label={t("matching.builder.removeGroupBy", { n: g + 1 })}
                  onClick={() => {
                    onChange({ ...rule, group_by: rule.group_by.filter((_, j) => j !== g) });
                  }}
                >
                  <TrashCan size={16} />
                </ActionIcon>
              </Group>
            ))}
            <Group>
              <Button
                variant="subtle"
                leftSection={<Add size={16} />}
                disabled={rule.group_by.length >= 8}
                onClick={() => {
                  onChange({ ...rule, group_by: [...rule.group_by, { col: `${many}.reference` }] });
                }}
              >
                {t("matching.builder.addGroupBy")}
              </Button>
            </Group>
          </Stack>
        )}
        <Accordion variant="contained" radius="md">
          <Accordion.Item value="limits">
            <Accordion.Control>{t("matching.builder.limits")}</Accordion.Control>
            <Accordion.Panel>
              <Text size="xs" c="dimmed" mb="sm">
                {t("matching.builder.limitsHelp")}
              </Text>
              <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="sm">
                {LIMITS.map((limit) => (
                  <NumberInput
                    key={limit}
                    id={`${id}-${limit}`}
                    label={t(`matching.limit.${limit}`)}
                    value={rule.limits[limit]}
                    min={LIMIT_RANGE[limit].min}
                    max={LIMIT_RANGE[limit].max}
                    clampBehavior="strict"
                    allowDecimal={false}
                    allowNegative={false}
                    thousandSeparator=","
                    onChange={(value) => {
                      const n = typeof value === "number" ? value : Number(value) || LIMIT_RANGE[limit].min;
                      onChange({ ...rule, limits: { ...rule.limits, [limit]: n } });
                    }}
                  />
                ))}
              </SimpleGrid>
            </Accordion.Panel>
          </Accordion.Item>
        </Accordion>
      </Stack>
    </Paper>
  );
}

function Timing({ spec, set, catalog, bound, onValidity }: {
  spec: MatchSetSpec;
  set: Setter;
  catalog: MatchingCatalog;
  bound: Role[];
  onValidity: Validity;
}) {
  const put = (i: number, rule: TimingRule) => {
    const next = [...spec.timing_rules];
    next[i] = rule;
    set({ timing_rules: next });
  };
  const sideOptions = (bound.length > 0 ? bound : ROLES).map((r) => ({ value: r, label: t("matching.set.role", { role: r }) }));
  return (
    <Panel
      title={t("matching.set.timing")}
      action={
        <Button
          variant="default"
          leftSection={<Add size={16} />}
          disabled={spec.timing_rules.length >= 20}
          onClick={() => {
            const role = bound[0] ?? "a";
            const rule: TimingRule = {
              rule_id: freeRuleId(spec, "in_transit"),
              role,
              when: { fn: "is_not_null", args: [{ col: `${role}.reference` }] },
              expected_clear_business_days: 3,
              calendar: "",
            };
            set({ timing_rules: [...spec.timing_rules, rule] });
          }}
        >
          {t("matching.builder.addTiming")}
        </Button>
      }
    >
      {spec.timing_rules.length === 0 ? (
        <Text size="sm" c="dimmed">
          {t("matching.builder.noTiming")}
        </Text>
      ) : (
        <Stack gap="sm">
          {spec.timing_rules.map((rule, i) => (
            <Paper key={i} withBorder radius="md" p="sm">
              <Group align="flex-start" wrap="nowrap">
                <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="sm" style={{ flex: 1 }}>
                  <TextInput
                    id={`timing-${String(i + 1)}-id`}
                    label={t("matching.builder.ruleId")}
                    value={rule.rule_id}
                    required
                    error={slugProblem(rule.rule_id)}
                    styles={MONO}
                    onChange={(e) => {
                      put(i, { ...rule, rule_id: e.currentTarget.value.trim().toLowerCase() });
                    }}
                  />
                  <Select
                    id={`timing-${String(i + 1)}-side`}
                    label={t("matching.builder.side")}
                    data={sideOptions}
                    value={rule.role}
                    allowDeselect={false}
                    onChange={(role) => {
                      if (role !== null && role !== rule.role) put(i, timingOnSide(rule, role));
                    }}
                  />
                  <ExprInput
                    id={`timing-${String(i + 1)}-when`}
                    label={t("matching.builder.when")}
                    description={t("matching.builder.whenHelp")}
                    value={rule.when}
                    fields={catalog.item_fields.map((f) => `${rule.role}.${f.name}`)}
                    onValidity={onValidity}
                    onChange={(when) => {
                      if (when !== null) put(i, { ...rule, when });
                    }}
                  />
                  <SimpleGrid cols={2} spacing="sm">
                    <NumberInput
                      id={`timing-${String(i + 1)}-days`}
                      label={t("matching.builder.clearsIn")}
                      value={rule.expected_clear_business_days}
                      min={0}
                      max={60}
                      clampBehavior="strict"
                      allowDecimal={false}
                      allowNegative={false}
                      onChange={(value) => {
                        put(i, { ...rule, expected_clear_business_days: typeof value === "number" ? value : Number(value) || 0 });
                      }}
                    />
                    <TextInput
                      id={`timing-${String(i + 1)}-calendar`}
                      label={t("matching.builder.calendar")}
                      value={rule.calendar}
                      required
                      error={calendarProblem(rule.calendar, catalog.calendar_pattern)}
                      onChange={(e) => {
                        put(i, { ...rule, calendar: e.currentTarget.value.trim().toUpperCase() });
                      }}
                    />
                  </SimpleGrid>
                </SimpleGrid>
                <ActionIcon
                  variant="subtle"
                  color="red"
                  mt={30}
                  aria-label={t("matching.builder.removeTiming", { id: rule.rule_id })}
                  onClick={() => {
                    set({ timing_rules: spec.timing_rules.filter((_, j) => j !== i) });
                  }}
                >
                  <TrashCan size={16} />
                </ActionIcon>
              </Group>
            </Paper>
          ))}
        </Stack>
      )}
    </Panel>
  );
}

function Owners({ spec, set }: { spec: MatchSetSpec; set: Setter }) {
  const problem = ownersProblem(spec.owners.preparer, spec.owners.reviewer);
  return (
    <Panel title={t("matching.builder.ownersAndSchedule")}>
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        <TextInput
          id="match-set-preparer"
          label={t("matching.set.preparer")}
          description={t("matching.builder.ownerHelp")}
          value={spec.owners.preparer}
          required
          error={problem.preparer}
          onChange={(e) => {
            set({ owners: { ...spec.owners, preparer: e.currentTarget.value.trim() } });
          }}
        />
        <TextInput
          id="match-set-reviewer"
          label={t("matching.set.reviewer")}
          description={t("matching.builder.ownerHelp")}
          value={spec.owners.reviewer}
          required
          error={problem.reviewer}
          onChange={(e) => {
            set({ owners: { ...spec.owners, reviewer: e.currentTarget.value.trim() } });
          }}
        />
        <Select
          id="match-set-schedule"
          label={t("matching.set.schedule")}
          data={[
            { value: "manual", label: t("matching.schedule.manual") },
            { value: "daily", label: t("matching.builder.daily") },
          ]}
          value={spec.schedule.mode}
          allowDeselect={false}
          onChange={(mode) => {
            set({
              schedule: mode === "daily" ? { mode: "daily", at_utc: spec.schedule.at_utc ?? "06:00" } : { mode: "manual", at_utc: null },
            });
          }}
        />
        {spec.schedule.mode === "daily" && (
          <TextInput
            id="match-set-at"
            type="time"
            label={t("matching.builder.atUtc")}
            value={spec.schedule.at_utc ?? ""}
            required
            onChange={(e) => {
              set({ schedule: { mode: "daily", at_utc: e.currentTarget.value.slice(0, 5) } });
            }}
          />
        )}
      </SimpleGrid>
    </Panel>
  );
}

/** What a person may match by hand (Stage 15b-2): the largest difference it may leave, in minor units; whether its
 * items are in one currency; and whether every match by hand waits for a second person, or those that leave a
 * difference. */
function ByHand({ spec, set }: { spec: MatchSetSpec; set: Setter }) {
  const limits = spec.manual_match ?? DEFAULT_MANUAL;
  const put = (change: Partial<ManualMatchSpec>) => {
    set({ manual_match: { ...limits, ...change } });
  };
  return (
    <Panel title={t("matching.builder.byHand")}>
      <SimpleGrid cols={{ base: 1, md: 3 }} spacing="md">
        <NumberInput
          id="match-set-max-difference"
          label={t("matching.builder.maxDifference")}
          description={t("matching.builder.maxDifferenceHelp")}
          value={limits.max_difference_minor}
          min={0}
          max={Number.MAX_SAFE_INTEGER}
          allowDecimal={false}
          allowNegative={false}
          onChange={(value) => {
            put({ max_difference_minor: typeof value === "number" ? value : Number(value) || 0 });
          }}
        />
        <Select
          id="match-set-second-person"
          label={t("matching.builder.secondPerson")}
          data={[
            { value: "with_difference", label: t("matching.builder.secondPerson.with_difference") },
            { value: "always", label: t("matching.builder.secondPerson.always") },
          ]}
          value={limits.second_person}
          allowDeselect={false}
          onChange={(value) => {
            put({ second_person: value === "always" ? "always" : "with_difference" });
          }}
        />
        <Checkbox
          id="match-set-one-currency"
          mt="xl"
          label={t("matching.builder.oneCurrency")}
          checked={limits.one_currency}
          onChange={(e) => {
            put({ one_currency: e.currentTarget.checked });
          }}
        />
      </SimpleGrid>
    </Panel>
  );
}

const COMMAND_NAMES: CommandName[] = ["confirm", "reject", "manual_match", "unmatch", "hold", "release"];

/** The reasons people give for their commands, the commands that must give one, and when an open item becomes an
 * exception (Stage 15b-3). */
function Reasons({ spec, set }: { spec: MatchSetSpec; set: Setter }) {
  const codes = spec.reason_codes ?? [];
  const kinds = COMMAND_NAMES.map((k) => ({ value: k, label: t(`matching.command.kind.${k}`) }));
  const given = new Set(codes.flatMap((c) => c.kinds));
  const put = (next: typeof codes) => {
    set(withReasonCodes(spec, next));
  };
  return (
    <Panel title={t("matching.builder.reasons")}>
      <Stack gap="md">
        <Text size="sm" fw={600}>
          {t("matching.builder.reasonCodes")}
        </Text>
        {codes.map((code, i) => (
          <Group key={i} align="flex-end" gap="sm" wrap="nowrap">
            <TextInput
              id={`reason-code-${String(i)}`}
              label={t("matching.builder.reasonCode")}
              value={code.code}
              w={180}
              error={reasonProblem(code.code) ? t("matching.command.reasonHelp") : undefined}
              onChange={(e) => {
                put(codes.map((c, j) => (j === i ? { ...c, code: e.currentTarget.value.trim() } : c)));
              }}
            />
            <TextInput
              id={`reason-label-${String(i)}`}
              label={t("matching.builder.reasonLabel")}
              value={code.label}
              style={{ flex: 1 }}
              onChange={(e) => {
                put(codes.map((c, j) => (j === i ? { ...c, label: e.currentTarget.value } : c)));
              }}
            />
            <MultiSelect
              id={`reason-kinds-${String(i)}`}
              label={t("matching.builder.reasonKinds")}
              data={kinds}
              value={code.kinds}
              w={280}
              onChange={(value) => {
                put(codes.map((c, j) => (j === i ? { ...c, kinds: value } : c)));
              }}
            />
            <ActionIcon
              variant="subtle"
              color="red"
              size="lg"
              aria-label={t("matching.builder.removeReason", { code: code.code || String(i + 1) })}
              onClick={() => {
                put(codes.filter((_, j) => j !== i));
              }}
            >
              <TrashCan size={16} />
            </ActionIcon>
          </Group>
        ))}
        <Group>
          <Button
            variant="default"
            leftSection={<Add size={16} />}
            onClick={() => {
              put([...codes, { code: "", label: "", kinds: ["unmatch"] }]);
            }}
          >
            {t("matching.builder.addReason")}
          </Button>
        </Group>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
          <MultiSelect
            id="match-set-reason-required"
            label={t("matching.builder.reasonRequired")}
            data={kinds.filter((k) => given.has(k.value))}
            value={spec.reason_required ?? []}
            onChange={(value) => {
              set({ reason_required: value });
            }}
          />
          <NumberInput
            id="match-set-exception-days"
            label={t("matching.builder.exceptionDays")}
            description={t("matching.builder.exceptionHelp")}
            value={spec.exception_after_days ?? ""}
            min={1}
            max={3650}
            allowDecimal={false}
            allowNegative={false}
            onChange={(value) => {
              set({ exception_after_days: value === "" ? null : Number(value) });
            }}
          />
        </SimpleGrid>
      </Stack>
    </Panel>
  );
}

/** The columns each side's grid in the workspace shows first, in order (Stage 15d); none: the default. */
function WorkspaceColumnsPanel({ spec, set }: { spec: MatchSetSpec; set: Setter }) {
  const fields = WORKSPACE_FIELDS.map((f) => ({ value: f, label: t(`matching.field.${f}` as MessageKey) }));
  const shown = spec.workspace_columns ?? [];
  return (
    <Panel title={t("matching.builder.workspaceColumns")}>
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          {t("matching.builder.workspaceHelp")}
        </Text>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
          {spec.sources.map((binding) => (
            <MultiSelect
              key={binding.role}
              id={`workspace-columns-${binding.role}`}
              label={t("matching.builder.sideColumns", { role: binding.role })}
              placeholder={t("matching.builder.defaultColumns")}
              data={fields}
              value={shown.find((c) => c.role === binding.role)?.fields ?? []}
              onChange={(value) => {
                const others = shown.filter((c) => c.role !== binding.role);
                const next = value.length === 0 ? others : [...others, { role: binding.role, fields: value }];
                set({ workspace_columns: next.sort((a, b) => a.role.localeCompare(b.role)) });
              }}
            />
          ))}
        </SimpleGrid>
      </Stack>
    </Panel>
  );
}
