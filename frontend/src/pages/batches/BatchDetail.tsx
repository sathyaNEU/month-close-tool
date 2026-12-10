// One batch (Stage 9b; Closewise's design since Stage 14): its journals, what the caller may do to it now, and the
// caller's own drafts to add. Every move answers with the batch, so the page always shows what the server holds; a
// batch someone changed first is a 412, and the page offers to load it again.

import { Anchor, Button, Group, Modal, Stack, Text, Textarea, VisuallyHidden } from "@mantine/core";
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router";

import type { BatchVerb } from "../../api/endpoints";
import { isApiError } from "../../api/problem";
import { useBatch, useBatchChanges, useJournals } from "../../api/queries";
import type { Batch, BatchAction, JournalSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice, StatusTag } from "../../components/common";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Facts, Notice, Panel, RecordTable, type Fact, type TableColumn } from "../../ui/page";
import { JournalAmount, journalNumber, useExponents } from "../journals/shared";

const DONE: Record<BatchVerb | "add" | "remove", string> = {
  submit: t("batch.done.submit"),
  approve: t("batch.done.approve"),
  reject: t("batch.done.reject"),
  recall: t("batch.done.recall"),
  cancel: t("batch.done.cancel"),
  add: t("batch.done.add"),
  remove: t("batch.done.remove"),
};

export function BatchDetail() {
  const { batchId = "" } = useParams();
  const batch = useBatch(batchId);
  if (batch.isPending) return <Loading />;
  if (batch.isError) return <ProblemNotice error={batch.error} onRetry={() => void batch.refetch()} />;
  return <BatchView batch={batch.data} reload={() => void batch.refetch()} />;
}

function BatchView({ batch, reload }: { batch: Batch; reload: () => void }) {
  const workspace = useWorkspace();
  const changes = useBatchChanges(batch);
  const [done, setDone] = useState<string | null>(null);
  const allowed = new Set<BatchAction>(batch.allowed_actions);
  const busy = changes.add.isPending || changes.remove.isPending || changes.move.isPending;
  const error = changes.add.error ?? changes.remove.error ?? changes.move.error;
  const stale = isApiError(error) && error.status === 412;
  const reset = () => {
    changes.add.reset();
    changes.remove.reset();
    changes.move.reset();
  };
  const succeeded = (what: keyof typeof DONE) => () => {
    setDone(DONE[what]);
  };
  const mine = (j: JournalSummary) => j.created_by === workspace.me.user_id;
  const level =
    batch.status === "pending_approval" && batch.current_level !== null && batch.required_levels !== null
      ? t("journals.level", { level: batch.current_level, levels: batch.required_levels })
      : null;
  const facts: Fact[] = [
    {
      label: t("journals.col.status"),
      value: (
        <Group gap="xs">
          <StatusTag status={batch.status} />
          {level !== null && (
            <Text span size="sm" c="dimmed">
              {level}
            </Text>
          )}
        </Group>
      ),
    },
    { label: t("batch.createdBy"), value: <PersonName id={batch.created_by} /> },
    { label: t("batch.created"), value: formatDateTime(batch.created_at) },
  ];
  if (batch.submitted_at !== null) facts.push({ label: t("batch.submitted"), value: formatDateTime(batch.submitted_at) });
  if (batch.approved_at !== null) facts.push({ label: t("batch.approved"), value: formatDateTime(batch.approved_at) });
  if (batch.cancelled_at !== null) facts.push({ label: t("batch.cancelled"), value: formatDateTime(batch.cancelled_at) });
  return (
    <>
      <PageHeader
        title={t("batch.title", { description: batch.description })}
        subtitle={t("batch.intro", { entity: batch.entity_id, count: batch.journal_count })}
        crumbs={[{ label: t("nav.module.journals") }, { label: t("batches.title"), to: "/batches" }]}
        actions={
          <BatchActions
            allowed={allowed}
            busy={busy}
            onMove={(verb, reason) => {
              setDone(null);
              changes.move.mutate(reason === undefined ? { verb } : { verb, reason }, { onSuccess: succeeded(verb) });
            }}
          />
        }
      />
      {done !== null && (
        <Notice
          onClose={() => {
            setDone(null);
          }}
        >
          {done}
        </Notice>
      )}
      {error !== null && (
        <ProblemNotice
          error={error}
          {...(stale
            ? {
                onRetry: () => {
                  reset();
                  reload();
                },
              }
            : {})}
        />
      )}
      <Stack gap="lg">
        <Panel>
          <Facts items={facts} />
        </Panel>
        <Panel title={t("batch.journals")}>
          {batch.journals.length === 0 ? (
            <Empty>{t("batch.journals.none")}</Empty>
          ) : (
            <JournalRows
              label={t("batch.journals")}
              journals={batch.journals}
              action={
                allowed.has("add")
                  ? (j) =>
                      mine(j) && (
                        <Button
                          variant="subtle"
                          color="red"
                          size="xs"
                          disabled={busy}
                          onClick={() => {
                            setDone(null);
                            changes.remove.mutate(j.journal_id, { onSuccess: succeeded("remove") });
                          }}
                        >
                          {t("batch.remove")}
                          <VisuallyHidden> {journalNumber(j)}</VisuallyHidden>
                        </Button>
                      )
                  : undefined
              }
            />
          )}
        </Panel>
        {allowed.has("add") && (
          <Candidates
            batch={batch}
            busy={busy}
            onAdd={(journalId) => {
              setDone(null);
              changes.add.mutate(journalId, { onSuccess: succeeded("add") });
            }}
          />
        )}
      </Stack>
    </>
  );
}

