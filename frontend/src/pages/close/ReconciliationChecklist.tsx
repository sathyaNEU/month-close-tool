// Stage 17c-2: a reconciliation's checklist, answered by its preparer before preparing and read by its reviewers;
// and the statement each sign-off affirms, shown in a dialog the person affirms before signing off.

import { Button, Checkbox, Group, Modal, SegmentedControl, Stack, Text, TextInput } from "@mantine/core";
import { useState } from "react";

import type { ChecklistAnswer } from "../../api/endpoints";
import type { ReconciliationDetail } from "../../api/types";
import { PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Panel } from "../../ui/page";

type Choice = ChecklistAnswer["answer"];
const CHOICES: Choice[] = ["yes", "no", "na"];

/** The answers to send: those the preparer changed from what the reconciliation holds. */
export function changedAnswers(
  rec: Pick<ReconciliationDetail, "checklist_answers">,
  draft: Record<string, { answer: Choice | null; comment: string }>,
): ChecklistAnswer[] {
  return Object.entries(draft).flatMap(([question_id, { answer, comment }]) => {
    if (answer === null) return [];
    const held = rec.checklist_answers[question_id];
    if (held?.answer === answer && held.comment === comment.trim()) return [];
    return [{ question_id, answer, comment: comment.trim() }];
  });
}

export function ChecklistPanel({ rec, editable, busy, error, onSave }: {
  rec: ReconciliationDetail;
  editable: boolean;
  busy: boolean;
  error: Error | null;
  onSave: (answers: ChecklistAnswer[]) => void;
}) {
  const [draft, setDraft] = useState<Record<string, { answer: Choice | null; comment: string }>>(() =>
    Object.fromEntries(
      rec.checklist.map((q) => {
        const held = rec.checklist_answers[q.question_id];
        return [q.question_id, { answer: held?.answer ?? null, comment: held?.comment ?? "" }];
      }),
    ),
  );
  const changed = changedAnswers(rec, draft);
  const silent = changed.some((a) => a.answer === "no" && a.comment === "");
  return (
    <Panel title={t("recs.checklist.title")}>
      <Stack gap="md">
        {rec.checklist_gaps.length > 0 && (
          <Text size="sm" c="dimmed">
            {t("recs.checklist.gaps", { count: rec.checklist_gaps.length })}
          </Text>
        )}
        {rec.checklist.map((q, i) => {
          const mine = draft[q.question_id] ?? { answer: null, comment: "" };
          const held = rec.checklist_answers[q.question_id];
          const label = `${String(i + 1)}. ${q.text}`;
          return (
            <Stack key={q.question_id} gap={6} component="section" aria-label={label}>
              <Text size="sm" fw={600}>
                {label}
              </Text>
              {editable ? (
                <>
                  <SegmentedControl
                    aria-label={t("recs.checklist.answerTo", { question: q.text })}
                    value={mine.answer ?? ""}
                    data={CHOICES.map((value) => ({ value, label: t(`recs.checklist.answer.${value}`) }))}
                    onChange={(value) => {
                      const answer = CHOICES.find((c) => c === value) ?? null;
                      setDraft({ ...draft, [q.question_id]: { ...mine, answer } });
                    }}
                    style={{ alignSelf: "flex-start" }}
                  />
                  <TextInput
                    label={t(mine.answer === "no" ? "recs.checklist.commentNeeded" : "recs.checklist.comment")}
                    value={mine.comment}
                    maxLength={2000}
                    error={mine.answer === "no" && mine.comment.trim() === "" ? t("recs.checklist.sayWhy") : undefined}
                    onChange={(event) => {
                      setDraft({ ...draft, [q.question_id]: { ...mine, comment: event.currentTarget.value } });
                    }}
                  />
                </>
              ) : (
                <Text size="sm">
                  {held === undefined ? (
                    t("recs.checklist.notAnswered")
                  ) : (
                    <>
                      {t(`recs.checklist.answer.${held.answer}`)}
                      {held.comment !== "" && `: ${held.comment}`}
                    </>
                  )}
                </Text>
              )}
              {held !== undefined && (
                <Text size="xs" c="dimmed">
                  <PersonName id={held.by} /> · {formatDateTime(held.at)}
                </Text>
              )}
            </Stack>
          );
        })}
        {editable && (
          <>
            {error !== null && <ProblemNotice error={error} issues />}
            <Group>
              <Button
                variant="light"
                disabled={busy || changed.length === 0 || silent}
                onClick={() => {
                  onSave(changed);
                }}
              >
                {t("recs.checklist.save")}
              </Button>
            </Group>
          </>
        )}
      </Stack>
    </Panel>
  );
}

/** The statement a sign-off affirms, in a dialog: it signs off only once the person has affirmed it. */
export function StatementDialog({ step, statement, busy, onAffirm, onClose }: {
  step: "prepare" | "review" | "approve" | null;
  statement: string | undefined;
  busy: boolean;
  onAffirm: () => void;
  onClose: () => void;
}) {
  const [affirmed, setAffirmed] = useState(false);
  const close = () => {
    setAffirmed(false);
    onClose();
  };
  return (
    <Modal
      opened={step !== null}
      onClose={close}
      title={step === null ? "" : t(`recs.statement.title.${step}`)}
      closeButtonProps={{ "aria-label": t("app.close") }}
      size="lg"
    >
      <Stack gap="md">
        <Text size="sm" className="prewrap">
          {statement}
        </Text>
        <Checkbox
          label={t("recs.statement.affirm")}
          checked={affirmed}
          onChange={(event) => {
            setAffirmed(event.currentTarget.checked);
          }}
        />
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={close}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            disabled={busy || !affirmed}
            onClick={() => {
              setAffirmed(false);
              onAffirm();
            }}
          >
            {step === null ? "" : t(`recs.action.${step}`)}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
