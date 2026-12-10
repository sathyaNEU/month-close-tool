// Small pieces every page uses (Stage 9a; drawn with Mantine since Stage 14).

import { WarningFilled } from "../ui/icons";
import { Alert, Button, Group, List, Loader, Stack, Text } from "@mantine/core";

import { describe, isApiError } from "../api/problem";
import { usePerson } from "../api/queries";
import type { JournalStatus, Period } from "../api/types";
import { t } from "../i18n/i18n";
import { formatAmount, formatMoney } from "../i18n/format";
import { StatusBadge } from "../ui/page";

export { PageHeader } from "../ui/page";

/** What went wrong, in words people can act on, with the reference to give support. With ``issues``, a refusal's
 * own problems are listed too: where no form shows them by its fields, they are the only way to know what to fix.
 * ``lowContrast`` asked Carbon for its quieter style; every notice is quiet now, and the prop goes when its callers
 * move (14c). */
export function ProblemNotice({ error, onRetry, issues = false }: {
  error: unknown;
  onRetry?: () => void;
  lowContrast?: boolean;
  issues?: boolean;
}) {
  const said = describe(error);
  const reference = said.reference === undefined ? "" : ` ${t("app.reference", { reference: said.reference })}`;
  const listed = issues && isApiError(error) ? (error.problem.issues ?? []) : [];
  const refused = isApiError(error) ? (error.problem.refusals ?? []) : []; // Stage 15d: a batch's commands
  return (
    <Alert
      color="red"
      variant="light"
      title={said.title}
      icon={<WarningFilled size={18} aria-hidden />}
      className="problem-notice"
      my="sm"
    >
      <Stack gap="xs">
        <Text size="sm">{`${said.detail}${reference}`}</Text>
        {listed.length > 0 && (
          <List size="sm" spacing={4}>
            {listed.map((issue, i) => (
              <List.Item key={`${issue.path}-${String(i)}`}>
                {issue.path !== "" && issue.path !== "/" && <code className="column-name">{issue.path}</code>}{" "}
                {issue.message}
              </List.Item>
            ))}
          </List>
        )}
        {refused.length > 0 && (
          <List size="sm" spacing={4}>
            {refused.map((r) => (
              <List.Item key={r.index}>
                {t("app.refusal", { n: r.index + 1, title: r.title, detail: r.detail ?? "" })}
              </List.Item>
            ))}
          </List>
        )}
        {onRetry !== undefined && (
          <Group>
            <Button variant="default" size="xs" onClick={onRetry}>
              {t("app.retry")}
            </Button>
          </Group>
        )}
      </Stack>
    </Alert>
  );
}

export function Loading({ label = t("app.loading") }: { label?: string }) {
  return (
    <Group gap="sm" py="lg" role="status" aria-live="polite" className="loading-block">
      <Loader size="sm" />
      <Text size="sm" c="dimmed">
        {label}
      </Text>
    </Group>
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

/** A journal's status, coloured as every status is (brand.ts). */
export function StatusTag({ status }: { status: JournalStatus }) {
  return <StatusBadge status={status} label={t(`status.${status}`)} />;
}

/** A period's status: open, soft-closed, closed or locked. */
export function PeriodTag({ status }: { status: Period["status"] }) {
  return <StatusBadge status={status} label={t(`period.${status}`)} />;
}

/** A person's name from the directory, or their id until (or unless) it is known. */
export function PersonName({ id }: { id: string | null | undefined }) {
  const person = usePerson(id);
  if (id === null || id === undefined) return null;
  if (id.startsWith("system:")) return <span>{t("journal.system")}</span>;
  const known = person.data;
  return known ? <span title={known.email}>{known.display_name}</span> : <span>{id}</span>;
}