const PAGE = 20;

/** The caller's own drafts in the batch's entity that are in no batch, a page at a time: what they may add. */
function Candidates({ batch, busy, onAdd }: { batch: Batch; busy: boolean; onAdd: (journalId: string) => void }) {
  const [cursors, setCursors] = useState<string[]>([]);
  const cursor = cursors.at(-1);
  const drafts = useJournals({
    entity_id: batch.entity_id,
    status: "draft",
    mine: true,
    unbatched: true,
    limit: PAGE,
    ...(cursor === undefined ? {} : { cursor }),
  });
  const free = drafts.data?.items ?? [];
  const next = drafts.data?.next_cursor ?? null;
  return (
    <Panel title={t("batch.add.title")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("batch.add.intro", { entity: batch.entity_id })}
        </Text>
        {drafts.isPending ? (
          <Loading />
        ) : drafts.isError ? (
          <ProblemNotice error={drafts.error} onRetry={() => void drafts.refetch()} />
        ) : free.length === 0 ? (
          <Empty>{t("batch.add.none", { entity: batch.entity_id })}</Empty>
        ) : (
          <JournalRows
            label={t("batch.add.title")}
            journals={free}
            compact
            action={(j) => (
              <Button
                variant="light"
                size="xs"
                disabled={busy}
                onClick={() => {
                  onAdd(j.journal_id);
                }}
              >
                {t("batch.add")}
                <VisuallyHidden> {journalNumber(j)}</VisuallyHidden>
              </Button>
            )}
          />
        )}
        {(cursors.length > 0 || next !== null) && (
          <Group component="nav" aria-label={t("journals.page", { page: cursors.length + 1 })} justify="flex-end" gap="xs">
            <Button
              variant="subtle"
              size="xs"
              disabled={cursors.length === 0}
              onClick={() => {
                setCursors((list) => list.slice(0, -1));
              }}
            >
              {t("journals.previous")}
            </Button>
            <Text size="sm" c="dimmed">
              {t("journals.page", { page: cursors.length + 1 })}
            </Text>
            <Button
              variant="subtle"
              size="xs"
              disabled={next === null}
              onClick={() => {
                if (next !== null) setCursors((list) => [...list, next]);
              }}
            >
              {t("journals.next")}
            </Button>
          </Group>
        )}
      </Stack>
    </Panel>
  );
}

