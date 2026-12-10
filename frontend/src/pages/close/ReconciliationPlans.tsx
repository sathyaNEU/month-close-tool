// Stage 17c-1: a required adjustment's action plan on screen: what it says, a form to set one, and one to mark it
// done. The server checks every rule again; these only ask.

import { Badge, Button, Group, Stack, Text, Textarea, TextInput } from "@mantine/core";
import { useState } from "react";

import type { NewActionPlan } from "../../api/endpoints";
import type { Person, ReconActionPlan, ReconItem } from "../../api/types";
import { PersonName, ProblemNotice } from "../../components/common";
import { PeoplePicker } from "../../components/PeoplePicker";
import { t } from "../../i18n/i18n";
import { planState } from "./plans";

export function PlanSummary({ plan }: { plan: ReconActionPlan }) {
  return (
    <Stack gap={2}>
      <Group gap={6} wrap="nowrap">
        <Text size="sm">
          <PersonName id={plan.owner} />
        </Text>
        {plan.overdue && (
          <Badge color="red" variant="light" radius="sm" tt="none" size="sm">
            {t("recs.plan.overdue")}
          </Badge>
        )}
      </Group>
      <Text size="xs" c="dimmed">
        {planState(plan)}
      </Text>
      <Text size="xs" lineClamp={2} title={plan.action}>
        {plan.action}
      </Text>
    </Stack>
  );
}

export function PlanForm({ item, busy, error, onSet, onCancel }: {
  item: ReconItem;
  busy: boolean;
  error: Error | null;
  onSet: (plan: NewActionPlan) => void;
  onCancel: () => void;
}) {
  const [owner, setOwner] = useState<Person | null>(null);
  const [due, setDue] = useState("");
  const [action, setAction] = useState("");
  const title = t("recs.plan.setFor", { item: item.description });
  const ready = owner !== null && due !== "" && due >= item.arose_on && action.trim() !== "";
  return (
    <Stack gap="sm" component="section" aria-label={title}>
      <Text size="sm" fw={600}>
        {title}
      </Text>
      <Group gap="md" align="flex-end" wrap="wrap">
        <PeoplePicker id="recon-plan-owner" label={t("recs.plan.owner")} helper={t("recs.plan.ownerHelp")} onChange={setOwner} />
        <TextInput
          id="recon-plan-due"
          type="date"
          label={t("recs.plan.due")}
          value={due}
          min={item.arose_on}
          w={200}
          error={due !== "" && due < item.arose_on ? t("recs.plan.dueEarly") : undefined}
          onChange={(event) => {
            setDue(event.currentTarget.value);
          }}
        />
      </Group>
      <Textarea
        id="recon-plan-action"
        label={t("recs.plan.action")}
        value={action}
        maxLength={2000}
        autosize
        minRows={2}
        onChange={(event) => {
          setAction(event.currentTarget.value);
        }}
      />
      {error !== null && <ProblemNotice error={error} issues />}
      <Group gap="sm">
        <Button
          variant="light"
          disabled={busy || !ready}
          onClick={() => {
            if (owner !== null) onSet({ owner: owner.user_id, due_on: due, action: action.trim() });
          }}
        >
          {t("recs.plan.set")}
        </Button>
        <Button variant="subtle" color="gray" onClick={onCancel}>
          {t("journal.confirm.back")}
        </Button>
      </Group>
    </Stack>
  );
}

export function DoneForm({ plan, item, busy, error, onDone, onCancel }: {
  plan: ReconActionPlan;
  item: string;
  busy: boolean;
  error: Error | null;
  onDone: (note: string) => void;
  onCancel: () => void;
}) {
  const [note, setNote] = useState("");
  const title = t("recs.plan.doneFor", { item });
  return (
    <Stack gap="sm" component="section" aria-label={title}>
      <Text size="sm" fw={600}>
        {title}
      </Text>
      <Text size="sm" c="dimmed">
        {plan.action}
      </Text>
      <Textarea
        id="recon-plan-note"
        label={t("recs.plan.note")}
        value={note}
        maxLength={2000}
        autosize
        minRows={2}
        onChange={(event) => {
          setNote(event.currentTarget.value);
        }}
      />
      {error !== null && <ProblemNotice error={error} issues />}
      <Group gap="sm">
        <Button
          variant="light"
          disabled={busy || note.trim() === ""}
          onClick={() => {
            onDone(note.trim());
          }}
        >
          {t("recs.plan.markDone")}
        </Button>
        <Button variant="subtle" color="gray" onClick={onCancel}>
          {t("journal.confirm.back")}
        </Button>
      </Group>
    </Stack>
  );
}
