// One journal (Stage 9a): its lines, summary, approvals, history and documents, and what the caller may do to it.

import {
  Breadcrumb,
  BreadcrumbItem,
  Button,
  Column,
  FileUploaderButton,
  Grid,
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
import { Link, useNavigate, useParams } from "react-router";

import { attachmentUrl, type Verb } from "../../api/endpoints";
import { isApiError } from "../../api/problem";
import { useAttachmentChanges, useAttachments, useHistory, useJournal, useMove, useReverse, useSetup } from "../../api/queries";
import type { HistoryEntry, Journal, JournalAction } from "../../api/types";
import { Loading, Money, PageHeader, PersonName, ProblemNotice, StatusTag } from "../../components/common";
import { formatDate, formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { journalNumber } from "./shared";

const ACCEPT = [".pdf", ".png", ".jpg", ".jpeg", ".csv", ".txt", ".eml", ".xls", ".xlsx", ".docx"];
const MAX_BYTES = 10 * 1024 * 1024;

export function JournalDetail() {
  const { id = "" } = useParams();
  const journal = useJournal(id);
  if (journal.isPending) return <Loading />;
  if (journal.isError) {
    return (
      <>
        <PageHeader title={t("journals.title")}>
          <Crumbs />
        </PageHeader>
        <ProblemNotice error={journal.error} onRetry={() => void journal.refetch()} />
      </>
    );
  }
  return <Loaded journal={journal.data} />;
}

function Crumbs({ current }: { current?: string }) {
  return (
    <Breadcrumb noTrailingSlash>
      <BreadcrumbItem>
        <Link to="/journals">{t("journals.title")}</Link>
      </BreadcrumbItem>
      {current !== undefined && <BreadcrumbItem isCurrentPage>{current}</BreadcrumbItem>}
    </Breadcrumb>
  );
}

function Loaded({ journal }: { journal: Journal }) {
  const setup = useSetup(journal.entity_id);
  const exponent = setup.data?.currency_exponents[journal.currency] ?? 2;
  const template = setup.data?.templates.find((tv) => tv.template.template_id === journal.template_id)?.template;
  const accounts = new Map((setup.data?.chart.accounts ?? []).map((a) => [a.code, a.name]));
  const number = journalNumber(journal);
  return (
    <>
      <PageHeader
        title={t("journal.title", { entity: journal.entity_id, number: journal.number })}
        subtitle={
          <span className="journal-subtitle">
            <StatusTag status={journal.status} />
            <span>{journal.description}</span>
          </span>
        }
        actions={<Actions journal={journal} />}
      >
        <Crumbs current={number} />
      </PageHeader>
      <Grid narrow className="journal-grid">
        <Column sm={4} md={8} lg={11}>
          <section aria-labelledby="journal-lines" className="journal-section">
            <h2 id="journal-lines" className="section-title">
              {t("journal.lines")}
            </h2>
            <div className="table-scroll" role="region" aria-labelledby="journal-lines" tabIndex={0}>
            <Table size="sm" aria-labelledby="journal-lines">
              <TableHead>
                <TableRow>
                  <TableHeader>{t("journal.line")}</TableHeader>
                  <TableHeader>{t("journal.account")}</TableHeader>
                  <TableHeader>{t("journal.description")}</TableHeader>
                  <TableHeader>{t("journal.dimensions")}</TableHeader>
                  <TableHeader className="cell-number">{t("journal.debit")}</TableHeader>
                  <TableHeader className="cell-number">{t("journal.credit")}</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {journal.lines.map((line) => (
                  <TableRow key={line.line_no}>
                    <TableCell>{line.line_no}</TableCell>
                    <TableCell>
                      <span className="account-code">{line.account}</span> {accounts.get(line.account) ?? ""}
                    </TableCell>
                    <TableCell>{line.description}</TableCell>
                    <TableCell>
                      {Object.entries({ ...line.dimensions, ...line.values })
                        .map(([k, v]) => `${k}: ${v}`)
                        .join(", ")}
                    </TableCell>
                    <TableCell className="cell-number">
                      {line.side === "DR" && <Money minor={line.amount_minor} currency={journal.currency} exponent={exponent} bare />}
                    </TableCell>
                    <TableCell className="cell-number">
                      {line.side === "CR" && <Money minor={line.amount_minor} currency={journal.currency} exponent={exponent} bare />}
                    </TableCell>
                  </TableRow>
                ))}
                <TableRow className="totals-row">
                  <TableCell colSpan={4}>
                    {t("journal.totals")} ({journal.currency})
                  </TableCell>
                  <TableCell className="cell-number">
                    <Money minor={journal.total_debit_minor} currency={journal.currency} exponent={exponent} bare />
                  </TableCell>
                  <TableCell className="cell-number">
                    <Money minor={journal.total_credit_minor} currency={journal.currency} exponent={exponent} bare />
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
            </div>
          </section>
          <Attachments journal={journal} />
        </Column>
        <Column sm={4} md={8} lg={5}>
          <Tile className="journal-section">
            <h2 className="section-title">{t("journal.summary")}</h2>
            <dl className="facts">
              <Fact label={t("journal.entity")}>{journal.entity_id}</Fact>
              <Fact label={t("journal.period")}>{formatPeriod(journal.period)}</Fact>
              <Fact label={t("journal.date")}>{formatDate(journal.accounting_date)}</Fact>
              <Fact label={t("journal.template")}>{template?.name ?? journal.template_id}</Fact>
              <Fact label={t("journal.currency")}>{journal.currency}</Fact>
              <Fact label={t("journal.source")}>
                <Source journal={journal} />
              </Fact>
              {journal.batch_id !== null && (
                <Fact label={t("journal.batch")}>
                  <Link to={`/batches/${journal.batch_id}`}>{t("journal.batch.link")}</Link>
                </Fact>
              )}
              <Fact label={t("journal.preparedBy")}>
                <PersonName id={journal.created_by} />
              </Fact>
              {journal.submitted_at !== null && (
                <Fact label={t("journal.submittedAt")}>{formatDateTime(journal.submitted_at)}</Fact>
              )}
              {journal.approved_at !== null && (
                <Fact label={t("journal.approvedAt")}>{formatDateTime(journal.approved_at)}</Fact>
              )}
              {journal.required_levels !== null && <Fact label={t("journal.levels")}>{journal.required_levels}</Fact>}
              {journal.risk_score !== null && <Fact label={t("journal.risk")}>{journal.risk_score}</Fact>}
              {journal.auto_reverse && <Fact label={t("journal.autoReverse")}>✓</Fact>}
            </dl>
          </Tile>
          <Approvals journal={journal} />
          <History journalId={journal.journal_id} />
        </Column>
      </Grid>
    </>
  );
}

/** Where a journal came from, with the way to what made it. */
function Source({ journal }: { journal: Journal }) {
  switch (journal.source) {
    case "import":
      return (
        <>
          {t("journal.source.import")}
          {journal.import_id !== null && (
            <>
              {" · "}
              <Link to={`/journals/imports/${journal.import_id}`}>{t("journal.source.importLink")}</Link>
            </>
          )}
        </>
      );
    case "recurring":
      return <>{t("journal.source.recurring", { id: journal.recurring_id ?? "", period: formatPeriod(journal.recurring_period ?? journal.period) })}</>;
    case "reversal":
      return (
        <>
          {t("journal.source.reversal")}
          {journal.reverses_journal_id !== null && (
            <>
              {" · "}
              <Link to={`/journals/${journal.reverses_journal_id}`}>{t("journal.source.reversedLink")}</Link>
            </>
          )}
        </>
      );
    default:
      return <>{t("journal.source.manual")}</>;
  }
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="facts__row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Approvals({ journal }: { journal: Journal }) {
  return (
    <Tile className="journal-section">
      <h2 className="section-title">{t("journal.approvals")}</h2>
      {journal.approvals.length === 0 ? (
        <p className="muted">{t("journal.approvals.none")}</p>
      ) : (
        <ol className="plain-list">
          {journal.approvals.map((a) => (
            <li key={a.level}>
              <strong>{t("journal.approval.level", { level: a.level })}</strong>: <PersonName id={a.approver} />
              {a.on_behalf_of !== null && (
                <>
                  {" "}
                  ({t("journal.approval.onBehalfOf", { name: "" })}
                  <PersonName id={a.on_behalf_of} />)
                </>
              )}
              <span className="muted"> · {formatDateTime(a.approved_at)}</span>
            </li>
          ))}
        </ol>
      )}
    </Tile>
  );
}

function historyText(entry: HistoryEntry): string {
  switch (entry.action) {
    case "create":
    case "edit":
    case "submit":
    case "reject":
    case "recall":
    case "cancel":
    case "bypass":
    case "post":
      return t(`history.${entry.action}`);
    case "approve":
      return t("history.approve", { level: entry.level ?? "" });
    default:
      return t("history.other", { action: entry.action });
  }
}

function History({ journalId }: { journalId: string }) {
  const history = useHistory(journalId);
  return (
    <Tile className="journal-section">
      <h2 className="section-title">{t("journal.history")}</h2>
      {history.isPending ? (
        <Loading />
      ) : history.isError ? (
        <ProblemNotice error={history.error} lowContrast />
      ) : (
        <ol className="timeline">
          {history.data.items.map((entry) => (
            <li key={entry.history_id}>
              <span className="timeline__what">{historyText(entry)}</span> <PersonName id={entry.actor} />
              <span className="muted"> · {formatDateTime(entry.at)}</span>
              {entry.reason !== null && <blockquote className="timeline__reason">{entry.reason}</blockquote>}
            </li>
          ))}
        </ol>
      )}
    </Tile>
  );
}

function readBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      resolve(typeof reader.result === "string" ? reader.result.replace(/^data:[^,]*,/, "") : "");
    };
    reader.onerror = () => {
      reject(reader.error ?? new Error("the file couldn't be read"));
    };
    reader.readAsDataURL(file);
  });
}

