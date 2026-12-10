// Stage 17b: a prepaid or accrual reconciliation's schedule (its lines, what each gives at the period's end, a form
// to add one, and settling an accrual) and a bank reconciliation's classic layout. The server computes the supporting
// balance from the schedule; these only show it and ask for its moves.

import { Badge, Button, Grid, Group, Stack, Table, Text, TextInput } from "@mantine/core";
import { useState } from "react";

import type { NewScheduleLine } from "../../api/endpoints";
import type { ReconciliationDetail, ReconSchedule, ReconScheduleLine } from "../../api/types";
import { Money, ProblemNotice } from "../../components/common";
import { formatPeriod, parseAmount } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Facts, Panel, RecordTable, type Fact, type TableColumn } from "../../ui/page";
import { accrualState, bankLayout, lineWords, monthBounds } from "./schedule";

const STATE_COLOR = { open: "blue", overdue: "red", settled: "teal" } as const;
const MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;

export function SchedulePanel({ rec, schedule, exponent, editable, busy, onRemove, onSettle }: {
  rec: ReconciliationDetail;
  schedule: ReconSchedule;
  exponent: number;
  editable: boolean;
  busy: boolean;
  onRemove: (lineId: string) => void;
  onSettle: (lineId: string, body: { settled_in: string; note: string }) => void;
}) {
  const [settling, setSettling] = useState<string | null>(null);
  const [month, setMonth] = useState(rec.period);
  const [note, setNote] = useState("");
  const prepaid = schedule.kind === "prepaid";
  const money = (minor: bigint) => <Money minor={minor} currency={rec.currency} exponent={exponent} />;
  const columns: TableColumn<ReconScheduleLine>[] = [
    {
      key: "description",
      header: t("recs.line.description"),
      cell: (line) => (
        <Stack gap={0}>
          <Text size="sm" td={line.removed ? "line-through" : undefined} c={line.removed ? "dimmed" : undefined}>
            {line.description}
            {line.reference !== "" && ` · ${line.reference}`}
            {line.carried_from !== null && ` · ${t("recs.carried")}`}
            {line.removed && ` · ${t("recs.removed")}`}
          </Text>
          <Text size="xs" c="dimmed">
            {lineWords(line)}
          </Text>
        </Stack>
      ),
    },
    { key: "amount", header: t("recs.line.amount"), numeric: true, cell: (line) => money(line.amount_minor) },
  ];
  if (prepaid) {
    columns.push(
      {
        key: "amortized",
        header: t("recs.line.amortizedIn"),
        numeric: true,
        cell: (line) => (line.amortized_in_minor === null ? null : money(line.amortized_in_minor)),
      },
      {
        key: "remainder",
        header: t("recs.line.remainder"),
        numeric: true,
        cell: (line) => (line.unamortized_minor === null ? null : money(line.unamortized_minor)),
      },
    );
  } else {
    columns.push({
      key: "state",
      header: t("recs.line.state"),
      cell: (line) => {
        const state = accrualState(line);
        return state === null || line.removed ? null : (
          <Badge color={STATE_COLOR[state]} variant="light" radius="sm" tt="none">
            {t(`recs.line.${state}`)}
          </Badge>
        );
      },
    });
  }
  if (editable) {
    columns.push({
      key: "actions",
      header: t("recs.item.actions"),
      cell: (line) =>
        !line.removed && (
          <Stack gap={2} align="flex-start">
            {line.kind === "accrual" && line.settled_in === null && (
              <Button
                variant="subtle"
                size="compact-xs"
                disabled={busy}
                aria-label={t("recs.action.settleLine", { line: line.description })}
                onClick={() => {
                  setSettling(line.line_id);
                  setMonth(rec.period);
                  setNote("");
                }}
              >
                {t("recs.action.settle")}
              </Button>
            )}
            <Button
              variant="subtle"
              color="red"
              size="compact-xs"
              disabled={busy}
              aria-label={t("recs.action.removeLine", { line: line.description })}
              onClick={() => {
                onRemove(line.line_id);
              }}
            >
              {t("recs.action.remove")}
            </Button>
          </Stack>
        ),
    });
  }
  const facts: Fact[] = [
    { label: t(prepaid ? "recs.schedule.prepaidBalance" : "recs.schedule.accrualBalance"), value: money(schedule.balance_minor) },
  ];
  if (prepaid && schedule.amortized_in_minor !== null) {
    facts.push({ label: t("recs.schedule.amortizedIn"), value: money(schedule.amortized_in_minor) });
  } else if (!prepaid) {
    facts.push({ label: t("recs.schedule.openCount"), value: t("recs.schedule.open", { open: schedule.open, overdue: schedule.overdue }) });
  }
  const title = t(prepaid ? "recs.schedule.prepaidTitle" : "recs.schedule.accrualTitle");
  const settlingLine = schedule.lines.find((line) => line.line_id === settling);
  return (
    <Panel title={title}>
      <Stack gap="sm">
        <Facts items={facts} />
        {schedule.lines.length === 0 ? (
          <Empty>{t(prepaid ? "recs.schedule.noPrepaid" : "recs.schedule.noAccruals")}</Empty>
        ) : (
          <RecordTable label={title} rows={schedule.lines} columns={columns} rowKey={(line) => line.line_id} />
        )}
        {settlingLine !== undefined && (
          <Stack gap="sm" component="section" aria-label={t("recs.schedule.settleTitle", { line: settlingLine.description })}>
            <Text size="sm" fw={600}>
              {t("recs.schedule.settleTitle", { line: settlingLine.description })}
            </Text>
            <Group gap="sm" align="flex-end">
              <TextInput
                id="recon-settled-in"
                type="month"
                label={t("recs.line.settledIn")}
                value={month}
                min={settlingLine.starts}
                max={rec.period}
                w={200}
                onChange={(event) => {
                  setMonth(event.currentTarget.value);
                }}
              />
              <TextInput
                id="recon-settle-note"
                label={t("recs.line.settleNote")}
                value={note}
                maxLength={2000}
                style={{ flex: 1, minWidth: 220 }}
                onChange={(event) => {
                  setNote(event.currentTarget.value);
                }}
              />
            </Group>
            <Group gap="sm">
              <Button
                variant="light"
                disabled={busy || !MONTH.test(month)}
                onClick={() => {
                  onSettle(settlingLine.line_id, { settled_in: month, note: note.trim() });
                  setSettling(null);
                }}
              >
                {t("recs.action.settle")}
              </Button>
              <Button
                variant="subtle"
                color="gray"
                onClick={() => {
                  setSettling(null);
                }}
              >
                {t("journal.confirm.back")}
              </Button>
            </Group>
          </Stack>
        )}
      </Stack>
    </Panel>
  );
}

