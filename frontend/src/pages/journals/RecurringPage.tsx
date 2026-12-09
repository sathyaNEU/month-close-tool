// Recurring journals (Stage 9b): the working entity's active recurring journals, each with its schedule, one
// journal's amount, the next period it is due, the periods it was due but not made (skipped: its preparer was told
// why, usually a period that wasn't open), and the journals it made. Their definitions are configurations, changed
// through maker-checker (Stage 9c); this page reads.

import { Tag, Tile } from "@carbon/react";
import { Link } from "react-router";

import { usePeriods, useRecurringSchedule } from "../../api/queries";
import type { RecurringItem } from "../../api/types";
import { useWorkingContext } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice, StatusTag } from "../../components/common";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { journalNumber, useExponents } from "./shared";

export function RecurringPage() {
  const periods = usePeriods();
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("recurring.title")} subtitle={t("context.pickEntity")} />;
  return <Schedule entity={entity} />;
}

function Schedule({ entity }: { entity: string }) {
  const schedule = useRecurringSchedule(entity);
  const exponent = useExponents(entity);
  if (schedule.isPending) return <Loading />;
  if (schedule.isError) return <ProblemNotice error={schedule.error} onRetry={() => void schedule.refetch()} />;
  const items = schedule.data.items;
  return (
    <>
      <PageHeader title={t("recurring.title")} subtitle={t("recurring.intro", { entity })} />
      {items.length === 0 ? (
        <p className="empty-state">{t("recurring.none", { entity })}</p>
      ) : (
        <ul className="recurring-list">
          {items.map((item) => (
            <Recurring key={item.recurring_id} entity={entity} item={item} exponent={exponent?.(item.currency) ?? 2} />
          ))}
        </ul>
      )}
    </>
  );
}

function Recurring({ entity, item, exponent }: { entity: string; item: RecurringItem; exponent: number }) {
  const heading = `recurring-${item.recurring_id}`;
  const until = item.last_period === null ? t("recurring.open") : formatPeriod(item.last_period);
  return (
    <li>
      <Tile className="recurring">
        <h2 id={heading} className="recurring__title">
          {item.description}
        </h2>
        <p className="muted">
          <code className="column-name">{item.recurring_id}</code> · {item.template_id}
        </p>
        <dl className="facts">
          <div className="facts__row">
            <dt>{t("recurring.schedule")}</dt>
            <dd>
              {t(`recurring.frequency.${item.frequency}`, { day: item.day })} ·{" "}
              {t("recurring.from", { first: formatPeriod(item.first_period), until })}
            </dd>
          </div>
          <div className="facts__row">
            <dt>{t("recurring.amount")}</dt>
            <dd>
              <Money minor={item.amount_minor} currency={item.currency} exponent={exponent} />{" "}
              <span className="muted">{t("recurring.lines", { count: item.line_count })}</span>
            </dd>
          </div>
          <div className="facts__row">
            <dt>{t("recurring.preparer")}</dt>
            <dd>
              <PersonName id={item.preparer} />
              {item.auto_approve && <span className="muted"> · {t("recurring.autoApprove")}</span>}
            </dd>
          </div>
          <div className="facts__row">
            <dt>{t("recurring.next")}</dt>
            <dd>{item.next_due === null ? t("recurring.noneDue") : formatPeriod(item.next_due)}</dd>
          </div>
          {item.missed.length > 0 && (
            <div className="facts__row">
              <dt>{t("recurring.missed")}</dt>
              <dd>
                {item.missed.map((period) => (
                  <Tag key={period} type="red" size="sm">
                    {formatPeriod(period)}
                  </Tag>
                ))}
                <p className="helper">{t("recurring.missedHelp")}</p>
              </dd>
            </div>
          )}
        </dl>
        <h3 className="recurring__made">{t("recurring.made")}</h3>
        {item.journals.length === 0 ? (
          <p className="muted">{t("recurring.madeNone")}</p>
        ) : (
          <ul className="recurring__journals">
            {item.journals.map((j) => (
              <li key={j.journal_id}>
                <span className="recurring__period">{formatPeriod(j.period)}</span>
                <Link to={`/journals/${j.journal_id}`}>{journalNumber({ entity_id: entity, number: j.number })}</Link>
                <StatusTag status={j.status} />
              </li>
            ))}
          </ul>
        )}
      </Tile>
    </li>
  );
}
