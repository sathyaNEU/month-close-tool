// The flux review (Stage 9b): each account this period against the last, the changes that need explaining, the
// explanations (bound to the server's amounts, so a later change needs a new one), and the reviewer's sign-off.

import {
  Button,
  InlineNotification,
  Modal,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  TextArea,
} from "@carbon/react";
import { useState } from "react";

import { useFlux, useFluxChanges, usePeriods, useSetup } from "../../api/queries";
import type { FluxLine } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";

export function FluxPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  const flux = useFlux(entity, period);
  const setup = useSetup(entity);
  const [explaining, setExplaining] = useState<FluxLine | null>(null);
  if (entity === undefined) return <PageHeader title={t("flux.title")} subtitle={t("context.pickEntity")} />;
  if (period === undefined) return <PageHeader title={t("flux.title")} subtitle={t("context.pickPeriod")} />;
  if (flux.isPending) return <Loading />;
  if (flux.isError) return <ProblemNotice error={flux.error} onRetry={() => void flux.refetch()} />;
  const f = flux.data;
  const exponent = setup.data?.currency_exponents[f.currency] ?? 2;
  const names = new Map((setup.data?.chart.accounts ?? []).map((a) => [a.code, a.name]));
  const canExplain = workspace.can("close.prepare", entity);
  return (
    <>
      <PageHeader
        title={t("flux.title")}
        subtitle={t("flux.intro", {
          entity,
          period: formatPeriod(f.period),
          comparison: formatPeriod(f.comparison_period),
          currency: f.currency,
        })}
        actions={<Review entity={entity} period={period} flux={f} canReview={workspace.can("close.review", entity)} />}
      />
      <p className="muted" aria-live="polite">
        {t("flux.progress", { explained: f.explained, needing: f.needing_explanation })}
      </p>
      {f.lines.length === 0 ? (
        <p className="empty-state">{t("flux.none")}</p>
      ) : (
        <TableContainer>
          <div className="table-scroll" role="region" aria-label={t("flux.title")} tabIndex={0}>
            <Table size="md" aria-label={t("flux.title")}>
              <TableHead>
                <TableRow>
                  <TableHeader>{t("flux.col.account")}</TableHeader>
                  <TableHeader>{t("flux.col.measure")}</TableHeader>
                  <TableHeader className="cell-number">{t("flux.col.current")}</TableHeader>
                  <TableHeader className="cell-number">{t("flux.col.comparison")}</TableHeader>
                  <TableHeader className="cell-number">{t("flux.col.change")}</TableHeader>
                  <TableHeader className="cell-number">{t("flux.col.percent")}</TableHeader>
                  <TableHeader>{t("flux.col.explanation")}</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {f.lines.map((line) => (
                  <TableRow key={line.account}>
                    <TableCell>
                      <span className="account-code">{line.account}</span> {names.get(line.account) ?? ""}
                    </TableCell>
                    <TableCell>{t(`flux.measure.${line.measure}`)}</TableCell>
                    <TableCell className="cell-number">
                      <Money minor={line.current_minor} currency={f.currency} exponent={exponent} bare />
                    </TableCell>
                    <TableCell className="cell-number">
                      <Money minor={line.comparison_minor} currency={f.currency} exponent={exponent} bare />
                    </TableCell>
                    <TableCell className="cell-number">
                      <Money minor={line.change_minor} currency={f.currency} exponent={exponent} bare />
                    </TableCell>
                    <TableCell className="cell-number">{line.percent === null ? "" : `${line.percent}%`}</TableCell>
                    <TableCell>
                      <Explanation
                        line={line}
                        canExplain={canExplain}
                        onExplain={() => {
                          setExplaining(line);
                        }}
                      />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TableContainer>
      )}
      {explaining !== null && (
        <Explain
          entity={entity}
          period={period}
          line={explaining}
          onClose={() => {
            setExplaining(null);
          }}
        />
      )}
    </>
  );
}

function Explanation({ line, canExplain, onExplain }: { line: FluxLine; canExplain: boolean; onExplain: () => void }) {
  const x = line.explanation;
  return (
    <div className="flux-explanation">
      {x !== null && (
        <>
          <p>{x.explanation}</p>
          <p className="muted">
            <PersonName id={x.explained_by} />, {formatDateTime(x.explained_at)}
          </p>
          {!x.current && (
            <Tag size="sm" type="red">
              {t("flux.stale")}
            </Tag>
          )}
        </>
      )}
      {line.needs_explanation && (!x?.current) && (
        <Tag size="sm" type="magenta">
          {t("flux.needs")}
        </Tag>
      )}
      {canExplain && line.needs_explanation && (
        <Button kind="ghost" size="sm" onClick={onExplain}>
          {t("flux.explain")}
          <span className="cds--visually-hidden"> {line.account}</span>
        </Button>
      )}
    </div>
  );
}

function Explain({ entity, period, line, onClose }: { entity: string; period: string; line: FluxLine; onClose: () => void }) {
  const { explain } = useFluxChanges(entity, period);
  const [text, setText] = useState(line.explanation?.explanation ?? "");
  return (
    <Modal
      open
      modalHeading={t("flux.explain.title", { account: line.account })}
      primaryButtonText={t("flux.explain")}
      secondaryButtonText={t("journal.confirm.back")}
      primaryButtonDisabled={text.trim() === "" || explain.isPending}
      onRequestClose={onClose}
      onRequestSubmit={() => {
        explain.mutate({ account: line.account, explanation: text.trim() }, { onSuccess: onClose });
      }}
    >
      <TextArea
        id="flux-explanation"
        labelText={t("flux.explain.label")}
        helperText={t("flux.explain.help")}
        value={text}
        maxLength={4000}
        onChange={(e) => {
          setText(e.target.value);
        }}
      />
      {explain.error !== null && <ProblemNotice error={explain.error} lowContrast />}
    </Modal>
  );
}

function Review({ entity, period, flux, canReview }: {
  entity: string;
  period: string;
  flux: { review: { reviewed_by: string; reviewed_at: string; current: boolean } | null; unexplained: string[] };
  canReview: boolean;
}) {
  const { review } = useFluxChanges(entity, period);
  const done = flux.review;
  return (
    <div className="journal-actions">
      {done !== null && (
        <InlineNotification
          kind={done.current ? "success" : "warning"}
          lowContrast
          hideCloseButton
          title={done.current ? t("flux.done.review") : t("flux.reviewStale")}
          subtitle={formatDateTime(done.reviewed_at)}
        >
          <PersonName id={done.reviewed_by} />
        </InlineNotification>
      )}
      {canReview && (!done?.current) && (
        <Button
          disabled={review.isPending || flux.unexplained.length > 0}
          onClick={() => {
            review.mutate();
          }}
        >
          {t("flux.review")}
        </Button>
      )}
      {review.error !== null && <ProblemNotice error={review.error} lowContrast />}
    </div>
  );
}
