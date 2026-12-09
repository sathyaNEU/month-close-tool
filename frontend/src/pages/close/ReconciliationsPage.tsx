// Account reconciliations (Stage 8c): a period's reconciliations by account, counted by status and risk, and the ones
// waiting on the signed-in person. The controller generates them from the active profiles and reads every GL
// balance again at once, which certifies the ones whose profile's rule holds.

import {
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
  Toggle,
} from "@carbon/react";
import { useState } from "react";
import { Link } from "react-router";

import {
  usePeriods,
  useReconciliationChanges,
  useReconciliations,
  useReconciliationSummary,
  useSetup,
  useStartSupportingRun,
  useSupportingRuns,
} from "../../api/queries";
import type { ReconciliationRow, ReconciliationSummary, SupportingRun } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { RISK_COLOR, RISKS, STATUS_COLOR, STATUSES, differenceState, waitingOn } from "./recs";

const PAGE = 50;

export function ReconciliationsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  const [status, setStatus] = useState("");
  const [risk, setRisk] = useState("");
  const [mine, setMine] = useState(false);
  const [cursors, setCursors] = useState<string[]>([]); // the cursors of the pages shown so far; the last is this one
  const summary = useReconciliationSummary(entity, period);
  const cursor = cursors.at(-1);
  const page = useReconciliations(
    entity !== undefined && period !== undefined
      ? {
          entity_id: entity,
          period,
          limit: PAGE,
          ...(status === "" ? {} : { status }),
          ...(risk === "" ? {} : { risk }),
          ...(mine ? { waiting: "me" as const } : {}),
          ...(cursor === undefined ? {} : { cursor }),
        }
      : undefined,
  );
  const setup = useSetup(entity);
  if (entity === undefined) return <PageHeader title={t("recs.title")} subtitle={t("context.pickEntity")} />;
  if (period === undefined) return <PageHeader title={t("recs.title")} subtitle={t("context.pickPeriod")} />;
  if (summary.isPending) return <Loading />;
  if (summary.isError) return <ProblemNotice error={summary.error} onRetry={() => void summary.refetch()} />;
  const s = summary.data;
  const manages = workspace.can("period.manage", entity);
  const filter = (apply: () => void) => {
    apply();
    setCursors([]);
  };
  return (
    <>
      <PageHeader
        title={t("recs.title")}
        subtitle={t("recs.intro", {
          entity,
          period: formatPeriod(period),
          certified: s.by_status.certified ?? 0,
          total: s.total,
        })}
        actions={manages && <Controls entity={entity} period={period} summary={s} />}
      />
      <Counts summary={s} />
      <SupportingPanel entity={entity} manages={manages} />
      {s.total === 0 ? (
        <p className="empty-state">{s.profiles === null ? t("recs.noProfiles") : t("recs.none")}</p>
      ) : (
        <>
          <div className="recs-filters">
            <Select
              id="recs-status"
              labelText={t("recs.filter.status")}
              value={status}
              onChange={(e) => {
                filter(() => {
                  setStatus(e.target.value);
                });
              }}
            >
              <SelectItem value="" text={t("recs.filter.any")} />
              {STATUSES.map((st) => (
                <SelectItem key={st} value={st} text={t(`recs.status.${st}`)} />
              ))}
            </Select>
            <Select
              id="recs-risk"
              labelText={t("recs.filter.risk")}
              value={risk}
              onChange={(e) => {
                filter(() => {
                  setRisk(e.target.value);
                });
              }}
            >
              <SelectItem value="" text={t("recs.filter.any")} />
              {RISKS.map((r) => (
                <SelectItem key={r} value={r} text={t(`recs.risk.${r}`)} />
              ))}
            </Select>
            <Toggle
              id="recs-mine"
              size="sm"
              labelText={t("recs.filter.mine")}
              toggled={mine}
              onToggle={(on) => {
                filter(() => {
                  setMine(on);
                });
              }}
            />
          </div>
          {page.isPending ? (
            <Loading />
          ) : page.isError ? (
            <ProblemNotice error={page.error} onRetry={() => void page.refetch()} />
          ) : page.data.items.length === 0 ? (
            <p className="empty-state">{t("recs.noneMatch")}</p>
          ) : (
            <Rows
              entity={entity}
              period={period}
              rows={page.data.items}
              exponent={(currency) => setup.data?.currency_exponents[currency] ?? 2}
            />
          )}
          <div className="form-actions">
            {cursors.length > 0 && (
              <Button
                kind="ghost"
                size="sm"
                onClick={() => {
                  setCursors(cursors.slice(0, -1));
                }}
              >
                {t("recs.page.previous")}
              </Button>
            )}
            {typeof page.data?.next_cursor === "string" && (
              <Button
                kind="ghost"
                size="sm"
                onClick={() => {
                  const next = page.data?.next_cursor;
                  if (typeof next === "string") setCursors([...cursors, next]);
                }}
              >
                {t("recs.page.next")}
              </Button>
            )}
          </div>
        </>
      )}
    </>
  );
}

