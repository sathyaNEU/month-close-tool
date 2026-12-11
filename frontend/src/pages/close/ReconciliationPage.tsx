// One account reconciliation (Stage 8c; Closewise's design since Stage 14): its balances and the unexplained
// difference, its reconciling items and their ages, its sign-offs and history, and the moves open to the signed-in
// person, as the server lists them. Stage 17b: a bank reconciliation's layout, and a prepaid or accrual one's schedule.
// Stage 17d-3: a daily reconciliation's business days.

import {
  Anchor,
  Badge,
  Blockquote,
  Button,
  Grid,
  Group,
  Modal,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
  Textarea,
  TextInput,
} from "@mantine/core";
import { useState } from "react";
import { Link, useParams } from "react-router";

import type { NewActionPlan, NewReconItem, ReconVerb } from "../../api/endpoints";
import {
  useReconciliation,
  useReconciliationChanges,
  useReconciliationMatchingItems,
  useSetup,
} from "../../api/queries";
import type {
  MatchingSection,
  Person,
  ReconAction,
  ReconciliationDetail,
  ReconItem,
  ReconMatchingItem,
} from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Pager, usePager } from "../../components/Pager";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { PeoplePicker } from "../../components/PeoplePicker";
import { formatDate, formatDateTime, formatMoney, formatPeriod, parseAmount } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Facts, Notice, Panel, RecordTable, type Fact, type TableColumn } from "../../ui/page";
import { ChecklistPanel, StatementDialog } from "./ReconciliationChecklist";
import { DaysPanel } from "./ReconciliationDays";
import { DoneForm, PlanForm, PlanSummary } from "./ReconciliationPlans";
import { AddLine, BankPanel, SchedulePanel } from "./ReconciliationSchedule";
import { finishable, plannable, planOf } from "./plans";
import { AGE_BUCKETS, ITEM_KINDS, RISK_COLOR, STATUS_COLOR, accountsOf, differenceState } from "./recs";

type Asking = "send-back" | "reopen" | null;

