// Periods (Stage 9b): an entity's accounting periods, and the controller's moves between their states.

import {
  Button,
  InlineNotification,
  Link,
  Modal,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  TextArea,
} from "@carbon/react";
import { Add } from "@carbon/icons-react";
import { useState } from "react";

import type { PeriodVerb } from "../../api/endpoints";
import { usePeriodMoves, usePeriods } from "../../api/queries";
import type { Period } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PeriodTag, PersonName, ProblemNotice } from "../../components/common";
import { formatDate, formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";

const MOVES: Record<Period["status"], PeriodVerb[]> = {
  open: ["soft-close", "close"],
  soft_closed: ["close", "reopen"],
  closed: ["lock", "reopen"],
  locked: [],
};

function nextPeriod(period: string): string {
  const [y = 2026, m = 1] = period.split("-").map(Number);
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, "0")}`;
}

function lastChange(p: Period): { who: string | null; when: string | null } {
  const changes: [string | null, string | null][] = [
    [p.locked_by, p.locked_at],
    [p.closed_by, p.closed_at],
    [p.reopened_by, p.reopened_at],
    [p.soft_closed_by, p.soft_closed_at],
    [p.opened_by, p.opened_at],
  ];
  const latest = changes.filter(([, when]) => when !== null).sort((a, b) => (b[1] ?? "").localeCompare(a[1] ?? ""))[0];
  return { who: latest?.[0] ?? null, when: latest?.[1] ?? null };
}

export function PeriodsPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) {
    return <PageHeader title={t("periods.title")} subtitle={t("context.pickEntity")} />;
  }
  const rows = (periods.data?.items ?? []).filter((p) => p.entity_id === entity);
  const manages = workspace.can("period.manage", entity);
  const exports = workspace.can("evidence.export", entity); // Stage 11a: controllers and auditors
  return (
    <>
      <PageHeader
        title={t("periods.title")}
        subtitle={t("periods.intro", { entity })}
        actions={manages && rows.length > 0 && <OpenNext entity={entity} latest={rows[0]?.period ?? ""} />}
      />
      {periods.isPending ? (
        <Loading />
      ) : periods.isError ? (
        <ProblemNotice error={periods.error} onRetry={() => void periods.refetch()} />
      ) : rows.length === 0 ? (
        <p className="empty-state">{t("periods.empty", { entity })}</p>
      ) : (
        <TableContainer>
          <Table size="md" aria-label={t("periods.title")}>
            <TableHead>
              <TableRow>
                <TableHeader>{t("periods.col.period")}</TableHeader>
                <TableHeader>{t("periods.col.dates")}</TableHeader>
                <TableHeader>{t("periods.col.status")}</TableHeader>
                <TableHeader>{t("periods.col.changed")}</TableHeader>
                {exports && <TableHeader>{t("periods.col.evidence")}</TableHeader>}
                {manages && <TableHeader>{t("periods.col.actions")}</TableHeader>}
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((p) => (
                <PeriodRow key={p.period} row={p} manages={manages} exports={exports} />
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
    </>
  );
}

function OpenNext({ entity, latest }: { entity: string; latest: string }) {
  const next = nextPeriod(latest);
  const { open } = usePeriodMoves(entity, next);
  return (
    <div className="journal-actions">
      <Button
        renderIcon={Add}
        disabled={open.isPending}
        onClick={() => {
          open.mutate(next);
        }}
      >
        {t("periods.openNext", { period: formatPeriod(next) })}
      </Button>
      {open.error !== null && <ProblemNotice error={open.error} lowContrast />}
    </div>
  );
}

/** The period's evidence pack, a ZIP the browser saves: a plain link, so a large pack streams to disk. */
function evidenceHref(row: Period): string {
  const query = new URLSearchParams({ entity_id: row.entity_id, period: row.period });
  return `/api/v1/evidence-packs?${query.toString()}`;
}

function PeriodRow({ row, manages, exports }: { row: Period; manages: boolean; exports: boolean }) {
  const { move } = usePeriodMoves(row.entity_id, row.period);
  const [reopening, setReopening] = useState(false);
  const [reason, setReason] = useState("");
  const change = lastChange(row);
  const name = formatPeriod(row.period);
  return (
    <TableRow>
      <TableCell>{name}</TableCell>
      <TableCell>
        {formatDate(row.starts_on)} – {formatDate(row.ends_on)}
      </TableCell>
      <TableCell>
        <PeriodTag status={row.status} />
      </TableCell>
      <TableCell>
        {change.when !== null && (
          <>
            <PersonName id={change.who} />, {formatDateTime(change.when)}
          </>
        )}
      </TableCell>
      {exports && (
        <TableCell>
          <Link href={evidenceHref(row)} download={`evidence-${row.entity_id}-${row.period}.zip`}>
            {t("periods.evidence")}
            <span className="cds--visually-hidden"> {name}</span>
          </Link>
        </TableCell>
      )}
      {manages && (
        <TableCell>
          <div className="row-actions">
            {MOVES[row.status].map((verb) => (
              <Button
                key={verb}
                kind={verb === "reopen" ? "ghost" : "tertiary"}
                size="sm"
                disabled={move.isPending}
                onClick={() => {
                  if (verb === "reopen") setReopening(true);
                  else move.mutate({ verb, etag: row.etag });
                }}
              >
                {t(`periods.move.${verb}`)}
                <span className="cds--visually-hidden"> {name}</span>
              </Button>
            ))}
          </div>
          {move.error !== null && <ProblemNotice error={move.error} lowContrast />}
          {move.isSuccess && (
            <InlineNotification
              kind="success"
              lowContrast
              hideCloseButton
              title={t("periods.done", { period: name, status: t(`period.${move.data.status}`) })}
            />
          )}
          <Modal
            open={reopening}
            danger
            modalHeading={t("periods.reopen.title", { period: name })}
            primaryButtonText={t("periods.move.reopen")}
            secondaryButtonText={t("journal.confirm.back")}
            primaryButtonDisabled={reason.trim() === ""}
            onRequestClose={() => {
              setReopening(false);
            }}
            onRequestSubmit={() => {
              setReopening(false);
              move.mutate({ verb: "reopen", etag: row.etag, reason: reason.trim() });
              setReason("");
            }}
          >
            <TextArea
              id={`reopen-${row.period}`}
              labelText={t("periods.reopen.reason")}
              helperText={t("periods.reopen.help")}
              value={reason}
              maxLength={2000}
              onChange={(e) => {
                setReason(e.target.value);
              }}
            />
          </Modal>
        </TableCell>
      )}
    </TableRow>
  );
}