function Counts({ summary }: { summary: ReconciliationSummary }) {
  return (
    <>
      <p className="tag-row" aria-label={t("recs.byStatus")}>
        {STATUSES.map((st) => (
          <Tag key={st} size="sm" type={STATUS_COLOR[st]}>
            {t(`recs.status.${st}`)}: {summary.by_status[st] ?? 0}
          </Tag>
        ))}
        {RISKS.map((r) => (
          <Tag key={r} size="sm" type={RISK_COLOR[r]}>
            {t(`recs.risk.${r}`)}: {summary.by_risk[r] ?? 0}
          </Tag>
        ))}
      </p>
      {summary.total > 0 && summary.not_current > 0 && (
        <InlineNotification
          kind="warning"
          lowContrast
          hideCloseButton
          title={t("recs.notCurrent", { count: summary.not_current })}
        />
      )}
    </>
  );
}

const RUN_COLOR: Record<SupportingRun["status"], "blue" | "green" | "magenta" | "red"> = {
  running: "blue",
  succeeded: "green",
  refused: "magenta",
  failed: "red",
};

/** Stage 8c-2: the latest supporting-balances run for the entity, and starting one (the controller). Reconciliations
 * whose supporting balance is computed read the latest succeeded run's when they are refreshed. */
function SupportingPanel({ entity, manages }: { entity: string; manages: boolean }) {
  const runs = useSupportingRuns(entity);
  const start = useStartSupportingRun(entity);
  const last = runs.data?.items[0];
  return (
    <section className="supporting-panel" aria-label={t("recs.supportingRuns")}>
      <h2 className="section-title">{t("recs.supportingRuns")}</h2>
      <div aria-live="polite">
        {last === undefined ? (
          <p className="muted">{t("recs.noRuns")}</p>
        ) : (
          <p>
            <Tag size="sm" type={RUN_COLOR[last.status]}>
              {t(`recs.run.${last.status}`)}
            </Tag>{" "}
            {t("recs.runThrough", {
              period: formatPeriod(last.through),
              at: formatDateTime(last.settled_at ?? last.requested_at),
            })}
            {last.reason !== null && <span className="muted"> · {last.reason}</span>}
          </p>
        )}
      </div>
      {manages && (
        <Button
          kind="tertiary"
          size="sm"
          disabled={start.isPending || last?.status === "running"}
          onClick={() => {
            start.mutate();
          }}
        >
          {t("recs.runSupporting")}
        </Button>
      )}
      {start.error !== null && <ProblemNotice error={start.error} lowContrast />}
    </section>
  );
}