export function ReconciliationPage() {
  const { entityId = "", period = "", profileId = "" } = useParams();
  const rec = useReconciliation(entityId, period, profileId);
  const setup = useSetup(entityId);
  const workspace = useWorkspace();
  const changes = useReconciliationChanges(entityId, period);
  const [asking, setAsking] = useState<Asking>(null);
  const [affirming, setAffirming] = useState<"prepare" | "review" | "approve" | null>(null); // Stage 17c-2
  const [reason, setReason] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  if (rec.isPending) return <Loading />;
  if (rec.isError) return <ProblemNotice error={rec.error} onRetry={() => void rec.refetch()} />;
  const r = rec.data;
  const exponent = setup.data?.currency_exponents[r.currency] ?? 2;
  const allowed = new Set<ReconAction>(r.allowed_actions);
  const busy =
    changes.move.isPending ||
    changes.addItem.isPending ||
    changes.moveItem.isPending ||
    changes.addLine.isPending ||
    changes.moveLine.isPending ||
    changes.setPlan.isPending ||
    changes.completePlan.isPending ||
    changes.answer.isPending ||
    changes.explainDay.isPending;
  // Stage 15e-3: a refresh of a reconciliation supported by a match set reads its items too, and says so
  const fromMatching = r.supporting_source === "match_set";
  const move = (verb: ReconVerb, body?: object) => {
    setSaid(null);
    changes.move.mutate(body === undefined ? { profileId, verb } : { profileId, verb, body }, {
      onSuccess: () => {
        setSaid(verb === "refresh" && fromMatching ? t("recs.done.refreshMatching") : t(`recs.done.${verb}`));
      },
    });
  };
  const plain: { verb: ReconVerb; action: ReconAction }[] = [
    { verb: "refresh", action: "refresh" },
    { verb: "prepare", action: "prepare" },
    { verb: "review", action: "review" },
    { verb: "approve", action: "approve" },
  ];
  const title = `${r.account} ${r.name}${r.group_accounts.length > 0 ? ` ${t("recs.groupOf", { count: r.group_accounts.length })}` : ""}`;
  return (
    <>
      <PageHeader
        title={title}
        subtitle={t("recs.detailIntro", { entity: r.entity_id, period: formatPeriod(r.period) })}
        crumbs={[
          { label: t("nav.module.reconciliations"), to: "/reconciliations" },
          { label: `${r.account} · ${formatPeriod(r.period)}` },
        ]}
        actions={
          <>
            {allowed.has("reopen") && (
              <Button
                variant="outline"
                color="red"
                disabled={busy}
                onClick={() => {
                  setAsking("reopen");
                }}
              >
                {t("recs.action.reopen")}
              </Button>
            )}
            {allowed.has("send_back") && (
              <Button
                variant="outline"
                color="red"
                disabled={busy}
                onClick={() => {
                  setAsking("send-back");
                }}
              >
                {t("recs.action.send-back")}
              </Button>
            )}
            {plain
              .filter(({ action }) => allowed.has(action))
              .map(({ verb }) => (
                <Button
                  key={verb}
                  variant={verb === "refresh" ? "default" : "filled"}
                  disabled={busy}
                  onClick={() => {
                    // Stage 17c-2: a sign-off with a statement is affirmed in a dialog first
                    if ((verb === "prepare" || verb === "review" || verb === "approve") && r.statements[verb]) {
                      setAffirming(verb);
                    } else {
                      move(verb);
                    }
                  }}
                >
                  {verb === "refresh" && fromMatching ? t("recs.action.refreshMatching") : t(`recs.action.${verb}`)}
                </Button>
              ))}
          </>
        }
      />
      <Group gap={6} className="tag-row" mb="md">
        <Badge color={STATUS_COLOR[r.status]} variant="light" radius="sm" tt="none" size="lg">
          {t(`recs.status.${r.status}`)}
        </Badge>
        <Badge color={RISK_COLOR[r.risk]} variant="light" radius="sm" tt="none" size="lg">
          {t(`recs.risk.${r.risk}`)}
        </Badge>
        {r.current === false && (
          <Badge color="yellow" variant="light" radius="sm" tt="none" size="lg">
            {t("recs.stale")}
          </Badge>
        )}
        {r.auto_rule !== null && (
          <Badge color="cyan" variant="light" radius="sm" tt="none" size="lg">
            {t(`recs.rule.${r.auto_rule}`)}
          </Badge>
        )}
      </Group>
      {said !== null && (
        <Notice
          onClose={() => {
            setSaid(null);
          }}
        >
          {said}
        </Notice>
      )}
      {changes.move.error !== null && <ProblemNotice error={changes.move.error} />}
      <Stack gap="lg">
        <Balances rec={r} exponent={exponent} />
        <Grid gap="lg">
          <Grid.Col span={{ base: 12, lg: 8 }}>
            <Stack gap="lg">
              {r.template === "bank" && <BankPanel rec={r} exponent={exponent} />}
              {r.frequency === "daily" && (
                <DaysPanel
                  rec={r}
                  exponent={exponent}
                  editable={allowed.has("edit")}
                  busy={busy}
                  error={changes.explainDay.error}
                  onExplain={(day, body, done) => {
                    changes.explainDay.mutate({ profileId, day, body }, { onSuccess: done });
                  }}
                />
              )}
              {allowed.has("edit") && r.supporting_source === "entered" && (
                <Support
                  rec={r}
                  exponent={exponent}
                  busy={busy}
                  onSupport={(body) => {
                    move("support", body);
                  }}
                />
              )}
              {r.schedule !== null && (
                <SchedulePanel
                  rec={r}
                  schedule={r.schedule}
                  exponent={exponent}
                  editable={allowed.has("edit")}
                  busy={busy}
                  onRemove={(lineId) => {
                    changes.moveLine.mutate({ profileId, lineId, verb: "remove" });
                  }}
                  onSettle={(lineId, body) => {
                    changes.moveLine.mutate({ profileId, lineId, verb: "settle", body });
                  }}
                />
              )}
              {changes.moveLine.error !== null && <ProblemNotice error={changes.moveLine.error} issues />}
              {r.schedule !== null && allowed.has("edit") && (
                <AddLine
                  kind={r.schedule.kind}
                  period={r.period}
                  currency={r.currency}
                  exponent={exponent}
                  busy={busy}
                  error={changes.addLine.error}
                  onAdd={(line, done) => {
                    changes.addLine.mutate({ profileId, line }, { onSuccess: done });
                  }}
                />
              )}
              <Items
                rec={r}
                exponent={exponent}
                editable={allowed.has("edit")}
                busy={busy}
                onRemove={(itemId) => {
                  changes.moveItem.mutate({ profileId, itemId, verb: "remove" });
                }}
                onLink={(itemId, journalId) => {
                  changes.moveItem.mutate({ profileId, itemId, verb: "link", body: { journal_id: journalId } });
                }}
                plans={{
                  me: workspace.me.user_id,
                  setError: changes.setPlan.error,
                  doneError: changes.completePlan.error,
                  onSet: (itemId, plan, done) => {
                    changes.setPlan.mutate({ profileId, itemId, plan }, { onSuccess: done });
                  },
                  onDone: (planId, note, done) => {
                    changes.completePlan.mutate({ profileId, planId, note }, { onSuccess: done });
                  },
                }}
              />
              {changes.moveItem.error !== null && <ProblemNotice error={changes.moveItem.error} issues />}
              {r.matching_support !== null && r.matching_support !== undefined && (
                <MatchingItems rec={r} exponent={exponent} />
              )}
              {r.checklist.length > 0 && (
                <ChecklistPanel
                  key={String(r.row_version)}
                  rec={r}
                  editable={allowed.has("edit")}
                  busy={busy}
                  error={changes.answer.error}
                  onSave={(answers) => {
                    changes.answer.mutate({ profileId, answers });
                  }}
                />
              )}
              {allowed.has("edit") && (
                <AddItem
                  periodEnd={r.period_end}
                  exponent={exponent}
                  busy={busy}
                  error={changes.addItem.error}
                  onAdd={(item, done) => {
                    changes.addItem.mutate({ profileId, item }, { onSuccess: done });
                  }}
                />
              )}
              {allowed.has("reassign") && (
                <Reassign
                  high={r.risk === "high"}
                  busy={busy}
                  onReassign={(body) => {
                    move("reassign", body);
                  }}
                />
              )}
            </Stack>
          </Grid.Col>
          <Grid.Col span={{ base: 12, lg: 4 }}>
            <Stack gap="lg">
              <Profile rec={r} exponent={exponent} />
              <Panel title={t("recs.history")}>
                <Stack gap="sm" component="ol" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                  {r.history.map((event, i) => (
                    <li key={`${event.at}-${String(i)}`}>
                      <Text size="sm" fw={600} span>
                        {t(`recs.event.${event.action}`)}
                      </Text>
                      <Text size="sm" c="dimmed">
                        <PersonName id={event.actor} /> · {formatDateTime(event.at)}
                      </Text>
                      {event.note !== null && (
                        <Blockquote color="gray" p="xs" mt={6} fz="sm" radius="sm">
                          {event.note}
                        </Blockquote>
                      )}
                    </li>
                  ))}
                </Stack>
              </Panel>
            </Stack>
          </Grid.Col>
        </Grid>
      </Stack>
      <StatementDialog
        step={affirming}
        statement={affirming === null ? undefined : r.statements[affirming]}
        busy={busy}
        onClose={() => {
          setAffirming(null);
        }}
        onAffirm={() => {
          if (affirming !== null) move(affirming, { affirmed: r.statement_sha256[affirming] });
          setAffirming(null);
        }}
      />
      <Modal
        opened={asking !== null}
        onClose={() => {
          setAsking(null);
        }}
        title={asking === null ? "" : t(`recs.action.${asking}`)}
        closeButtonProps={{ "aria-label": t("app.close") }}
        size="lg"
      >
        <Stack gap="md">
          <Textarea
            id="recon-reason"
            label={t("recs.reason")}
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
                setAsking(null);
              }}
            >
              {t("journal.confirm.back")}
            </Button>
            <Button
              color="red"
              disabled={busy || reason.trim() === ""}
              onClick={() => {
                if (asking !== null) move(asking, { reason: reason.trim() });
                setAsking(null);
                setReason("");
              }}
            >
              {asking === null ? "" : t(`recs.action.${asking}`)}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

