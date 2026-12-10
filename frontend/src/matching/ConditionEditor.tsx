// One condition of a pass rule in the builder (Stage 15c): its kind, then the inputs that kind takes. Changing the kind
// starts it again from that kind's usual form, and changing a mode keeps only the fields that mode takes, as the server
// asks. The sentence it makes is shown under it, as the match set's page shows it.

import { ActionIcon, Group, NumberInput, Paper, Select, SimpleGrid, Stack, Text, TextInput } from "@mantine/core";

import type { MatchingCatalog } from "../api/types";
import { type MessageKey, t } from "../i18n/i18n";
import { TrashCan } from "../ui/icons";
import { ExprInput } from "./ExprInput";
import type { Expr } from "./expr";
import type { AmountTolerance, Condition, CurrencyRule, DateWindow, Role, TextMatch } from "./spec";
import { conditionInWords } from "./words";

const col = (name: string): Expr => ({ col: name });

/** A condition of ``kind`` in its usual form, between the rule's two sides. */
export function newCondition(kind: string, left: Role, right: Role): Condition {
  switch (kind) {
    case "key_equals":
      return { condition: "key_equals", left: col(`${left}.reference`), right: col(`${right}.reference`) };
    case "text":
      return { condition: "text", op: "contains", left: col(`${left}.description`), right: col(`${right}.reference`), min_needle_length: 4 };
    case "date_window":
      return {
        condition: "date_window",
        left: col(`${left}.transaction_date`),
        right: col(`${right}.transaction_date`),
        unit: "calendar_days",
        before: 0,
        after: 2,
        calendar: null,
      };
    case "amount":
      return { condition: "amount", left: col(`${left}.amount_minor`), right: col(`${right}.amount_minor`), mode: "exact" };
    case "sign":
      return { condition: "sign", mode: "opposite" };
    case "currency":
      return { condition: "currency", mode: "equal" };
    default:
      return { condition: "expression", expr: { lit: true, type: "boolean" } };
  }
}

/** A positive number kept, else the fallback: what a mode that needs a tolerance starts from. */
const kept = (value: number | null | undefined, fallback: number) => (value !== null && value !== undefined && value > 0 ? value : fallback);

/** A text condition with another operation: only that operation's own fields stay. */
export function withTextOp(c: TextMatch, op: string): TextMatch {
  const regex = op === "regex_extract_equals";
  const fuzzy = op === "fuzzy";
  return {
    ...c,
    op,
    pattern: regex ? (c.pattern ?? "([0-9]+)") : null,
    group: regex ? (c.group ?? 1) : 1,
    algorithm: fuzzy ? (c.algorithm ?? "levenshtein") : null,
    min_similarity_bps: fuzzy ? kept(c.min_similarity_bps, 9000) : null,
  };
}

/** An amount condition with another tolerance: exact takes none, and each other mode its own. */
export function withAmountMode(c: AmountTolerance, mode: string): AmountTolerance {
  const bps = mode === "bps" || mode === "bps_capped";
  return {
    ...c,
    mode,
    absolute_minor: mode === "absolute" ? kept(c.absolute_minor, 100) : 0,
    bps: bps ? kept(c.bps, 50) : 0,
    cap_minor: mode === "bps_capped" ? kept(c.cap_minor, 1000) : 0,
  };
}

/** A date window in other units: a calendar belongs to business days only. */
export function withDateUnit(c: DateWindow, unit: string): DateWindow {
  return { ...c, unit, calendar: unit === "business_days" ? (c.calendar ?? null) : null };
}

/** A currency condition with another mode: only converted amounts take a tolerance. */
export function withCurrencyMode(c: CurrencyRule, mode: string): CurrencyRule {
  return { ...c, mode, tolerance_bps: mode === "fx_converted" ? kept(c.tolerance_bps, 50) : 0 };
}

const options = (values: readonly string[], prefix: string) =>
  values.map((value) => ({ value, label: t(`${prefix}.${value}` as MessageKey) }));

/** What is wrong with a calendar's name as typed, if anything. */
export function calendarProblem(calendar: string | null | undefined, pattern: string): string | undefined {
  if (calendar === null || calendar === undefined || calendar === "") return t("matching.builder.calendarNeeded");
  return new RegExp(pattern).test(calendar) ? undefined : t("matching.builder.calendarForm");
}

