// A daily reconciliation's business days (Stage 17d-3): each day's GL balance at its end, its supporting balance and
// the difference, whether the matched rule certified it or its preparer explained it, and the form that explains an
// open day (a bank day with the statement's balance for it).

import { Badge, Button, Group, Modal, Stack, Text, Textarea, TextInput } from "@mantine/core";
import { useState } from "react";

import type { DayExplanation } from "../../api/endpoints";
import type { ReconciliationDetail, ReconDay } from "../../api/types";
import { Money, PersonName, ProblemNotice } from "../../components/common";
import { formatDate, formatDateTime, parseAmount } from "../../i18n/format";
import { Panel, RecordTable, type TableColumn } from "../../ui/page";
import { dayCounts, dayState, explainable, ruleReason, type DayState } from "./days";
import { dt } from "./reconciliationDaysMessages";

const STATE_COLOR: Record<DayState, string> = {
  certified: "teal",
  explained: "blue",
  open: "yellow",
  notEnded: "gray",
  unread: "gray",
};

export function DaysPanel({ rec, exponent, editable, busy, error, onExplain }: {
  rec: ReconciliationDetail;
  exponent: number;
  editable: boolean;
  busy: boolean;
  error: Error | null;
  onExplain: (day: string, body: DayExplanation, done: () => void) => void;
}) {
  const [explaining, setExplaining] = useState<ReconDay | null>(null);
  const bank = rec.supporting_source === "entered";
  const counts = dayCounts(rec.days);
  const money = (minor: bigint | null) =>
    minor === null ? dt("none") : <Money minor={minor} currency={rec.currency} exponent={exponent} />;
  const columns: TableColumn<ReconDay>[] = [
    { key: "day", header: dt("col.day"), cell: (d) => formatDate(d.day) },
    { key: "gl", header: dt("col.gl"), numeric: true, cell: (d) => money(d.gl_minor) },
    { key: "supporting", header: dt("col.supporting"), numeric: true, cell: (d) => money(d.supporting_minor) },
    { key: "difference", header: dt("col.difference"), numeric: true, cell: (d) => money(d.difference_minor) },
    {
      key: "status",
      header: dt("col.status"),
      cell: (d) => {
        const state = dayState(d);
        const why = ruleReason(d);
        return (
          <Stack gap={2}>
            <Badge color={STATE_COLOR[state]} variant="light" radius="sm" tt="none">
              {dt(`state.${state}`)}
            </Badge>
            {why !== null && (
              <Text size="xs" c="dimmed">
                {why}
              </Text>
            )}
            {d.status === "explained" && d.explained_by !== null && d.explained_at !== null && (
              <Text size="xs" c="dimmed">
                <PersonName id={d.explained_by} /> · {formatDateTime(d.explained_at)}: {d.explanation}
              </Text>
            )}
          </Stack>
        );
      },
    },
    {
      key: "explain",
      header: "",
      cell: (d) =>
        explainable(d, editable, bank) ? (
          <Button
            size="xs"
            variant="light"
            disabled={busy}
            aria-label={dt("explainDay", { day: formatDate(d.day) })}
            onClick={() => {
              setExplaining(d);
            }}
          >
            {dt("explain")}
          </Button>
        ) : null,
    },
  ];
  return (
    <Panel title={dt("title")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {dt("intro", { calendar: rec.calendar_code ?? "" })}
        </Text>
        <Text size="sm" fw={600} role="status">
          {dt("summary", {
            done: counts.certified + counts.explained,
            total: rec.days.length,
            certified: counts.certified,
            explained: counts.explained,
            open: rec.days.length - counts.certified - counts.explained,
          })}
        </Text>
        {error !== null && <ProblemNotice error={error} />}
        <RecordTable label={dt("table")} rows={rec.days} columns={columns} rowKey={(d) => d.day} />
      </Stack>
      <ExplainDay
        day={explaining}
        rec={rec}
        bank={bank}
        exponent={exponent}
        busy={busy}
        onClose={() => {
          setExplaining(null);
        }}
        onSave={(day, body) => {
          onExplain(day, body, () => {
            setExplaining(null);
          });
        }}
      />
    </Panel>
  );
}

function ExplainDay({ day, rec, bank, exponent, busy, onClose, onSave }: {
  day: ReconDay | null;
  rec: ReconciliationDetail;
  bank: boolean;
  exponent: number;
  busy: boolean;
  onClose: () => void;
  onSave: (day: string, body: DayExplanation) => void;
}) {
  const [amount, setAmount] = useState("");
  const [text, setText] = useState("");
  const parsed = parseAmount(amount, exponent);
  const ready = text.trim() !== "" && (!bank || parsed !== null);
  const close = () => {
    setAmount("");
    setText("");
    onClose();
  };
  return (
    <Modal
      opened={day !== null}
      onClose={close}
      title={day === null ? "" : dt("explainTitle", { day: formatDate(day.day) })}
    >
      {day !== null && (
        <Stack gap="sm">
          {bank && (
            <TextInput
              id="recon-day-statement"
              label={dt("statement", { currency: rec.currency })}
              value={amount}
              inputMode="decimal"
              error={amount !== "" && parsed === null ? dt("amountInvalid") : undefined}
              onChange={(event) => {
                setAmount(event.currentTarget.value);
              }}
            />
          )}
          <Textarea
            id="recon-day-explanation"
            label={dt("explanation")}
            value={text}
            maxLength={2000}
            autosize
            minRows={2}
            onChange={(event) => {
              setText(event.currentTarget.value);
            }}
          />
          <Group justify="flex-end">
            <Button variant="default" onClick={close}>
              {dt("cancel")}
            </Button>
            <Button
              disabled={busy || !ready}
              onClick={() => {
                const body: DayExplanation = { explanation: text.trim() };
                if (bank && parsed !== null) body.supporting_minor = parsed;
                onSave(day.day, body);
                setAmount("");
                setText("");
              }}
            >
              {dt("save")}
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}