function Balances({ rec, exponent }: { rec: ReconciliationDetail; exponent: number }) {
  const state = differenceState(rec);
  const money = (minor: bigint | null) =>
    minor === null ? <span>—</span> : <Money minor={minor} currency={rec.currency} exponent={exponent} />;
  const tone = state === "outside" ? "red" : state === "explained" || state === "within" ? "teal" : undefined;
  const block = (label: string, value: bigint | null, hint?: string, colour?: string) => (
    <Paper withBorder radius="md" p="md" shadow="xs">
      <Text size="xs" c="dimmed" fw={600}>
        {label}
      </Text>
      <Text fz={22} fw={700} mt={4} c={colour} className="recon-balance__value" style={{ fontVariantNumeric: "tabular-nums" }}>
        {money(value)}
      </Text>
      {hint !== undefined && (
        <Text size="xs" c="dimmed" mt={4}>
          {hint}
        </Text>
      )}
    </Paper>
  );
  return (
    <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="md" component="section" aria-label={t("recs.balances")}>
      {block(
        t("recs.gl"),
        rec.gl_minor,
        rec.gl_read_at === null ? t("recs.notRead") : t("recs.readAt", { at: formatDateTime(rec.gl_read_at) }),
      )}
      {block(
        t("recs.supporting"),
        rec.supporting_minor,
        rec.supporting_note ?? (rec.supporting_source === "entered" ? t("recs.notEntered") : t("recs.notComputed")),
      )}
      {block(t("recs.items", { count: rec.item_count }), rec.items_minor)}
      {block(
        t("recs.unexplained"),
        rec.unexplained_minor,
        t(`recs.difference.${state}`, { tolerance: formatMoney(rec.allowance_minor, rec.currency, exponent) }),
        tone,
      )}
    </SimpleGrid>
  );
}

