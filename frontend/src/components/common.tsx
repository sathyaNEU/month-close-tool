// Small pieces every page uses (Stage 9a).

import { Button, InlineLoading, InlineNotification, Tag } from "@carbon/react";
import type { ReactNode } from "react";

import { describe } from "../api/problem";
import { usePerson } from "../api/queries";
import type { JournalStatus, Period } from "../api/types";
import { t } from "../i18n/i18n";
import { formatAmount, formatMoney } from "../i18n/format";

/** A page's heading, with what it is about and what can be done there. */
export function PageHeader({ title, subtitle, actions, children }: {
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="page-header">
      {children}
      <div className="page-header__row">
        <div>
          <h1 className="page-header__title">{title}</h1>
          {subtitle !== undefined && <div className="page-header__subtitle">{subtitle}</div>}
        </div>
        {actions !== undefined && <div className="page-header__actions">{actions}</div>}
      </div>
    </header>
  );
}

/** What went wrong, in words people can act on, with the reference to give support. */
export function ProblemNotice({ error, onRetry, lowContrast = false }: {
  error: unknown;
  onRetry?: () => void;
  lowContrast?: boolean;
}) {
  const said = describe(error);
  const reference = said.reference === undefined ? "" : ` ${t("app.reference", { reference: said.reference })}`;
  return (
    <div className="problem-notice">
      <InlineNotification
        kind="error"
        title={said.title}
        subtitle={`${said.detail}${reference}`}
        hideCloseButton
        lowContrast={lowContrast}
      />
      {onRetry !== undefined && (
        <Button kind="tertiary" size="sm" onClick={onRetry}>
          {t("app.retry")}
        </Button>
      )}
    </div>
  );
}

export function Loading({ label = t("app.loading") }: { label?: string }) {
  return (
    <div className="loading-block">
      <InlineLoading description={label} />
    </div>
  );
}

export function Money({ minor, currency, exponent, bare = false }: {
  minor: bigint;
  currency: string;
  exponent: number;
  bare?: boolean;
}) {
  return <span className="money">{bare ? formatAmount(minor, exponent) : formatMoney(minor, currency, exponent)}</span>;
}

const STATUS_COLOR: Record<JournalStatus, "gray" | "blue" | "green" | "teal" | "red" | "purple" | "cool-gray"> = {
  draft: "gray",
  pending_approval: "blue",
  approved: "green",
  posting: "teal",
  posted: "teal",
  erp_confirmed: "purple",
  cancelled: "cool-gray",
};

export function StatusTag({ status }: { status: JournalStatus }) {
  return (
    <Tag type={STATUS_COLOR[status]} size="sm">
      {t(`status.${status}`)}
    </Tag>
  );
}

const PERIOD_COLOR: Record<Period["status"], "green" | "blue" | "gray" | "cool-gray"> = {
  open: "green",
  soft_closed: "blue",
  closed: "gray",
  locked: "cool-gray",
};

export function PeriodTag({ status }: { status: Period["status"] }) {
  return (
    <Tag type={PERIOD_COLOR[status]} size="sm">
      {t(`period.${status}`)}
    </Tag>
  );
}

/** A person's name from the directory, or their id until (or unless) it is known. */
export function PersonName({ id }: { id: string | null | undefined }) {
  const person = usePerson(id);
  if (id === null || id === undefined) return null;
  if (id.startsWith("system:")) return <span>{t("journal.system")}</span>;
  const known = person.data;
  return known ? <span title={known.email}>{known.display_name}</span> : <span>{id}</span>;
}
