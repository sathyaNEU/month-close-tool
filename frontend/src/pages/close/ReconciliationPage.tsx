// One account reconciliation (Stage 8c): its balances and the unexplained difference, its reconciling items and their
// ages, its sign-offs and history, and the moves open to the signed-in person, as the server lists them.

import {
  Breadcrumb,
  BreadcrumbItem,
  Button,
  InlineNotification,
  Select,
  SelectItem,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  TextArea,
  TextInput,
} from "@carbon/react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import type { NewReconItem, ReconVerb } from "../../api/endpoints";
import { useReconciliation, useReconciliationChanges, useSetup } from "../../api/queries";
import type { Person, ReconAction, ReconciliationDetail, ReconItem } from "../../api/types";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { PeoplePicker } from "../../components/PeoplePicker";
import { formatDate, formatDateTime, formatMoney, formatPeriod, parseAmount } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { AGE_BUCKETS, ITEM_KINDS, RISK_COLOR, STATUS_COLOR, differenceState } from "./recs";

type Asking = "send-back" | "reopen" | null;

export function ReconciliationPage() {
  const { entityId = "", period = "", profileId = "" } = useParams();
  const rec = useReconciliation(entityId, period, profileId);
  const setup = useSetup(entityId);
  const changes = useReconciliationChanges(entityId, period);
  const [asking, setAsking] = useState<Asking>(null);
  const [reason, setReason] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  if (rec.isPending) return <Loading />;
  if (rec.isError) return <ProblemNotice error={rec.error} onRetry={() => void rec.refetch()} />;
  const r = rec.data;
  const exponent = setup.data?.currency_exponents[r.currency] ?? 2;
  const allowed = new Set<ReconAction>(r.allowed_actions);
  const busy = changes.move.isPending || changes.addItem.isPending || changes.moveItem.isPending;
  const move = (verb: ReconVerb, body?: object) => {
    setSaid(null);
    changes.move.mutate(body === undefined ? { profileId, verb } : { profileId, verb, body }, {
      onSuccess: () => {
        setSaid(t(`recs.done.${verb}`));
      },
    });
  };
  const plain: { verb: ReconVerb; action: ReconAction }[] = [
    { verb: "refresh", action: "refresh" },
    { verb: "prepare", action: "prepare" },
    { verb: "review", action: "review" },
    { verb: "approve", action: "approve" },
  ];
  return (
    <>
      <PageHeader
        title={`${r.account} ${r.name}`}
        subtitle={t("recs.detailIntro", { entity: r.entity_id, period: formatPeriod(r.period) })}
      >
        <Breadcrumb noTrailingSlash>
          <BreadcrumbItem>
            <Link to="/reconciliations">{t("recs.title")}</Link>
          </BreadcrumbItem>
        </Breadcrumb>
      </PageHeader>
      <p className="tag-row">
        <Tag size="sm" type={STATUS_COLOR[r.status]}>
          {t(`recs.status.${r.status}`)}
        </Tag>
        <Tag size="sm" type={RISK_COLOR[r.risk]}>
          {t(`recs.risk.${r.risk}`)}
        </Tag>
        {r.current === false && (
          <Tag size="sm" type="warm-gray">
            {t("recs.stale")}
          </Tag>
        )}
        {r.auto_rule !== null && (
          <Tag size="sm" type="teal">
            {t(`recs.rule.${r.auto_rule}`)}
          </Tag>
        )}
      </p>
      <Balances rec={r} exponent={exponent} />
      <div aria-live="polite">
        {said !== null && (
          <InlineNotification
            kind="success"
            lowContrast
            title={said}
            onClose={() => {
              setSaid(null);
            }}
          />
        )}
        {changes.move.error !== null && <ProblemNotice error={changes.move.error} lowContrast />}
      </div>
      {asking !== null ? (
        <div className="modal-form">
          <TextArea
            id="recon-reason"
            labelText={t("recs.reason")}
            value={reason}
            maxLength={2000}
            onChange={(e) => {
              setReason(e.target.value);
            }}
          />
          <div className="form-actions">
            <Button
              kind="danger"
              disabled={busy || reason.trim() === ""}
              onClick={() => {
                move(asking, { reason: reason.trim() });
                setAsking(null);
                setReason("");
              }}
            >
              {t(`recs.action.${asking}`)}
            </Button>
            <Button
              kind="ghost"
              onClick={() => {
                setAsking(null);
              }}
            >
              {t("journal.confirm.back")}
            </Button>
          </div>
        </div>
      ) : (
        <div className="form-actions">
          {plain
            .filter(({ action }) => allowed.has(action))
            .map(({ verb }) => (
              <Button
                key={verb}
                kind={verb === "refresh" ? "secondary" : "primary"}
                disabled={busy}
                onClick={() => {
                  move(verb);
                }}
              >
                {t(`recs.action.${verb}`)}
              </Button>
            ))}
          {allowed.has("send_back") && (
            <Button
              kind="danger--tertiary"
              disabled={busy}
              onClick={() => {
                setAsking("send-back");
              }}
            >
              {t("recs.action.send-back")}
            </Button>
          )}
          {allowed.has("reopen") && (
            <Button
              kind="danger--tertiary"
              disabled={busy}
              onClick={() => {
                setAsking("reopen");
              }}
            >
              {t("recs.action.reopen")}
            </Button>
          )}
        </div>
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
      />
      {changes.moveItem.error !== null && <ProblemNotice error={changes.moveItem.error} lowContrast issues />}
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
      <Facts rec={r} exponent={exponent} />
      <section>
        <h2 className="section-title">{t("recs.history")}</h2>
        <ol className="timeline">
          {r.history.map((event, i) => (
            <li key={`${event.at}-${String(i)}`}>
              <span className="timeline__what">{t(`recs.event.${event.action}`)}</span> <PersonName id={event.actor} />
              <span className="muted"> · {formatDateTime(event.at)}</span>
              {event.note !== null && <blockquote className="timeline__reason">{event.note}</blockquote>}
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}

function Balances({ rec, exponent }: { rec: ReconciliationDetail; exponent: number }) {
  const state = differenceState(rec);
  const money = (minor: bigint | null) =>
    minor === null ? <span className="muted">—</span> : <Money minor={minor} currency={rec.currency} exponent={exponent} />;
  return (
    <section aria-label={t("recs.balances")} className="recon-balances">
      <div className="recon-balance">
        <div className="recon-balance__label">{t("recs.gl")}</div>
        <div className="recon-balance__value">{money(rec.gl_minor)}</div>
        <div className="muted">
          {rec.gl_read_at === null ? t("recs.notRead") : t("recs.readAt", { at: formatDateTime(rec.gl_read_at) })}
        </div>
      </div>
      <div className="recon-balance">
        <div className="recon-balance__label">{t("recs.supporting")}</div>
        <div className="recon-balance__value">{money(rec.supporting_minor)}</div>
        <div className="muted">
          {rec.supporting_note ?? (rec.supporting_source === "entered" ? t("recs.notEntered") : t("recs.notComputed"))}
        </div>
      </div>
      <div className="recon-balance">
        <div className="recon-balance__label">{t("recs.items", { count: rec.item_count })}</div>
        <div className="recon-balance__value">{money(rec.items_minor)}</div>
      </div>
      <div className="recon-balance">
        <div className="recon-balance__label">{t("recs.unexplained")}</div>
        <div className={`recon-balance__value${state === "outside" ? " amount-outside" : ""}`}>
          {money(rec.unexplained_minor)}
        </div>
        <div className="muted">
          {t(`recs.difference.${state}`, { tolerance: formatMoney(rec.tolerance_minor, rec.currency, exponent) })}
        </div>
      </div>
    </section>
  );
}

function Facts({ rec, exponent }: { rec: ReconciliationDetail; exponent: number }) {
  return (
    <section>
      <h2 className="section-title">{t("recs.profile")}</h2>
      <dl className="facts">
        <div className="facts__row">
          <dt>{t("recs.preparer")}</dt>
          <dd>
            <PersonName id={rec.preparer} />
          </dd>
        </div>
        <div className="facts__row">
          <dt>{t("recs.reviewer")}</dt>
          <dd>
            <PersonName id={rec.reviewer} />
          </dd>
        </div>
        {rec.approver !== null && (
          <div className="facts__row">
            <dt>{t("recs.approver")}</dt>
            <dd>
              <PersonName id={rec.approver} />
            </dd>
          </div>
        )}
        <div className="facts__row">
          <dt>{t("recs.supportingSource")}</dt>
          <dd>{t(`recs.source.${rec.supporting_source}`)}</dd>
        </div>
        <div className="facts__row">
          <dt>{t("recs.frequency")}</dt>
          <dd>{t(`recs.frequency.${rec.frequency}`)}</dd>
        </div>
        <div className="facts__row">
          <dt>{t("recs.tolerance")}</dt>
          <dd>
            <Money minor={rec.tolerance_minor} currency={rec.currency} exponent={exponent} />
          </dd>
        </div>
        <div className="facts__row">
          <dt>{t("recs.version")}</dt>
          <dd>
            {rec.profiles_id} v{rec.profiles_version}
          </dd>
        </div>
        {rec.previous !== null && (
          <div className="facts__row">
            <dt>{t("recs.lastCertified")}</dt>
            <dd>
              {formatPeriod(rec.previous.period)}:{" "}
              {rec.previous.gl_minor === null ? "" : (
                <Money minor={rec.previous.gl_minor} currency={rec.currency} exponent={exponent} />
              )}
            </dd>
          </div>
        )}
        {rec.auto_evidence !== null && rec.auto_rule !== null && (
          <div className="facts__row">
            <dt>{t("recs.autoCertified")}</dt>
            <dd>{t(`recs.rule.${rec.auto_rule}`)}</dd>
          </div>
        )}
      </dl>
      {rec.instructions !== "" && <p className="prewrap">{rec.instructions}</p>}
    </section>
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
  return (
    <section className="modal-form">
      <h2 className="section-title">{t("recs.support")}</h2>
      <TextInput
        id="recon-supporting"
        labelText={t("recs.supportingAmount", { currency: rec.currency })}
        value={amount}
        invalid={amount !== "" && parsed === null}
        invalidText={t("recs.amountInvalid")}
        onChange={(e) => {
          setAmount(e.target.value);
        }}
      />
      <TextArea
        id="recon-supporting-note"
        labelText={t("recs.supportingNote")}
        value={note}
        maxLength={4000}
        onChange={(e) => {
          setNote(e.target.value);
        }}
      />
      <div className="form-actions">
        <Button
          kind="tertiary"
          size="sm"
          disabled={busy || parsed === null || note.trim() === ""}
          onClick={() => {
            if (parsed !== null) onSupport({ supporting_minor: parsed, note: note.trim() });
          }}
        >
          {t("recs.action.support")}
        </Button>
      </div>
    </section>
  );
}

function Items({ rec, exponent, editable, busy, onRemove, onLink }: {
  rec: ReconciliationDetail;
  exponent: number;
  editable: boolean;
  busy: boolean;
  onRemove: (itemId: string) => void;
  onLink: (itemId: string, journalId: string) => void;
}) {
  const [linking, setLinking] = useState<string | null>(null);
  const [journal, setJournal] = useState("");
  return (
    <section>
      <h2 className="section-title">{t("recs.itemsTitle")}</h2>
      <p className="tag-row" aria-label={t("recs.ages")}>
        {AGE_BUCKETS.map((bucket) => (
          <Tag key={bucket} size="sm" type={bucket === "over-90" && rec.ages[bucket]?.count ? "red" : "gray"}>
            {t(`recs.age.${bucket}`)}: {rec.ages[bucket]?.count ?? 0}
          </Tag>
        ))}
      </p>
      {rec.items.length === 0 ? (
        <p className="empty-state">{t("recs.noItems")}</p>
      ) : (
        <TableContainer>
          <div className="table-scroll" role="region" aria-label={t("recs.itemsTitle")} tabIndex={0}>
            <Table size="sm" aria-label={t("recs.itemsTitle")}>
              <TableHead>
                <TableRow>
                  <TableHeader>{t("recs.item.kind")}</TableHeader>
                  <TableHeader>{t("recs.item.description")}</TableHeader>
                  <TableHeader>{t("recs.item.arose")}</TableHeader>
                  <TableHeader>{t("recs.item.age")}</TableHeader>
                  <TableHeader className="cell-number">{t("recs.item.amount")}</TableHeader>
                  <TableHeader>{t("recs.item.journal")}</TableHeader>
                  {editable && <TableHeader>{t("recs.item.actions")}</TableHeader>}
                </TableRow>
              </TableHead>
              <TableBody>
                {rec.items.map((item: ReconItem) => (
                  <TableRow key={item.item_id} className={item.removed ? "item-removed" : undefined}>
                    <TableCell>{t(`recs.kind.${item.kind}`)}</TableCell>
                    <TableCell>
                      {item.description}
                      {item.reference !== "" && <span className="muted"> · {item.reference}</span>}
                      {item.carried_from !== null && <span className="muted"> · {t("recs.carried")}</span>}
                      {item.removed && <span className="muted"> · {t("recs.removed")}</span>}
                    </TableCell>
                    <TableCell>
                      {formatDate(item.arose_on)}
                      {item.expected_clear_on !== null && (
                        <span className="muted"> · {t("recs.clears", { date: formatDate(item.expected_clear_on) })}</span>
                      )}
                    </TableCell>
                    <TableCell>{item.age_days}</TableCell>
                    <TableCell className="cell-number">
                      <Money minor={item.amount_minor} currency={rec.currency} exponent={exponent} />
                    </TableCell>
                    <TableCell>
                      {item.journal_id === null ? "" : <Link to={`/journals/${item.journal_id}`}>{t("recs.journal")}</Link>}
                    </TableCell>
                    {editable && (
                      <TableCell>
                        {!item.removed && (
                          <div className="row-actions">
                            <Button
                              kind="ghost"
                              size="sm"
                              disabled={busy}
                              onClick={() => {
                                onRemove(item.item_id);
                              }}
                            >
                              {t("recs.action.remove")}
                            </Button>
                            <Button
                              kind="ghost"
                              size="sm"
                              disabled={busy}
                              onClick={() => {
                                setLinking(item.item_id);
                                setJournal("");
                              }}
                            >
                              {t("recs.action.link")}
                            </Button>
                          </div>
                        )}
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TableContainer>
      )}
      {linking !== null && (
        <div className="modal-form">
          <TextInput
            id="recon-link-journal"
            labelText={t("recs.journalId")}
            value={journal}
            onChange={(e) => {
              setJournal(e.target.value);
            }}
          />
          <div className="form-actions">
            <Button
              kind="tertiary"
              size="sm"
              disabled={busy || journal.trim() === ""}
              onClick={() => {
                onLink(linking, journal.trim());
                setLinking(null);
              }}
            >
              {t("recs.action.link")}
            </Button>
            <Button
              kind="ghost"
              size="sm"
              onClick={() => {
                setLinking(null);
              }}
            >
              {t("journal.confirm.back")}
            </Button>
          </div>
        </div>
      )}
    </section>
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
    <section className="modal-form">
      <h2 className="section-title">{t("recs.addItem")}</h2>
      <div className="form-grid">
        <Select
          id="recon-item-kind"
          labelText={t("recs.item.kind")}
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as NewReconItem["kind"]);
          }}
        >
          {ITEM_KINDS.map((k) => (
            <SelectItem key={k.kind} value={k.kind} text={t(`recs.kind.${k.kind}`)} />
          ))}
        </Select>
        <TextInput
          id="recon-item-amount"
          labelText={t("recs.item.amountSigned")}
          value={amount}
          invalid={amount !== "" && (parsed === null || parsed === 0n)}
          invalidText={t("recs.amountInvalid")}
          onChange={(e) => {
            setAmount(e.target.value);
          }}
        />
        <TextInput
          id="recon-item-arose"
          type="date"
          labelText={t("recs.item.arose")}
          value={arose}
          max={periodEnd}
          onChange={(e) => {
            setArose(e.target.value);
          }}
        />
        {needsClear && (
          <TextInput
            id="recon-item-clears"
            type="date"
            labelText={t("recs.item.clears")}
            value={clears}
            min={arose}
            onChange={(e) => {
              setClears(e.target.value);
            }}
          />
        )}
      </div>
      <TextInput
        id="recon-item-description"
        labelText={t("recs.item.description")}
        value={description}
        maxLength={2000}
        onChange={(e) => {
          setDescription(e.target.value);
        }}
      />
      <TextInput
        id="recon-item-reference"
        labelText={t("recs.item.reference")}
        value={reference}
        maxLength={200}
        onChange={(e) => {
          setReference(e.target.value);
        }}
      />
      {error !== null && <ProblemNotice error={error} lowContrast issues />}
      <div className="form-actions">
        <Button
          kind="tertiary"
          size="sm"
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
      </div>
    </section>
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
    <section className="reassign">
      <h2 className="section-title">{t("recs.reassign")}</h2>
      <PeoplePicker id="recon-preparer" label={t("recs.newPreparer")} onChange={setPreparer} />
      <PeoplePicker id="recon-reviewer" label={t("recs.newReviewer")} onChange={setReviewer} />
      {high && <PeoplePicker id="recon-approver" label={t("recs.newApprover")} onChange={setApprover} />}
      <Button
        kind="tertiary"
        size="sm"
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
    </section>
  );
}