/** Stage 17a: the amount, and the percentage of the GL balance where there is one, with the allowance now. */
export function toleranceWords(
  rec: Pick<ReconciliationDetail, "tolerance_minor" | "tolerance_bps" | "allowance_minor" | "currency">,
  exponent: number,
): string {
  const amount = formatMoney(rec.tolerance_minor, rec.currency, exponent);
  if (rec.tolerance_bps === 0) return amount;
  return t("recs.toleranceBoth", {
    amount,
    percent: `${String(rec.tolerance_bps / 100)}%`,
    allowance: formatMoney(rec.allowance_minor, rec.currency, exponent),
  });
}

/** Stage 17a: what the matched rule found when it certified: the run, and the oldest item still open. */
export function matchingEvidenceWords(evidence: Record<string, unknown>): string | null {
  const limit = evidence.stale_after_days;
  if (typeof limit !== "number") return null;
  const oldest = evidence.oldest_open_days;
  return typeof oldest === "number"
    ? t("recs.matchedEvidence", { days: oldest, limit })
    : t("recs.matchedNothingOpen", { limit });
}

function Profile({ rec, exponent }: { rec: ReconciliationDetail; exponent: number }) {
  const facts: Fact[] = [
    { label: t("recs.preparer"), value: <PersonName id={rec.preparer} /> },
    { label: t("recs.reviewer"), value: <PersonName id={rec.reviewer} /> },
  ];
  if (rec.approver !== null) facts.push({ label: t("recs.approver"), value: <PersonName id={rec.approver} /> });
  if (rec.group_accounts.length > 0) {
    facts.push({ label: t("recs.accounts"), value: accountsOf(rec).join(", ") }); // Stage 17d-1: an account group
  }
  facts.push(
    { label: t("recs.templateLabel"), value: t(`recs.template.${rec.template}`) },
    { label: t("recs.supportingSource"), value: t(`recs.source.${rec.supporting_source}`) },
    ...(rec.matching_support === null || rec.matching_support === undefined
      ? []
      : [{ label: t("recs.matchSet"), value: <MatchSetName support={rec.matching_support} /> }]),
    { label: t("recs.frequency"), value: t(`recs.frequency.${rec.frequency}`) },
    { label: t("recs.tolerance"), value: toleranceWords(rec, exponent) },
    { label: t("recs.version"), value: `${rec.profiles_id} v${String(rec.profiles_version)}` },
  );
  if (rec.previous !== null) {
    facts.push({
      label: t("recs.lastCertified"),
      value: (
        <>
          {formatPeriod(rec.previous.period)}:{" "}
          {rec.previous.gl_minor === null ? "" : (
            <Money minor={rec.previous.gl_minor} currency={rec.currency} exponent={exponent} />
          )}
        </>
      ),
    });
  }
  if (rec.auto_evidence !== null && rec.auto_rule !== null) {
    facts.push({ label: t("recs.autoCertified"), value: t(`recs.rule.${rec.auto_rule}`) });
    const matched = matchingEvidenceWords(rec.auto_evidence);
    if (rec.auto_rule === "matched" && matched !== null) facts.push({ label: t("recs.matchingEvidence"), value: matched });
  }
  return (
    <Panel title={t("recs.profile")}>
      <Stack gap="sm">
        <Facts items={facts} />
        {rec.instructions !== "" && (
          <Text size="sm" className="prewrap">
            {rec.instructions}
          </Text>
        )}
      </Stack>
    </Panel>
  );
}