/** The controller's buttons: generate what is due and not generated yet, and read every GL balance again. */
function Controls({ entity, period, summary }: { entity: string; period: string; summary: ReconciliationSummary }) {
  const changes = useReconciliationChanges(entity, period);
  const [said, setSaid] = useState<string | null>(null);
  const due = summary.profiles !== null && (summary.total === 0 || summary.not_generated > 0);
  return (
    <div className="page-actions">
      {due && (
        <Button
          disabled={changes.generate.isPending}
          onClick={() => {
            setSaid(null);
            changes.generate.mutate(undefined, {
              onSuccess: (made) => {
                setSaid(t("recs.generated", { count: made.generated.length, carried: made.carried_items }));
              },
            });
          }}
        >
          {t("recs.generate")}
        </Button>
      )}
      {summary.total > 0 && (
        <Button
          kind="secondary"
          disabled={changes.refreshAll.isPending}
          onClick={() => {
            setSaid(null);
            changes.refreshAll.mutate(undefined, {
              onSuccess: (done) => {
                setSaid(
                  t("recs.refreshed", {
                    count: done.refreshed,
                    certified: done.outcomes.auto_certified ?? 0,
                    reset: done.outcomes.reset ?? 0,
                  }),
                );
              },
            });
          }}
        >
          {t("recs.refreshAll")}
        </Button>
      )}
      <div aria-live="polite">
        {said !== null && <InlineNotification kind="success" lowContrast title={said} onClose={() => { setSaid(null); }} />}
        {changes.generate.error !== null && <ProblemNotice error={changes.generate.error} lowContrast />}
        {changes.refreshAll.error !== null && <ProblemNotice error={changes.refreshAll.error} lowContrast />}
      </div>
    </div>
  );
}

function Rows({ entity, period, rows, exponent }: {
  entity: string;
  period: string;
  rows: ReconciliationRow[];
  exponent: (currency: string) => number;
}) {
  return (
    <TableContainer>
      <div className="table-scroll" role="region" aria-label={t("recs.title")} tabIndex={0}>
        <Table size="md" aria-label={t("recs.title")}>
          <TableHead>
            <TableRow>
              <TableHeader>{t("recs.col.account")}</TableHeader>
              <TableHeader>{t("recs.col.reconciliation")}</TableHeader>
              <TableHeader>{t("recs.col.risk")}</TableHeader>
              <TableHeader>{t("recs.col.status")}</TableHeader>
              <TableHeader className="cell-number">{t("recs.col.gl")}</TableHeader>
              <TableHeader className="cell-number">{t("recs.col.unexplained")}</TableHeader>
              <TableHeader>{t("recs.col.waitingOn")}</TableHeader>
              <TableHeader className="cell-number">{t("recs.col.oldest")}</TableHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {rows.map((rec) => {
              const state = differenceState(rec);
              const who = waitingOn(rec);
              return (
                <TableRow key={rec.profile_id}>
                  <TableCell>
                    <span className="account-code">{rec.account}</span>
                  </TableCell>
                  <TableCell>
                    <Link to={`/reconciliations/${entity}/${period}/${rec.profile_id}`}>{rec.name}</Link>
                    {rec.current === false && (
                      <Tag size="sm" type="warm-gray">
                        {t("recs.stale")}
                      </Tag>
                    )}
                  </TableCell>
                  <TableCell>
                    <Tag size="sm" type={RISK_COLOR[rec.risk]}>
                      {t(`recs.risk.${rec.risk}`)}
                    </Tag>
                  </TableCell>
                  <TableCell>
                    <Tag size="sm" type={STATUS_COLOR[rec.status]}>
                      {t(`recs.status.${rec.status}`)}
                    </Tag>
                  </TableCell>
                  <TableCell className="cell-number">
                    {rec.gl_minor === null ? (
                      <span className="muted">{t("recs.notRead")}</span>
                    ) : (
                      <Money minor={rec.gl_minor} currency={rec.currency} exponent={exponent(rec.currency)} />
                    )}
                  </TableCell>
                  <TableCell className="cell-number">
                    {rec.unexplained_minor === null ? (
                      <span className="muted">—</span>
                    ) : (
                      <span className={state === "outside" ? "amount-outside" : undefined}>
                        <Money minor={rec.unexplained_minor} currency={rec.currency} exponent={exponent(rec.currency)} />
                      </span>
                    )}
                  </TableCell>
                  <TableCell>{who === null ? "" : <PersonName id={who} />}</TableCell>
                  <TableCell className="cell-number">
                    {rec.oldest_item_days ?? ""}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
    </TableContainer>
  );
}