function Attachments({ journal }: { journal: Journal }) {
  const attachments = useAttachments(journal.journal_id);
  const { attach, remove } = useAttachmentChanges(journal.journal_id);
  const canAttach = journal.allowed_actions.includes("attach");
  const [tooBig, setTooBig] = useState(false);
  const live = (attachments.data?.items ?? []).filter((a) => a.removed_at === null);
  return (
    <section aria-labelledby="journal-attachments" className="journal-section">
      <h2 id="journal-attachments" className="section-title">
        {t("journal.attachments")}
      </h2>
      {attachments.isPending ? (
        <Loading />
      ) : attachments.isError ? (
        <ProblemNotice error={attachments.error} lowContrast />
      ) : live.length === 0 ? (
        <p className="muted">{t("journal.attachments.none")}</p>
      ) : (
        <ul className="plain-list">
          {live.map((a) => (
            <li key={a.attachment_id}>
              <a href={attachmentUrl(journal.journal_id, a.attachment_id)} download={a.file_name}>
                {a.file_name}
              </a>
              <span className="muted"> · {Math.ceil(a.size_bytes / 1024)} KB · </span>
              <PersonName id={a.uploaded_by} />
              {canAttach && (
                <Button
                  kind="ghost"
                  size="sm"
                  onClick={() => {
                    remove.mutate(a.attachment_id);
                  }}
                >
                  {t("journal.attachments.remove")}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canAttach && (
        <div className="attach">
          <FileUploaderButton
            labelText={t("journal.attachments.add")}
            buttonKind="tertiary"
            size="sm"
            accept={ACCEPT}
            disableLabelChanges
            onChange={(event: React.ChangeEvent<HTMLInputElement>) => {
              const file = event.target.files?.[0];
              if (file === undefined) return;
              setTooBig(file.size > MAX_BYTES);
              if (file.size > MAX_BYTES) return;
              void readBase64(file).then((content) => {
                attach.mutate({
                  file_name: file.name,
                  content_type: file.type || "application/octet-stream",
                  content_base64: content,
                });
              });
            }}
          />
          <p className="helper">{t("journal.attachments.addHelp")}</p>
          {tooBig && <InlineNotification kind="error" title={t("journal.attachments.addHelp")} hideCloseButton lowContrast />}
          {attach.isError && <ProblemNotice error={attach.error} lowContrast />}
          {remove.isError && <ProblemNotice error={remove.error} lowContrast />}
        </div>
      )}
    </section>
  );
}

const DONE: Record<Verb | "reverse", string> = {
  submit: t("journal.done.submit"),
  approve: t("journal.done.approve"),
  reject: t("journal.done.reject"),
  recall: t("journal.done.recall"),
  cancel: t("journal.done.cancel"),
  reverse: t("journal.done.reverse"),
};

function Actions({ journal }: { journal: Journal }) {
  const navigate = useNavigate();
  const move = useMove(journal);
  const reverse = useReverse(journal);
  const [rejecting, setRejecting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const allowed = new Set<JournalAction>(journal.allowed_actions);
  const busy = move.isPending || reverse.isPending;
  const act = (verb: Verb, why?: string) => {
    setDone(null);
    move.mutate(why === undefined ? { verb } : { verb, reason: why }, {
      onSuccess: () => {
        setDone(DONE[verb]);
      },
    });
  };
  const error = move.error ?? reverse.error;
  const changed = isApiError(error) && error.status === 412;
  return (
    <div className="journal-actions">
      <div className="journal-actions__buttons">
        {allowed.has("edit") && (
          <Button
            kind="secondary"
            disabled={busy}
            onClick={() => {
              void navigate(`/journals/${journal.journal_id}/edit`);
            }}
          >
            {t("journal.action.edit")}
          </Button>
        )}
        {allowed.has("submit") && (
          <Button disabled={busy} onClick={() => { act("submit"); }}>
            {t("journal.action.submit")}
          </Button>
        )}
        {allowed.has("recall") && (
          <Button kind="secondary" disabled={busy} onClick={() => { act("recall"); }}>
            {t("journal.action.recall")}
          </Button>
        )}
        {allowed.has("reject") && (
          <Button
            kind="danger--tertiary"
            disabled={busy}
            onClick={() => {
              setRejecting(true);
            }}
          >
            {t("journal.action.reject")}
          </Button>
        )}
        {allowed.has("approve") && (
          <Button disabled={busy} onClick={() => { act("approve"); }}>
            {t("journal.action.approve")}
          </Button>
        )}
        {allowed.has("reverse") && (
          <Button
            kind="tertiary"
            disabled={busy}
            onClick={() => {
              setDone(null);
              reverse.mutate(undefined, {
                onSuccess: (created) => {
                  void navigate(`/journals/${created.journal_id}`);
                },
              });
            }}
          >
            {t("journal.action.reverse")}
          </Button>
        )}
        {allowed.has("cancel") && (
          <Button
            kind="ghost"
            disabled={busy}
            onClick={() => {
              setCancelling(true);
            }}
          >
            {t("journal.action.cancel")}
          </Button>
        )}
      </div>
      <div aria-live="polite" className="journal-actions__status">
        {done !== null && <InlineNotification kind="success" title={done} lowContrast onClose={() => { setDone(null); }} />}
      </div>
      {error !== null && (
        <ProblemNotice
          error={error}
          {...(changed
            ? {
                onRetry: () => {
                  move.reset();
                  reverse.reset();
                  window.location.reload();
                },
              }
            : {})}
        />
      )}
      <Modal
        open={rejecting}
        danger
        modalHeading={t("journal.reject.title", { entity: journal.entity_id, number: journal.number })}
        primaryButtonText={t("journal.action.reject")}
        secondaryButtonText={t("journal.confirm.back")}
        primaryButtonDisabled={reason.trim() === ""}
        onRequestClose={() => {
          setRejecting(false);
        }}
        onRequestSubmit={() => {
          setRejecting(false);
          act("reject", reason.trim());
          setReason("");
        }}
      >
        <TextArea
          id="reject-reason"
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
        modalHeading={t("journal.cancel.title", { entity: journal.entity_id, number: journal.number })}
        primaryButtonText={t("journal.action.cancel")}
        secondaryButtonText={t("journal.confirm.back")}
        onRequestClose={() => {
          setCancelling(false);
        }}
        onRequestSubmit={() => {
          setCancelling(false);
          act("cancel");
        }}
      >
        <p>{t("journal.cancel.detail")}</p>
      </Modal>
    </div>
  );
}
