// One batch (Stage 9b): its journals, what the caller may do to it now, and the caller's own drafts to add. Every
// move answers with the batch, so the page always shows what the server holds; a batch someone changed first is a
// 412, and the page offers to load it again.

import {
  Breadcrumb,
  BreadcrumbItem,
  Button,
  InlineNotification,
  Modal,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  TextArea,
  Tile,
} from "@carbon/react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import type { BatchVerb } from "../../api/endpoints";
import { isApiError } from "../../api/problem";
import { useBatch, useBatchChanges, useJournals } from "../../api/queries";
import type { Batch, BatchAction, JournalSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice, StatusTag } from "../../components/common";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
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
  return (
    <>
      <PageHeader
        title={t("batch.title", { description: batch.description })}
        subtitle={t("batch.intro", { entity: batch.entity_id, count: batch.journal_count })}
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
      >
        <Breadcrumb noTrailingSlash>
          <BreadcrumbItem>
            <Link to="/batches">{t("batches.title")}</Link>
          </BreadcrumbItem>
        </Breadcrumb>
      </PageHeader>
      <div aria-live="polite" className="journal-actions__status">
        {done !== null && (
          <InlineNotification
            kind="success"
            title={done}
            lowContrast
            onClose={() => {
              setDone(null);
            }}
          />
        )}
      </div>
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
      <Tile className="journal-section">
        <dl className="facts">
          <div className="facts__row">
            <dt>{t("journals.col.status")}</dt>
            <dd>
              <StatusTag status={batch.status} />
              {batch.status === "pending_approval" && batch.current_level !== null && batch.required_levels !== null && (
                <span className="muted"> {t("journals.level", { level: batch.current_level, levels: batch.required_levels })}</span>
              )}
            </dd>
          </div>
          <Fact label={t("batch.createdBy")}>
            <PersonName id={batch.created_by} />
          </Fact>
          <Fact label={t("batch.created")}>{formatDateTime(batch.created_at)}</Fact>
          {batch.submitted_at !== null && <Fact label={t("batch.submitted")}>{formatDateTime(batch.submitted_at)}</Fact>}
          {batch.approved_at !== null && <Fact label={t("batch.approved")}>{formatDateTime(batch.approved_at)}</Fact>}
          {batch.cancelled_at !== null && <Fact label={t("batch.cancelled")}>{formatDateTime(batch.cancelled_at)}</Fact>}
        </dl>
      </Tile>
      <section aria-labelledby="batch-journals" className="journal-section">
        <h2 id="batch-journals" className="section-title">
          {t("batch.journals")}
        </h2>
        {batch.journals.length === 0 ? (
          <p className="muted">{t("batch.journals.none")}</p>
        ) : (
          <JournalRows
            label={t("batch.journals")}
            journals={batch.journals}
            action={
              allowed.has("add")
                ? (j) =>
                    mine(j) && (
                      <Button
                        kind="ghost"
                        size="sm"
                        disabled={busy}
                        onClick={() => {
                          setDone(null);
                          changes.remove.mutate(j.journal_id, { onSuccess: succeeded("remove") });
                        }}
                      >
                        {t("batch.remove")}
                        <span className="cds--visually-hidden"> {journalNumber(j)}</span>
                      </Button>
                    )
                : undefined
            }
          />
        )}
      </section>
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
    </>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="facts__row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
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
    <section aria-labelledby="batch-candidates" className="journal-section">
      <h2 id="batch-candidates" className="section-title">
        {t("batch.add.title")}
      </h2>
      <p className="muted helper-block">{t("batch.add.intro", { entity: batch.entity_id })}</p>
      {drafts.isPending ? (
        <Loading />
      ) : drafts.isError ? (
        <ProblemNotice error={drafts.error} onRetry={() => void drafts.refetch()} lowContrast />
      ) : free.length === 0 ? (
        <p className="empty-state">{t("batch.add.none", { entity: batch.entity_id })}</p>
      ) : (
        <JournalRows
          label={t("batch.add.title")}
          journals={free}
          compact
          action={(j) => (
            <Button
              kind="tertiary"
              size="sm"
              disabled={busy}
              onClick={() => {
                onAdd(j.journal_id);
              }}
            >
              {t("batch.add")}
              <span className="cds--visually-hidden"> {journalNumber(j)}</span>
            </Button>
          )}
        />
      )}
      {(cursors.length > 0 || next !== null) && (
        <div className="pager">
          <Button
            kind="ghost"
            size="sm"
            disabled={cursors.length === 0}
            onClick={() => {
              setCursors((list) => list.slice(0, -1));
            }}
          >
            {t("journals.previous")}
          </Button>
          <span className="muted">{t("journals.page", { page: cursors.length + 1 })}</span>
          <Button
            kind="ghost"
            size="sm"
            disabled={next === null}
            onClick={() => {
              if (next !== null) setCursors((list) => [...list, next]);
            }}
          >
            {t("journals.next")}
          </Button>
        </div>
      )}
    </section>
  );
}