/** Journals with a per-row action. ``compact`` leaves out what a list of the caller's own drafts doesn't need. */
function JournalRows({ label, journals, action, compact = false }: {
  label: string;
  journals: JournalSummary[];
  action?: ((j: JournalSummary) => ReactNode) | undefined;
  compact?: boolean;
}) {
  const exponent = useExponents(journals[0]?.entity_id);
  const columns: TableColumn<JournalSummary>[] = [
    {
      key: "number",
      header: t("journals.col.number"),
      cell: (j) => (
        <Anchor component={Link} to={`/journals/${j.journal_id}`} fw={600} size="sm">
          {journalNumber(j)}
        </Anchor>
      ),
    },
    { key: "date", header: t("journals.col.date"), cell: (j) => formatDate(j.accounting_date) },
    { key: "description", header: t("journals.col.description"), cell: (j) => j.description },
  ];
  if (!compact) columns.push({ key: "status", header: t("journals.col.status"), cell: (j) => <StatusTag status={j.status} /> });
  columns.push({
    key: "amount",
    header: t("journals.col.amount"),
    numeric: true,
    cell: (j) => <JournalAmount journal={j} exponent={exponent} />,
  });
  if (!compact) {
    columns.push({ key: "preparedBy", header: t("journals.col.preparedBy"), cell: (j) => <PersonName id={j.created_by} /> });
  }
  if (action !== undefined) columns.push({ key: "action", header: "", cell: action, width: 140 });
  return <RecordTable label={label} rows={journals} columns={columns} rowKey={(j) => j.journal_id} />;
}

function BatchActions({ allowed, busy, onMove }: {
  allowed: Set<BatchAction>;
  busy: boolean;
  onMove: (verb: BatchVerb, reason?: string) => void;
}) {
  const [rejecting, setRejecting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  return (
    <>
      {allowed.has("cancel") && (
        <Button
          variant="subtle"
          color="gray"
          disabled={busy}
          onClick={() => {
            setCancelling(true);
          }}
        >
          {t("batch.action.cancel")}
        </Button>
      )}
      {allowed.has("recall") && (
        <Button
          variant="default"
          disabled={busy}
          onClick={() => {
            onMove("recall");
          }}
        >
          {t("batch.action.recall")}
        </Button>
      )}
      {allowed.has("reject") && (
        <Button
          variant="outline"
          color="red"
          disabled={busy}
          onClick={() => {
            setRejecting(true);
          }}
        >
          {t("batch.action.reject")}
        </Button>
      )}
      {allowed.has("submit") && (
        <Button
          disabled={busy}
          onClick={() => {
            onMove("submit");
          }}
        >
          {t("batch.action.submit")}
        </Button>
      )}
      {allowed.has("approve") && (
        <Button
          disabled={busy}
          onClick={() => {
            onMove("approve");
          }}
        >
          {t("batch.action.approve")}
        </Button>
      )}
      <Modal
        opened={rejecting}
        onClose={() => {
          setRejecting(false);
        }}
        title={t("batch.reject.title")}
        closeButtonProps={{ "aria-label": t("app.close") }}
        size="lg"
      >
        <Stack gap="md">
          <Text size="sm">{t("batch.reject.detail")}</Text>
          <Textarea
            id="batch-reject-reason"
            label={t("journal.reject.reason")}
            description={t("journal.reject.reasonHelp")}
            value={reason}
            maxLength={2000}
            autosize
            minRows={3}
            data-autofocus
            onChange={(event) => {
              setReason(event.currentTarget.value);
            }}
          />
          <Group justify="flex-end" gap="sm">
            <Button
              variant="default"
              onClick={() => {
                setRejecting(false);
              }}
            >
              {t("journal.confirm.back")}
            </Button>
            <Button
              color="red"
              disabled={reason.trim() === ""}
              onClick={() => {
                setRejecting(false);
                onMove("reject", reason.trim());
                setReason("");
              }}
            >
              {t("batch.action.reject")}
            </Button>
          </Group>
        </Stack>
      </Modal>
      <Modal
        opened={cancelling}
        onClose={() => {
          setCancelling(false);
        }}
        title={t("batch.cancel.title")}
        closeButtonProps={{ "aria-label": t("app.close") }}
      >
        <Stack gap="md">
          <Text size="sm">{t("batch.cancel.detail")}</Text>
          <Group justify="flex-end" gap="sm">
            <Button
              variant="default"
              onClick={() => {
                setCancelling(false);
              }}
            >
              {t("journal.confirm.back")}
            </Button>
            <Button
              color="red"
              onClick={() => {
                setCancelling(false);
                onMove("cancel");
              }}
            >
              {t("batch.action.cancel")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}