export function ConditionEditor({
  id,
  condition,
  onChange,
  onRemove,
  onValidity,
  left,
  right,
  catalog,
  removable = true,
}: {
  id: string;
  condition: Condition;
  onChange: (next: Condition) => void;
  onRemove: () => void;
  onValidity: (id: string, ok: boolean) => void;
  left: Role;
  right: Role;
  catalog: MatchingCatalog;
  removable?: boolean;
}) {
  const fields = (role: Role) => catalog.item_fields.map((f) => `${role}.${f.name}`);
  const both = [...fields(left), ...fields(right)];
  const sides = (c: { left: Expr; right: Expr }) => (
    <>
      <ExprInput
        id={`${id}-left`}
        label={t("matching.builder.left", { role: left })}
        value={c.left}
        fields={fields(left)}
        onValidity={onValidity}
        onChange={(expr) => {
          if (expr !== null) onChange({ ...condition, left: expr } as Condition);
        }}
      />
      <ExprInput
        id={`${id}-right`}
        label={t("matching.builder.right", { role: right })}
        value={c.right}
        fields={fields(right)}
        onValidity={onValidity}
        onChange={(expr) => {
          if (expr !== null) onChange({ ...condition, right: expr } as Condition);
        }}
      />
    </>
  );
  const number = (key: string, label: string, value: number | null | undefined, set: (n: number) => void, range: { min: number; max: number }) => (
    <NumberInput
      id={`${id}-${key}`}
      label={label}
      value={value ?? range.min}
      min={range.min}
      max={range.max}
      clampBehavior="strict"
      allowDecimal={false}
      allowNegative={false}
      thousandSeparator=","
      onChange={(next) => {
        set(typeof next === "number" ? next : Number(next) || range.min);
      }}
    />
  );
  const MINOR = { min: 1, max: Number.MAX_SAFE_INTEGER };
  const BPS = { min: 1, max: 10_000 };
  let inputs;
  switch (condition.condition) {
    case "key_equals":
      inputs = sides(condition);
      break;
    case "text":
      inputs = (
        <>
          <Select
            id={`${id}-op`}
            label={t("matching.builder.textOp")}
            data={options(catalog.text_ops, "matching.textOp")}
            value={condition.op}
            allowDeselect={false}
            onChange={(op) => {
              if (op !== null) onChange(withTextOp(condition, op));
            }}
          />
          <div />
          {sides(condition)}
          {["contains", "starts_with", "ends_with"].includes(condition.op) &&
            number("length", t("matching.builder.minLength"), condition.min_needle_length ?? 4, (n) => {
              onChange({ ...condition, min_needle_length: n });
            }, { min: 1, max: 256 })}
          {condition.op === "regex_extract_equals" && (
            <>
              <TextInput
                id={`${id}-pattern`}
                label={t("matching.builder.pattern")}
                description={t("matching.builder.patternHelp")}
                value={condition.pattern ?? ""}
                styles={{ input: { fontFamily: "var(--mantine-font-family-monospace)" } }}
                onChange={(event) => {
                  onChange({ ...condition, pattern: event.currentTarget.value });
                }}
              />
              {number("group", t("matching.builder.group"), condition.group ?? 1, (n) => {
                onChange({ ...condition, group: n });
              }, { min: 0, max: 9 })}
            </>
          )}
          {condition.op === "fuzzy" && (
            <>
              <Select
                id={`${id}-algorithm`}
                label={t("matching.builder.algorithm")}
                data={options(catalog.text_algorithms, "matching.algorithm")}
                value={condition.algorithm ?? "levenshtein"}
                allowDeselect={false}
                onChange={(algorithm) => {
                  onChange({ ...condition, algorithm });
                }}
              />
              {number("similarity", t("matching.builder.similarity"), condition.min_similarity_bps, (n) => {
                onChange({ ...condition, min_similarity_bps: n });
              }, { min: 0, max: 10_000 })}
            </>
          )}
        </>
      );
      break;
    case "date_window":
      inputs = (
        <>
          {sides(condition)}
          <Select
            id={`${id}-unit`}
            label={t("matching.builder.unit")}
            data={options(catalog.date_units, "matching.dateUnit")}
            value={condition.unit}
            allowDeselect={false}
            onChange={(unit) => {
              if (unit !== null) onChange(withDateUnit(condition, unit));
            }}
          />
          {condition.unit === "business_days" ? (
            <TextInput
              id={`${id}-calendar`}
              label={t("matching.builder.calendar")}
              description={t("matching.builder.calendarHelp")}
              value={condition.calendar ?? ""}
              required
              error={calendarProblem(condition.calendar, catalog.calendar_pattern)}
              onChange={(event) => {
                const calendar = event.currentTarget.value.trim().toUpperCase();
                onChange({ ...condition, calendar: calendar === "" ? null : calendar });
              }}
            />
          ) : (
            <div />
          )}
          {number("before", t("matching.builder.before", { left: printSide(condition.left) }), condition.before, (n) => {
            onChange({ ...condition, before: n });
          }, { min: 0, max: 366 })}
          {number("after", t("matching.builder.after", { left: printSide(condition.left) }), condition.after, (n) => {
            onChange({ ...condition, after: n });
          }, { min: 0, max: 366 })}
        </>
      );
      break;
    case "amount":
      inputs = (
        <>
          {sides(condition)}
          <Select
            id={`${id}-mode`}
            label={t("matching.builder.tolerance")}
            data={options(catalog.amount_modes, "matching.amountMode")}
            value={condition.mode}
            allowDeselect={false}
            onChange={(mode) => {
              if (mode !== null) onChange(withAmountMode(condition, mode));
            }}
          />
          {condition.mode === "absolute" &&
            number("absolute", t("matching.builder.absolute"), condition.absolute_minor, (n) => {
              onChange({ ...condition, absolute_minor: n });
            }, MINOR)}
          {(condition.mode === "bps" || condition.mode === "bps_capped") &&
            number("bps", t("matching.builder.bps"), condition.bps, (n) => {
              onChange({ ...condition, bps: n });
            }, BPS)}
          {condition.mode === "bps_capped" &&
            number("cap", t("matching.builder.cap"), condition.cap_minor, (n) => {
              onChange({ ...condition, cap_minor: n });
            }, MINOR)}
        </>
      );
      break;
    case "sign":
      inputs = (
        <Select
          id={`${id}-mode`}
          label={t("matching.builder.signs")}
          data={options(catalog.sign_modes, "matching.signMode")}
          value={condition.mode}
          allowDeselect={false}
          onChange={(mode) => {
            if (mode !== null) onChange({ ...condition, mode });
          }}
        />
      );
      break;
    case "currency":
      inputs = (
        <>
          <Select
            id={`${id}-mode`}
            label={t("matching.builder.currencies")}
            data={options(catalog.currency_modes, "matching.currencyMode")}
            value={condition.mode}
            allowDeselect={false}
            onChange={(mode) => {
              if (mode !== null) onChange(withCurrencyMode(condition, mode));
            }}
          />
          {condition.mode === "fx_converted" &&
            number("fx", t("matching.builder.fxTolerance"), condition.tolerance_bps, (n) => {
              onChange({ ...condition, tolerance_bps: n });
            }, BPS)}
        </>
      );
      break;
    case "expression":
      inputs = (
        <ExprInput
          id={`${id}-expr`}
          label={t("matching.builder.expression")}
          description={t("matching.builder.expressionHelp")}
          value={condition.expr}
          fields={both}
          onValidity={onValidity}
          onChange={(expr) => {
            if (expr !== null) onChange({ ...condition, expr });
          }}
        />
      );
      break;
  }
  return (
    <Paper withBorder radius="md" p="sm" role="group" aria-labelledby={`${id}-words`}>
      <Stack gap="xs">
        <Group justify="space-between" align="flex-end" wrap="nowrap">
          <Select
            id={`${id}-kind`}
            label={t("matching.builder.conditionKind")}
            data={options(catalog.conditions, "matching.condition")}
            value={condition.condition}
            allowDeselect={false}
            w={280}
            onChange={(kind) => {
              if (kind !== null && kind !== condition.condition) onChange(newCondition(kind, left, right));
            }}
          />
          {removable && (
            <ActionIcon variant="subtle" color="red" aria-label={t("matching.builder.removeCondition", { words: conditionInWords(condition) })} onClick={onRemove}>
              <TrashCan size={16} />
            </ActionIcon>
          )}
        </Group>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
          {inputs}
        </SimpleGrid>
        <Text size="xs" c="dimmed" id={`${id}-words`}>
          {conditionInWords(condition)}
        </Text>
      </Stack>
    </Paper>
  );
}

function printSide(expr: Expr): string {
  return "col" in expr ? expr.col : "…";
}