/** Journals with a per-row action. ``compact`` leaves out what a list of the caller's own drafts doesn't need. */
function JournalRows({ label, journals, action, compact = false }: {
  label: string;
  journals: JournalSummary[];
  action?: ((j: JournalSummary) => React.ReactNode) | undefined;
  compact?: boolean;
}) {
  const exponent = useExponents(journals[0]?.entity_id);
  return (
    <div className="table-scroll" role="region" aria-label={label} tabIndex={0}>
      <Table size="md" aria-label={label}>
        <TableHead>
          <TableRow>
            <TableHeader>{t("journals.col.number")}</TableHeader>
            <TableHeader>{t("journals.col.date")}</TableHeader>
            <TableHeader>{t("journals.col.description")}</TableHeader>
            {!compact && <TableHeader>{t("journals.col.status")}</TableHeader>}
            <TableHeader className="cell-number">{t("journals.col.amount")}</TableHeader>
            {!compact && <TableHeader>{t("journals.col.preparedBy")}</TableHeader>}
            {action !== undefined && <TableHeader>{""}</TableHeader>}
          </TableRow>
        </TableHead>
        <TableBody>
          {journals.map((j) => (
            <TableRow key={j.journal_id}>
              <TableCell>
                <Link to={`/journals/${j.journal_id}`}>{journalNumber(j)}</Link>
              </TableCell>
              <TableCell className="cell-date">{formatDate(j.accounting_date)}</TableCell>
              <TableCell>
                <span className="cell-description">{j.description}</span>
              </TableCell>
              {!compact && (
                <TableCell>
                  <StatusTag status={j.status} />
                </TableCell>
              )}
              <TableCell className="cell-number">
                <JournalAmount journal={j} exponent={exponent} />
              </TableCell>
              {!compact && (
                <TableCell>
                  <PersonName id={j.created_by} />
                </TableCell>
              )}
              {action !== undefined && <TableCell>{action(j)}</TableCell>}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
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
      {allowed.has("submit") && (
        <Button disabled={busy} onClick={() => { onMove("submit"); }}>
          {t("batch.action.submit")}
        </Button>
      )}
      {allowed.has("recall") && (
        <Button kind="secondary" disabled={busy} onClick={() => { onMove("recall"); }}>
          {t("batch.action.recall")}
        </Button>
      )}
      {allowed.has("reject") && (
        <Button kind="danger--tertiary" disabled={busy} onClick={() => { setRejecting(true); }}>
          {t("batch.action.reject")}
        </Button>
      )}
      {allowed.has("approve") && (
        <Button disabled={busy} onClick={() => { onMove("approve"); }}>
          {t("batch.action.approve")}
        </Button>
      )}
      {allowed.has("cancel") && (
        <Button kind="ghost" disabled={busy} onClick={() => { setCancelling(true); }}>
          {t("batch.action.cancel")}
        </Button>
      )}
      <Modal
        open={rejecting}
        danger
        modalHeading={t("batch.reject.title")}
        primaryButtonText={t("batch.action.reject")}
        secondaryButtonText={t("journal.confirm.back")}
        primaryButtonDisabled={reason.trim() === ""}
        onRequestClose={() => {
          setRejecting(false);
        }}
        onRequestSubmit={() => {
          setRejecting(false);
          onMove("reject", reason.trim());
          setReason("");
        }}
      >
        <p className="helper-block">{t("batch.reject.detail")}</p>
        <TextArea
          id="batch-reject-reason"
          labelText={t("journal.reject.reason")}
          helperText={t("journal.reject.reasonHelp")}
          value={reason}
          maxLength={2000}
          onChange={(e) => {
            setReason(e.target.value);
          }}
        />
      </Modal>
      <Modal
        open={cancelling}
        danger
        modalHeading={t("batch.cancel.title")}
        primaryButtonText={t("batch.action.cancel")}
        secondaryButtonText={t("journal.confirm.back")}
        onRequestClose={() => {
          setCancelling(false);
        }}
        onRequestSubmit={() => {
          setCancelling(false);
          onMove("cancel");
        }}
      >
        <p>{t("batch.cancel.detail")}</p>
      </Modal>
    </>
  );
}