export function AddLine({ kind, period, currency, exponent, busy, error, onAdd }: {
  kind: ReconSchedule["kind"];
  period: string;
  currency: string;
  exponent: number;
  busy: boolean;
  error: Error | null;
  onAdd: (line: NewScheduleLine, done: () => void) => void;
}) {
  const prepaid = kind === "prepaid";
  const [description, setDescription] = useState("");
  const [reference, setReference] = useState("");
  const [amount, setAmount] = useState("");
  const [starts, setStarts] = useState(period);
  const [months, setMonths] = useState("12");
  const [expected, setExpected] = useState(period);
  const parsed = parseAmount(amount, exponent);
  const term = /^\d{1,3}$/.test(months) ? Number(months) : null;
  const bounds = monthBounds(period);
  const termOk = term !== null && term >= 1 && term <= 360;
  const ready =
    description.trim() !== "" &&
    parsed !== null &&
    parsed > 0n &&
    MONTH.test(starts) &&
    (prepaid ? termOk : MONTH.test(expected) && starts <= period && expected >= starts);
  return (
    <Panel title={t(prepaid ? "recs.schedule.addPrepaid" : "recs.schedule.addAccrual")}>
      <Stack gap="sm">
        <Grid gap="md" align="flex-end">
          <Grid.Col span={{ base: 12, sm: 6, lg: 4 }}>
            <TextInput
              id="recon-line-amount"
              label={t("recs.line.amountIn", { currency })}
              value={amount}
              inputMode="decimal"
              error={amount !== "" && (parsed === null || parsed <= 0n) ? t("recs.line.amountInvalid") : undefined}
              onChange={(event) => {
                setAmount(event.currentTarget.value);
              }}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 6, lg: 4 }}>
            <TextInput
              id="recon-line-starts"
              type="month"
              label={t(prepaid ? "recs.line.firstMonth" : "recs.line.accruedIn")}
              value={starts}
              min={bounds.min}
              max={prepaid ? bounds.max : period}
              error={!prepaid && MONTH.test(starts) && starts > period ? t("recs.line.accruedLate") : undefined}
              onChange={(event) => {
                setStarts(event.currentTarget.value);
              }}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 6, lg: 4 }}>
            {prepaid ? (
              <TextInput
                id="recon-line-months"
                label={t("recs.line.term")}
                value={months}
                inputMode="numeric"
                error={months !== "" && !termOk ? t("recs.line.termInvalid") : undefined}
                onChange={(event) => {
                  setMonths(event.currentTarget.value);
                }}
              />
            ) : (
              <TextInput
                id="recon-line-expected"
                type="month"
                label={t("recs.line.expectedBy")}
                value={expected}
                min={starts}
                max={bounds.max}
                error={MONTH.test(expected) && expected < starts ? t("recs.line.expectedEarly") : undefined}
                onChange={(event) => {
                  setExpected(event.currentTarget.value);
                }}
              />
            )}
          </Grid.Col>
        </Grid>
        <TextInput
          id="recon-line-description"
          label={t("recs.line.description")}
          value={description}
          maxLength={2000}
          onChange={(event) => {
            setDescription(event.currentTarget.value);
          }}
        />
        <TextInput
          id="recon-line-reference"
          label={t("recs.item.reference")}
          value={reference}
          maxLength={200}
          onChange={(event) => {
            setReference(event.currentTarget.value);
          }}
        />
        {error !== null && <ProblemNotice error={error} issues />}
        <Group>
          <Button
            variant="light"
            disabled={busy || !ready}
            onClick={() => {
              if (parsed === null) return;
              onAdd(
                {
                  description: description.trim(),
                  amount_minor: parsed,
                  starts,
                  ...(reference.trim() === "" ? {} : { reference: reference.trim() }),
                  ...(prepaid ? { months: term ?? 1 } : { expected_by: expected }),
                },
                () => {
                  setDescription("");
                  setReference("");
                  setAmount("");
                },
              );
            }}
          >
            {t("recs.action.addLine")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

/** A bank reconciliation, laid out as one: the statement's balance adjusted by the items in transit, against the
 * books adjusted by what the bank shows and the books don't yet. */
export function BankPanel({ rec, exponent }: { rec: ReconciliationDetail; exponent: number }) {
  const layout = bankLayout(rec);
  const title = t("recs.bank.title");
  if (layout === null) {
    return (
      <Panel title={title}>
        <Empty>{t("recs.bank.notYet")}</Empty>
      </Panel>
    );
  }
  const money = (minor: bigint) => <Money minor={minor} currency={rec.currency} exponent={exponent} />;
  const rows: [string, bigint, boolean][] = [
    [t("recs.bank.statement"), layout.statement, false],
    [t("recs.bank.inTransit"), layout.inTransit, false],
    [t("recs.bank.outstanding"), layout.outstanding, false],
    ...(layout.other === 0n ? [] : ([[t("recs.bank.other"), layout.other, false]] as [string, bigint, boolean][])),
    [t("recs.bank.adjustedBank"), layout.adjustedBank, true],
    [t("recs.bank.books"), layout.books, false],
    [t("recs.bank.notBooked"), -layout.notBooked, false],
    [t("recs.bank.adjustedBooks"), layout.adjustedBooks, true],
    [t("recs.bank.difference"), layout.difference, true],
  ];
  return (
    <Panel title={title}>
      <Table aria-label={title} verticalSpacing="xs" className="cw-table" maw={560}>
        <Table.Tbody>
          {rows.map(([label, value, total]) => (
            <Table.Tr key={label}>
              <Table.Th scope="row" fw={total ? 700 : 400}>
                {label}
              </Table.Th>
              <Table.Td ta="right" fw={total ? 700 : 400} style={{ fontVariantNumeric: "tabular-nums" }}>
                {money(value)}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      <Text size="xs" c="dimmed" mt="xs">
        {t("recs.bank.note", { period: formatPeriod(rec.period) })}
      </Text>
    </Panel>
  );
}