function Support({ rec, exponent, busy, onSupport }: {
  rec: ReconciliationDetail;
  exponent: number;
  busy: boolean;
  onSupport: (body: { supporting_minor: bigint; note: string }) => void;
}) {
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState(rec.supporting_note ?? "");
  const parsed = parseAmount(amount, exponent);
  const bank = rec.template === "bank"; // Stage 17b: the statement's closing balance
  return (
    <Panel title={t(bank ? "recs.bank.support" : "recs.support")}>
      <Stack gap="sm">
        <TextInput
          id="recon-supporting"
          label={t(bank ? "recs.bank.statementAmount" : "recs.supportingAmount", { currency: rec.currency })}
          value={amount}
          inputMode="decimal"
          error={amount !== "" && parsed === null ? t("recs.amountInvalid") : undefined}
          onChange={(event) => {
            setAmount(event.currentTarget.value);
          }}
        />
        <Textarea
          id="recon-supporting-note"
          label={t("recs.supportingNote")}
          value={note}
          maxLength={4000}
          autosize
          minRows={2}
          onChange={(event) => {
            setNote(event.currentTarget.value);
          }}
        />
        <Group>
          <Button
            variant="light"
            disabled={busy || parsed === null || note.trim() === ""}
            onClick={() => {
              if (parsed !== null) onSupport({ supporting_minor: parsed, note: note.trim() });
            }}
          >
            {t("recs.action.support")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

/** Stage 17c-1: what the items table needs for its adjustments' action plans. */
interface PlanMoves {
  me: string;
  setError: Error | null;
  doneError: Error | null;
  onSet: (itemId: string, plan: NewActionPlan, done: () => void) => void;
  onDone: (planId: string, note: string, done: () => void) => void;
}

function Items({ rec, exponent, editable, busy, onRemove, onLink, plans }: {
  rec: ReconciliationDetail;
  exponent: number;
  editable: boolean;
  busy: boolean;
  onRemove: (itemId: string) => void;
  onLink: (itemId: string, journalId: string) => void;
  plans: PlanMoves;
}) {
  const [linking, setLinking] = useState<string | null>(null);
  const [journal, setJournal] = useState("");
  const [planning, setPlanning] = useState<string | null>(null); // an item's id
  const [finishing, setFinishing] = useState<string | null>(null); // a plan's id
  const finishes = rec.plans.some((plan) => finishable(plan, rec.preparer, plans.me));
  const columns: TableColumn<ReconItem>[] = [
    { key: "kind", header: t("recs.item.kind"), cell: (item) => t(`recs.kind.${item.kind}`) },
    {
      key: "description",
      header: t("recs.item.description"),
      cell: (item) => (
        <Text size="sm" td={item.removed ? "line-through" : undefined} c={item.removed ? "dimmed" : undefined}>
          {item.description}
          {item.reference !== "" && ` · ${item.reference}`}
          {item.carried_from !== null && ` · ${t("recs.carried")}`}
          {item.removed && ` · ${t("recs.removed")}`}
        </Text>
      ),
    },
    {
      key: "arose",
      header: t("recs.item.arose"),
      cell: (item) => (
        <Stack gap={0}>
          <Text size="sm" style={{ whiteSpace: "nowrap" }}>
            {formatDate(item.arose_on)}
          </Text>
          {item.expected_clear_on !== null && (
            <Text size="xs" c="dimmed" style={{ whiteSpace: "nowrap" }}>
              {t("recs.clears", { date: formatDate(item.expected_clear_on) })}
            </Text>
          )}
        </Stack>
      ),
    },
    { key: "age", header: t("recs.item.age"), numeric: true, cell: (item) => item.age_days },
    {
      key: "amount",
      header: t("recs.item.amount"),
      numeric: true,
      cell: (item) => <Money minor={item.amount_minor} currency={rec.currency} exponent={exponent} />,
    },
    {
      key: "journal",
      header: t("recs.item.journal"),
      cell: (item) =>
        item.journal_id === null ? null : (
          <Anchor component={Link} to={`/journals/${item.journal_id}`} size="sm">
            {t("recs.journal")}
          </Anchor>
        ),
    },
  ];
  if (rec.items.some((item) => item.kind === "adjustment")) {
    columns.push({
      key: "plan",
      header: t("recs.plan.column"),
      cell: (item) => {
        const plan = planOf(rec.plans, item.item_id);
        return plan === undefined ? null : <PlanSummary plan={plan} />;
      },
    });
  }
  if (editable || finishes) {
    columns.push({
      key: "actions",
      header: t("recs.item.actions"),
      cell: (item) => {
        if (item.removed) return null;
        const plan = planOf(rec.plans, item.item_id);
        return (
          <Stack gap={2} align="flex-start">
            {editable && (
              <Button
                variant="subtle"
                color="red"
                size="compact-xs"
                disabled={busy}
                onClick={() => {
                  onRemove(item.item_id);
                }}
              >
                {t("recs.action.remove")}
              </Button>
            )}
            {editable && (
              <Button
                variant="subtle"
                size="compact-xs"
                disabled={busy}
                onClick={() => {
                  setLinking(item.item_id);
                  setJournal("");
                }}
              >
                {t("recs.action.link")}
              </Button>
            )}
            {editable && plannable(item) && (
              <Button
                variant="subtle"
                size="compact-xs"
                disabled={busy}
                aria-label={t(plan?.status === "open" ? "recs.plan.replaceFor" : "recs.plan.setShortFor", {
                  item: item.description,
                })}
                onClick={() => {
                  setPlanning(item.item_id);
                  setFinishing(null);
                }}
              >
                {t(plan?.status === "open" ? "recs.plan.replace" : "recs.plan.setShort")}
              </Button>
            )}
            {plan !== undefined && finishable(plan, rec.preparer, plans.me) && (
              <Button
                variant="subtle"
                size="compact-xs"
                disabled={busy}
                aria-label={t("recs.plan.markDoneFor", { item: item.description })}
                onClick={() => {
                  setFinishing(plan.plan_id);
                  setPlanning(null);
                }}
              >
                {t("recs.plan.markDoneShort")}
              </Button>
            )}
          </Stack>
        );
      },
    });
  }
  const planningItem = rec.items.find((item) => item.item_id === planning);
  const finishingPlan = rec.plans.find((plan) => plan.plan_id === finishing);
  return (
    <Panel title={t("recs.itemsTitle")}>
      <Stack gap="sm">
        <Group gap={6} aria-label={t("recs.ages")} role="group">
          {AGE_BUCKETS.map((bucket) => (
            <Badge
              key={bucket}
              variant="light"
              radius="sm"
              tt="none"
              color={bucket === "over-90" && rec.ages[bucket]?.count ? "red" : "gray"}
            >
              {t(`recs.age.${bucket}`)}: {rec.ages[bucket]?.count ?? 0}
            </Badge>
          ))}
        </Group>
        {rec.items.length === 0 ? (
          <Empty>{t("recs.noItems")}</Empty>
        ) : (
          <RecordTable label={t("recs.itemsTitle")} rows={rec.items} columns={columns} rowKey={(item) => item.item_id} />
        )}
        {linking !== null && (
          <Group gap="sm" align="flex-end">
            <TextInput
              id="recon-link-journal"
              label={t("recs.journalId")}
              value={journal}
              w={360}
              onChange={(event) => {
                setJournal(event.currentTarget.value);
              }}
            />
            <Button
              variant="light"
              disabled={busy || journal.trim() === ""}
              onClick={() => {
                onLink(linking, journal.trim());
                setLinking(null);
              }}
            >
              {t("recs.action.link")}
            </Button>
            <Button
              variant="subtle"
              color="gray"
              onClick={() => {
                setLinking(null);
              }}
            >
              {t("journal.confirm.back")}
            </Button>
          </Group>
        )}
        {planningItem !== undefined && (
          <PlanForm
            item={planningItem}
            busy={busy}
            error={plans.setError}
            onSet={(plan) => {
              plans.onSet(planningItem.item_id, plan, () => {
                setPlanning(null);
              });
            }}
            onCancel={() => {
              setPlanning(null);
            }}
          />
        )}
        {finishingPlan !== undefined && (
          <DoneForm
            plan={finishingPlan}
            item={rec.items.find((item) => item.item_id === finishingPlan.item_id)?.description ?? ""}
            busy={busy}
            error={plans.doneError}
            onDone={(note) => {
              plans.onDone(finishingPlan.plan_id, note, () => {
                setFinishing(null);
              });
            }}
            onCancel={() => {
              setFinishing(null);
            }}
          />
        )}
      </Stack>
    </Panel>
  );
}

function AddItem({ periodEnd, exponent, busy, error, onAdd }: {
  periodEnd: string;
  exponent: number;
  busy: boolean;
  error: Error | null;
  onAdd: (item: NewReconItem, done: () => void) => void;
}) {
  const [kind, setKind] = useState<NewReconItem["kind"]>("timing");
  const [description, setDescription] = useState("");
  const [reference, setReference] = useState("");
  const [amount, setAmount] = useState("");
  const [arose, setArose] = useState(periodEnd);
  const [clears, setClears] = useState("");
  const parsed = parseAmount(amount, exponent);
  const needsClear = ITEM_KINDS.find((k) => k.kind === kind)?.needsClearDate ?? false;
  const ready =
    description.trim() !== "" && parsed !== null && parsed !== 0n && arose !== "" && (!needsClear || clears !== "");
  return (
    <Panel title={t("recs.addItem")}>
      <Stack gap="sm">
        <Grid gap="md" align="flex-end">
          <Grid.Col span={{ base: 12, sm: 6, lg: 3 }}>
            <Select
              id="recon-item-kind"
              label={t("recs.item.kind")}
              allowDeselect={false}
              data={ITEM_KINDS.map((k) => ({ value: k.kind, label: t(`recs.kind.${k.kind}`) }))}
              value={kind}
              onChange={(value) => {
                if (value !== null) setKind(value);
              }}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 6, lg: 3 }}>
            <TextInput
              id="recon-item-amount"
              label={t("recs.item.amountSigned")}
              value={amount}
              inputMode="decimal"
              error={amount !== "" && (parsed === null || parsed === 0n) ? t("recs.amountInvalid") : undefined}
              onChange={(event) => {
                setAmount(event.currentTarget.value);
              }}
            />
          </Grid.Col>
          <Grid.Col span={{ base: 12, sm: 6, lg: 3 }}>
            <TextInput
              id="recon-item-arose"
              type="date"
              label={t("recs.item.arose")}
              value={arose}
              max={periodEnd}
              onChange={(event) => {
                setArose(event.currentTarget.value);
              }}
            />
          </Grid.Col>
          {needsClear && (
            <Grid.Col span={{ base: 12, sm: 6, lg: 3 }}>
              <TextInput
                id="recon-item-clears"
                type="date"
                label={t("recs.item.clears")}
                value={clears}
                min={arose}
                onChange={(event) => {
                  setClears(event.currentTarget.value);
                }}
              />
            </Grid.Col>
          )}
        </Grid>
        <TextInput
          id="recon-item-description"
          label={t("recs.item.description")}
          value={description}
          maxLength={2000}
          onChange={(event) => {
            setDescription(event.currentTarget.value);
          }}
        />
        <TextInput
          id="recon-item-reference"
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
                  kind,
                  description: description.trim(),
                  amount_minor: parsed,
                  arose_on: arose,
                  ...(reference.trim() === "" ? {} : { reference: reference.trim() }),
                  ...(needsClear ? { expected_clear_on: clears } : {}),
                },
                () => {
                  setDescription("");
                  setReference("");
                  setAmount("");
                  setClears("");
                },
              );
            }}
          >
            {t("recs.action.addItem")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

function Reassign({ high, busy, onReassign }: {
  high: boolean;
  busy: boolean;
  onReassign: (body: { preparer?: string; reviewer?: string; approver?: string }) => void;
}) {
  const [preparer, setPreparer] = useState<Person | null>(null);
  const [reviewer, setReviewer] = useState<Person | null>(null);
  const [approver, setApprover] = useState<Person | null>(null);
  return (
    <Panel title={t("recs.reassign")}>
      <Stack gap="sm">
        <SimpleGrid cols={{ base: 1, md: high ? 3 : 2 }} spacing="md">
          <PeoplePicker id="recon-preparer" label={t("recs.newPreparer")} onChange={setPreparer} />
          <PeoplePicker id="recon-reviewer" label={t("recs.newReviewer")} onChange={setReviewer} />
          {high && <PeoplePicker id="recon-approver" label={t("recs.newApprover")} onChange={setApprover} />}
        </SimpleGrid>
        <Group>
          <Button
            variant="light"
            disabled={busy || (preparer === null && reviewer === null && approver === null)}
            onClick={() => {
              onReassign({
                ...(preparer === null ? {} : { preparer: preparer.user_id }),
                ...(reviewer === null ? {} : { reviewer: reviewer.user_id }),
                ...(approver === null ? {} : { approver: approver.user_id }),
              });
            }}
          >
            {t("recs.action.reassign")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

/** The match set a reconciliation's supporting balance comes from (Stage 15e-3), linked for those who read it. */
function MatchSetName({ support }: { support: NonNullable<ReconciliationDetail["matching_support"]> }) {
  const workspace = useWorkspace();
  const name = workspace.can("config.read") ? (
    <Anchor component={Link} to={`/matching/sets/${support.match_set_id}`} className="column-name">
      {support.match_set_id}
    </Anchor>
  ) : (
    <span className="column-name">{support.match_set_id}</span>
  );
  return (
    <>
      {name}
      <Text span size="sm">
        {t(support.negate ? "recs.matchSetNegated" : "recs.matchSetSide", { side: support.side })}
      </Text>
    </>
  );
}

/** The match set's items a reconciliation's supporting balance counted at its latest refresh (Stage 15e-3), read
 * again at the version it read: those still unmatched then, and those matched by a match that cleared after the
 * period's end. Each links to the item in its match set, for those who read matching in the entity. */
function MatchingItems({ rec, exponent }: { rec: ReconciliationDetail; exponent: number }) {
  const workspace = useWorkspace();
  const [section, setSection] = useState<MatchingSection>("open");
  const read = rec.matching_read ?? null;
  const pager = usePager({ section, version: read?.version });
  const key = { entityId: rec.entity_id, period: rec.period, profileId: rec.profile_id };
  const page = useReconciliationMatchingItems(key, section, pager.cursor, read !== null);
  const title = t("recs.matching.title", { date: formatDate(rec.period_end) });
  const readsMatching = workspace.can("matching.read", rec.entity_id);
  const columns: TableColumn<ReconMatchingItem>[] = [
    { key: "date", header: t("recs.matching.col.date"), cell: (item) => formatDate(item.transaction_date) },
    {
      key: "reference",
      header: t("recs.matching.col.reference"),
      cell: (item) =>
        readsMatching ? (
          <Anchor
            component={Link}
            to={`/matching/sets/${item.match_set_id}/items/${encodeURIComponent(item.item_id)}`}
            className="column-name"
          >
            {item.reference ?? item.item_id}
          </Anchor>
        ) : (
          <span className="column-name">{item.reference ?? item.item_id}</span>
        ),
    },
    {
      key: "amount",
      header: t("recs.matching.col.amount"),
      numeric: true,
      cell: (item) => <Money minor={item.amount_minor} currency={item.currency} exponent={exponent} />,
    },
    section === "open"
      ? { key: "status", header: t("recs.matching.col.status"), cell: (item) => t(`matching.item.${item.status}`) }
      : {
          key: "cleared",
          header: t("recs.matching.col.clearedOn"),
          cell: (item) => (item.cleared_on === null ? "" : formatDate(item.cleared_on)),
        },
    {
      key: "age",
      header: t("recs.matching.col.age"),
      numeric: true,
      cell: (item) => t("recs.matching.days", { days: item.age_days }),
    },
  ];
  return (
    <Panel title={title}>
      {read === null ? (
        <Text size="sm">{t("recs.matching.notRead")}</Text>
      ) : (
        <Stack gap="sm">
          <Text size="sm">
            {t("recs.matching.summary", {
              open: read.open_items,
              cleared: read.cleared_items,
              run: formatDateTime(read.latest_run_at),
              read: formatDateTime(read.read_at),
            })}
          </Text>
          {Object.keys(read.other_currencies).length > 0 && (
            <Text size="sm" c="dimmed">
              {t("recs.matching.others", { count: Object.values(read.other_currencies).reduce((a, b) => a + b, 0) })}
            </Text>
          )}
          <Stack gap={4}>
            <Text size="sm" fw={500} id="recon-matching-section">
              {t("recs.matching.sections")}
            </Text>
            <SegmentedControl
              aria-labelledby="recon-matching-section"
              value={section}
              data={[
                { value: "open", label: t("recs.matching.open") },
                { value: "cleared", label: t("recs.matching.cleared") },
              ]}
              onChange={(value) => {
                setSection(value === "cleared" ? "cleared" : "open");
              }}
              style={{ alignSelf: "flex-start" }}
            />
          </Stack>
          {page.isPending ? (
            <Loading />
          ) : page.isError ? (
            <ProblemNotice error={page.error} onRetry={() => void page.refetch()} />
          ) : page.data.items.length === 0 ? (
            <Empty>{t("recs.matching.empty")}</Empty>
          ) : (
            <>
              <RecordTable<ReconMatchingItem>
                label={title}
                rows={page.data.items}
                rowKey={(item) => item.item_id}
                columns={columns}
              />
              <Pager pager={pager} nextCursor={page.data.next_cursor} busy={page.isFetching} label={title} />
            </>
          )}
        </Stack>
      )}
    </Panel>
  );
}
