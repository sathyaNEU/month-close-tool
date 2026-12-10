// One journal (Stage 9a; Closewise's design since Stage 14): its lines, summary, approvals, history and documents, and
// what the caller may do to it.

import { Attachment as AttachmentIcon, CheckmarkFilled } from "../../ui/icons";
import {
  Alert,
  Anchor,
  Blockquote,
  Box,
  Button,
  FileButton,
  Grid,
  Group,
  Modal,
  Stack,
  Table,
  Text,
  Textarea,
  Timeline,
} from "@mantine/core";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { attachmentUrl, type Verb } from "../../api/endpoints";
import { isApiError } from "../../api/problem";
import {
  useAttachmentChanges,
  useAttachments,
  useCopy,
  useHistory,
  useJournal,
  useMove,
  useReverse,
  useSetup,
} from "../../api/queries";
import type { HistoryEntry, Journal, JournalAction } from "../../api/types";
import { Loading, Money, PageHeader, PersonName, ProblemNotice, StatusTag } from "../../components/common";
import { formatDate, formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { useWorkspace } from "../../app/workspace";
import { Empty, Facts, Notice, Panel, type Crumb, type Fact } from "../../ui/page";
import { Comments, Links } from "./Discussion";
import { ErpPanel, Rejected } from "./ErpPanel";
import { journalNumber } from "./shared";

const ACCEPT = [".pdf", ".png", ".jpg", ".jpeg", ".csv", ".txt", ".eml", ".xls", ".xlsx", ".docx"].join(",");
const MAX_BYTES = 10 * 1024 * 1024;

const crumbs = (current?: string): Crumb[] => [
  { label: t("nav.module.journals") },
  { label: t("journals.title"), to: "/journals" },
  ...(current === undefined ? [] : [{ label: current }]),
];

export function JournalDetail() {
  const { id = "" } = useParams();
  const journal = useJournal(id);
  if (journal.isPending) return <Loading />;
  if (journal.isError) {
    return (
      <>
        <PageHeader title={t("journals.title")} crumbs={crumbs()} />
        <ProblemNotice error={journal.error} onRetry={() => void journal.refetch()} />
      </>
    );
  }
  return <Loaded journal={journal.data} />;
}

const DONE: Record<Verb | "reverse", string> = {
  submit: t("journal.done.submit"),
  approve: t("journal.done.approve"),
  reject: t("journal.done.reject"),
  recall: t("journal.done.recall"),
  cancel: t("journal.done.cancel"),
  reverse: t("journal.done.reverse"),
};

function Loaded({ journal }: { journal: Journal }) {
  const navigate = useNavigate();
  const setup = useSetup(journal.entity_id);
  const move = useMove(journal);
  const reverse = useReverse(journal);
  const copy = useCopy(journal); // Stage 16c: a new draft with its content
  const workspace = useWorkspace();
  const [done, setDone] = useState<string | null>(null);
  const exponent = setup.data?.currency_exponents[journal.currency] ?? 2;
  const template = setup.data?.templates.find((tv) => tv.template.template_id === journal.template_id)?.template;
  const accounts = new Map((setup.data?.chart.accounts ?? []).map((a) => [a.code, a.name]));
  const act = (verb: Verb, why?: string) => {
    setDone(null);
    move.mutate(why === undefined ? { verb } : { verb, reason: why }, {
      onSuccess: () => {
        setDone(DONE[verb]);
      },
    });
  };
  const error = move.error ?? reverse.error ?? copy.error;
  const changed = isApiError(error) && error.status === 412;
  return (
    <>
      <PageHeader
        title={t("journal.title", { entity: journal.entity_id, number: journal.number })}
        subtitle={journal.description}
        crumbs={crumbs(journalNumber(journal))}
        status={<StatusTag status={journal.status} />}
        actions={
          <Actions
            journal={journal}
            busy={move.isPending || reverse.isPending || copy.isPending}
            onMove={act}
            {...(workspace.can("journal.prepare", journal.entity_id)
              ? {
                  onCopy: () => {
                    setDone(null);
                    copy.mutate(undefined, {
                      onSuccess: (created) => {
                        void navigate(`/journals/${created.journal_id}`);
                      },
                    });
                  },
                }
              : {})}
            onReverse={() => {
              setDone(null);
              reverse.mutate(undefined, {
                onSuccess: (created) => {
                  void navigate(`/journals/${created.journal_id}`);
                },
              });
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
          {...(changed
            ? {
                onRetry: () => {
                  move.reset();
                  reverse.reset();
                  copy.reset();
                  window.location.reload();
                },
              }
            : {})}
        />
      )}
      {journal.status === "erp_rejected" && <Rejected journal={journal} />}
      <Grid gap="lg">
        <Grid.Col span={{ base: 12, lg: 8 }}>
          <Stack gap="lg">
            <Panel title={t("journal.lines")}>
              <Lines journal={journal} accounts={accounts} exponent={exponent} />
            </Panel>
            <Attachments journal={journal} />
            <Links journal={journal} />
            <Comments journal={journal} />
          </Stack>
        </Grid.Col>
        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Stack gap="lg">
            <Panel title={t("journal.summary")}>
              <Facts items={summary(journal, template?.name)} />
            </Panel>
            <ErpPanel journal={journal} />
            <Approvals journal={journal} />
            <History journalId={journal.journal_id} />
          </Stack>
        </Grid.Col>
      </Grid>
    </>
  );
}

function Lines({ journal, accounts, exponent }: { journal: Journal; accounts: Map<string, string>; exponent: number }) {
  const label = t("journal.lines");
  const amount = (minor: bigint) => <Money minor={minor} currency={journal.currency} exponent={exponent} bare />;
  const numeric = { textAlign: "right", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;
  return (
    <Box className="table-scroll" role="region" aria-label={label} tabIndex={0}>
      <Table aria-label={label} verticalSpacing="sm" highlightOnHover className="cw-table">
        <Table.Thead>
          <Table.Tr>
            <Table.Th w={56}>{t("journal.line")}</Table.Th>
            <Table.Th>{t("journal.account")}</Table.Th>
            <Table.Th>{t("journal.description")}</Table.Th>
            <Table.Th>{t("journal.dimensions")}</Table.Th>
            <Table.Th style={numeric}>{t("journal.debit")}</Table.Th>
            <Table.Th style={numeric}>{t("journal.credit")}</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {journal.lines.map((line) => (
            <Table.Tr key={line.line_no}>
              <Table.Td>{line.line_no}</Table.Td>
              <Table.Td>
                <Text span size="sm" ff="monospace" fw={600}>
                  {line.account}
                </Text>{" "}
                {accounts.get(line.account) ?? ""}
              </Table.Td>
              <Table.Td>{line.description}</Table.Td>
              <Table.Td>
                {Object.entries({ ...line.dimensions, ...line.values })
                  .map(([k, v]) => `${k}: ${v}`)
                  .join(", ")}
              </Table.Td>
              <Table.Td style={numeric}>{line.side === "DR" && amount(line.amount_minor)}</Table.Td>
              <Table.Td style={numeric}>{line.side === "CR" && amount(line.amount_minor)}</Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
        <Table.Tfoot>
          <Table.Tr fw={650}>
            <Table.Td colSpan={4}>
              {t("journal.totals")} ({journal.currency})
            </Table.Td>
            <Table.Td style={numeric}>{amount(journal.total_debit_minor)}</Table.Td>
            <Table.Td style={numeric}>{amount(journal.total_credit_minor)}</Table.Td>
          </Table.Tr>
        </Table.Tfoot>
      </Table>
    </Box>
  );
}

function summary(journal: Journal, templateName: string | undefined): Fact[] {
  const facts: Fact[] = [
    { label: t("journal.entity"), value: journal.entity_id },
    { label: t("journal.period"), value: formatPeriod(journal.period) },
    ...(journal.original_period !== null // Stage 16b: booked in a later period than the one it belongs to
      ? [{ label: t("journal.priorPeriodLabel"), value: t("journal.priorPeriod", { period: formatPeriod(journal.original_period) }) }]
      : []),
    { label: t("journal.date"), value: formatDate(journal.accounting_date) },
    { label: t("journal.template"), value: templateName ?? journal.template_id },
    { label: t("journal.currency"), value: journal.currency },
    { label: t("journal.source"), value: <Source journal={journal} /> },
  ];
  if (journal.batch_id !== null) {
    facts.push({
      label: t("journal.batch"),
      value: (
        <Anchor component={Link} to={`/batches/${journal.batch_id}`} size="sm">
          {t("journal.batch.link")}
        </Anchor>
      ),
    });
  }
  facts.push({ label: t("journal.preparedBy"), value: <PersonName id={journal.created_by} /> });
  if (journal.submitted_at !== null) facts.push({ label: t("journal.submittedAt"), value: formatDateTime(journal.submitted_at) });
  if (journal.approved_at !== null) facts.push({ label: t("journal.approvedAt"), value: formatDateTime(journal.approved_at) });
  if (journal.required_levels !== null) facts.push({ label: t("journal.levels"), value: journal.required_levels });
  if (journal.risk_score !== null) facts.push({ label: t("journal.risk"), value: journal.risk_score });
  if (journal.auto_reverse) facts.push({ label: t("journal.autoReverse"), value: "✓" });
  return facts;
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
              <Anchor component={Link} to={`/journals/imports/${journal.import_id}`} size="sm">
                {t("journal.source.importLink")}
              </Anchor>
            </>
          )}
        </>
      );
    case "recurring":
      return (
        <>
          {t("journal.source.recurring", {
            id: journal.recurring_id ?? "",
            period: formatPeriod(journal.recurring_period ?? journal.period),
          })}
        </>
      );
    case "reversal":
      return (
        <>
          {t("journal.source.reversal")}
          {journal.reverses_journal_id !== null && (
            <>
              {" · "}
              <Anchor component={Link} to={`/journals/${journal.reverses_journal_id}`} size="sm">
                {t("journal.source.reversedLink")}
              </Anchor>
            </>
          )}
        </>
      );
    case "matching":
      return <>{t("journal.source.matching")}</>;
    case "rule": // Stage 16b: made by a journal rule's run
      return (
        <>
          {t("journal.source.rule", { id: journal.rule_id ?? "", version: journal.rule_version ?? "" })}
          {journal.rule_id !== null && (
            <>
              {" · "}
              <Anchor component={Link} to={`/journal-rules/${encodeURIComponent(journal.rule_id)}`} size="sm">
                {t("journal.source.ruleLink")}
              </Anchor>
            </>
          )}
        </>
      );
    default:
      return <>{t("journal.source.manual")}</>;
  }
}

function Approvals({ journal }: { journal: Journal }) {
  return (
    <Panel title={t("journal.approvals")}>
      {journal.approvals.length === 0 ? (
        <Empty>{t("journal.approvals.none")}</Empty>
      ) : (
        <Stack gap="xs" component="ol" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {journal.approvals.map((a) => (
            <Group key={a.level} component="li" gap={8} wrap="nowrap" align="flex-start">
              <Box c="teal.7" pt={2}>
                <CheckmarkFilled size={16} aria-hidden />
              </Box>
              <Text size="sm">
                <Text span fw={600} size="sm">
                  {t("journal.approval.level", { level: a.level })}
                </Text>
                : <PersonName id={a.approver} />
                {a.on_behalf_of !== null && (
                  <>
                    {" "}
                    ({t("journal.approval.onBehalfOf", { name: "" })}
                    <PersonName id={a.on_behalf_of} />)
                  </>
                )}
                <Text span size="sm" c="dimmed">
                  {" "}
                  · {formatDateTime(a.approved_at)}
                </Text>
              </Text>
            </Group>
          ))}
        </Stack>
      )}
    </Panel>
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
    <Panel title={t("journal.history")}>
      {history.isPending ? (
        <Loading />
      ) : history.isError ? (
        <ProblemNotice error={history.error} />
      ) : (
        <Timeline active={history.data.items.length} bulletSize={14} lineWidth={2} color="teal">
          {history.data.items.map((entry) => (
            <Timeline.Item key={entry.history_id} title={<Text span size="sm" fw={600}>{historyText(entry)}</Text>}>
              <Text size="sm" c="dimmed">
                <PersonName id={entry.actor} /> · {formatDateTime(entry.at)}
              </Text>
              {entry.reason !== null && (
                <Blockquote color="gray" p="xs" mt={6} fz="sm" radius="sm">
                  {entry.reason}
                </Blockquote>
              )}
            </Timeline.Item>
          ))}
        </Timeline>
      )}
    </Panel>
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
    <Panel
      title={t("journal.attachments")}
      action={
        canAttach && (
          <FileButton
            accept={ACCEPT}
            onChange={(file) => {
              if (file === null) return;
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
          >
            {(props) => (
              <Button {...props} variant="light" size="xs" leftSection={<AttachmentIcon size={14} />} loading={attach.isPending}>
                {t("journal.attachments.add")}
              </Button>
            )}
          </FileButton>
        )
      }
    >
      <Stack gap="sm">
        {attachments.isPending ? (
          <Loading />
        ) : attachments.isError ? (
          <ProblemNotice error={attachments.error} />
        ) : live.length === 0 ? (
          <Empty>{t("journal.attachments.none")}</Empty>
        ) : (
          <Stack gap={6} component="ul" style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {live.map((a) => (
              <Group key={a.attachment_id} component="li" gap="xs" wrap="nowrap">
                <Anchor href={attachmentUrl(journal.journal_id, a.attachment_id)} download={a.file_name} size="sm" fw={600}>
                  {a.file_name}
                </Anchor>
                <Text size="sm" c="dimmed">
                  · {Math.ceil(a.size_bytes / 1024)} KB ·
                </Text>
                <Text size="sm">
                  <PersonName id={a.uploaded_by} />
                </Text>
                {canAttach && (
                  <Button
                    variant="subtle"
                    color="red"
                    size="compact-xs"
                    ml="auto"
                    onClick={() => {
                      remove.mutate(a.attachment_id);
                    }}
                  >
                    {t("journal.attachments.remove")}
                  </Button>
                )}
              </Group>
            ))}
          </Stack>
        )}
        {canAttach && (
          <Text size="xs" c="dimmed">
            {t("journal.attachments.addHelp")}
          </Text>
        )}
        {tooBig && (
          <Alert color="red" variant="light">
            {t("journal.attachments.addHelp")}
          </Alert>
        )}
        {attach.isError && <ProblemNotice error={attach.error} />}
        {remove.isError && <ProblemNotice error={remove.error} />}
      </Stack>
    </Panel>
  );
}

function Actions({ journal, busy, onMove, onReverse, onCopy }: {
  journal: Journal;
  busy: boolean;
  onMove: (verb: Verb, reason?: string) => void;
  onReverse: () => void;
  onCopy?: () => void;
}) {
  const navigate = useNavigate();
  const [rejecting, setRejecting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const allowed = new Set<JournalAction>(journal.allowed_actions);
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
          {t("journal.action.cancel")}
        </Button>
      )}
      {allowed.has("reverse") && (
        <Button variant="default" disabled={busy} onClick={onReverse}>
          {t("journal.action.reverse")}
        </Button>
      )}
      {onCopy !== undefined && (
        <Button variant="default" disabled={busy} onClick={onCopy}>
          {t("journal.action.copy")}
        </Button>
      )}
      {allowed.has("edit") && (
        <Button
          variant="default"
          disabled={busy}
          onClick={() => {
            void navigate(`/journals/${journal.journal_id}/edit`);
          }}
        >
          {t("journal.action.edit")}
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
          {t("journal.action.recall")}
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
          {t("journal.action.reject")}
        </Button>
      )}
      {allowed.has("submit") && (
        <Button
          disabled={busy}
          onClick={() => {
            onMove("submit");
          }}
        >
          {t("journal.action.submit")}
        </Button>
      )}
      {allowed.has("approve") && (
        <Button
          disabled={busy}
          onClick={() => {
            onMove("approve");
          }}
        >
          {t("journal.action.approve")}
        </Button>
      )}
      <Modal
        opened={rejecting}
        onClose={() => {
          setRejecting(false);
        }}
        title={t("journal.reject.title", { entity: journal.entity_id, number: journal.number })}
        closeButtonProps={{ "aria-label": t("app.close") }}
        size="lg"
      >
        <Stack gap="md">
          <Textarea
            id="reject-reason"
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
              {t("journal.action.reject")}
            </Button>
          </Group>
        </Stack>
      </Modal>
      <Modal
        opened={cancelling}
        onClose={() => {
          setCancelling(false);
        }}
        title={t("journal.cancel.title", { entity: journal.entity_id, number: journal.number })}
        closeButtonProps={{ "aria-label": t("app.close") }}
      >
        <Stack gap="md">
          <Text size="sm">{t("journal.cancel.detail")}</Text>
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
              {t("journal.action.cancel")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}
