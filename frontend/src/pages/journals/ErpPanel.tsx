// The ERP's answer for a journal (Stage 16c): its document with a link to it, or its rejection with Correct it; why
// the ERP's check refused an approved one; the file extract that took it; and every answer the ERP gave.

import { Alert, Anchor, Button, Group, Stack, Text } from "@mantine/core";
import { useState } from "react";
import { Link } from "react-router";

import { useCorrect, useErpAnswers } from "../../api/queries";
import type { ErpPosting, Journal } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { ProblemNotice } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Facts, Panel, RecordTable } from "../../ui/page";
import { journalNumber } from "./shared";

/** Whether the ERP has anything to say about the journal: a check that refused it, or the ledger took it. */
export const speaksToErp = (journal: Journal): boolean =>
  journal.erp_check_reason !== null || journal.posted_at !== null;

export function ErpPanel({ journal }: { journal: Journal }) {
  const answers = useErpAnswers(journal.journal_id, speaksToErp(journal));
  if (!speaksToErp(journal)) return null;
  return (
    <Panel title={t("journal.erp.title")}>
      <Stack gap="sm">
        <Answer journal={journal} />
        {journal.extract_id !== null && (
          <Text size="sm">
            {t("journal.erp.extract")}
            {" · "}
            <Anchor component={Link} to="/extracts" size="sm">
              {t("journal.erp.extractLink")}
            </Anchor>
          </Text>
        )}
        {answers.data !== undefined && answers.data.items.length > 0 && <Answers items={answers.data.items} />}
        {answers.isError && <ProblemNotice error={answers.error} />}
      </Stack>
    </Panel>
  );
}

function Answer({ journal }: { journal: Journal }) {
  if (journal.status === "approved" && journal.erp_check_reason !== null) {
    return (
      <Alert color="yellow" variant="light">
        <Text size="sm">
          {t("journal.erp.refusedAtCheck", {
            at: journal.erp_checked_at === null ? "" : formatDateTime(journal.erp_checked_at),
            reason: journal.erp_check_reason,
          })}
        </Text>
        <Text size="sm" c="dimmed">
          {t("journal.erp.refusedHelp")}
        </Text>
      </Alert>
    );
  }
  if (journal.status === "posted") {
    return <Text size="sm">{journal.erp_skip ? t("journal.erp.skipped") : t("journal.erp.waiting")}</Text>;
  }
  if (journal.status === "erp_confirmed") {
    const document = journal.erp_document_id ?? "";
    return (
      <Facts
        items={[
          {
            label: t("journal.erp.document"),
            value:
              journal.erp_document_url === null ? (
                document
              ) : (
                <Anchor
                  href={journal.erp_document_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  size="sm"
                  aria-label={t("journal.erp.openDocument", { document })}
                >
                  {document}
                </Anchor>
              ),
          },
          ...(journal.erp_confirmed_at === null
            ? []
            : [{ label: t("journal.erp.confirmedAt"), value: formatDateTime(journal.erp_confirmed_at) }]),
        ]}
      />
    );
  }
  if (journal.status === "erp_rejected") {
    return (
      <Text size="sm">
        {t("journal.erp.rejectedAt", {
          at: journal.erp_rejected_at === null ? "" : formatDateTime(journal.erp_rejected_at),
        })}
      </Text>
    );
  }
  return null;
}

function Answers({ items }: { items: ErpPosting[] }) {
  const label = t("journal.erp.answers", { count: items.length });
  return (
    <details>
      <summary>
        <Text span size="sm" fw={600}>
          {label}
        </Text>
      </summary>
      <RecordTable
        label={label}
        rows={items}
        rowKey={(a) => a.posting_id}
        columns={[
          { key: "at", header: t("journal.erp.col.at"), cell: (a) => formatDateTime(a.at) },
          { key: "call", header: t("journal.erp.col.call"), cell: (a) => t(`journal.erp.call.${a.call}`) },
          { key: "outcome", header: t("journal.erp.col.outcome"), cell: (a) => t(`journal.erp.outcome.${a.outcome}`) },
          {
            key: "said",
            header: t("journal.erp.col.said"),
            cell: (a) => [a.code, a.message, a.document_id].filter((part) => part !== null).join(" · "),
          },
        ]}
      />
    </details>
  );
}

/** A journal the ERP rejected: its message, and Correct it for those who may prepare journals in its entity. */
export function Rejected({ journal }: { journal: Journal }) {
  const workspace = useWorkspace();
  const correct = useCorrect(journal);
  const [made, setMade] = useState<{ reversal: Journal | null; copy: Journal } | null>(null);
  return (
    <Alert color="red" variant="light" title={t("journal.erp.rejectedTitle")} mb="md">
      <Stack gap="xs">
        <Text size="sm" fw={600}>
          {journal.erp_message}
        </Text>
        <Text size="sm">{t("journal.erp.rejectedHelp")}</Text>
        {made === null
          ? workspace.can("journal.prepare", journal.entity_id) && (
              <Group>
                <Button
                  color="red"
                  loading={correct.isPending}
                  onClick={() => {
                    correct.mutate(undefined, { onSuccess: setMade });
                  }}
                >
                  {t("journal.erp.correct")}
                </Button>
              </Group>
            )
          : (
              <div aria-live="polite">
                <Text size="sm" fw={600}>
                  {t("journal.erp.corrected")}
                </Text>
                <Group gap="md">
                  {made.reversal !== null && (
                    <Anchor component={Link} to={`/journals/${made.reversal.journal_id}`} size="sm">
                      {journalNumber(made.reversal)}
                    </Anchor>
                  )}
                  <Anchor component={Link} to={`/journals/${made.copy.journal_id}`} size="sm">
                    {t("journal.erp.openCopy")}: {journalNumber(made.copy)}
                  </Anchor>
                </Group>
              </div>
            )}
        {correct.isError && <ProblemNotice error={correct.error} />}
      </Stack>
    </Alert>
  );
}
