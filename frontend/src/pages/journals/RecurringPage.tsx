// Recurring journals (Stage 9b; Closewise's design since Stage 14): the working entity's active recurring journals,
// each with its schedule, one journal's amount, the next period it is due, the periods it was due but not made
// (skipped: its preparer was told why, usually a period that wasn't open), and the journals it made. Their
// definitions are configurations, changed through maker-checker (Stage 9c); this page reads.

import { Anchor, Badge, Group, Paper, Stack, Text, Title } from "@mantine/core";
import { Link } from "react-router";

import { usePeriods, useRecurringSchedule } from "../../api/queries";
import type { RecurringItem } from "../../api/types";
import { useWorkingContext } from "../../app/workspace";
import { Loading, Money, PageHeader, PersonName, ProblemNotice, StatusTag } from "../../components/common";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Facts, type Crumb } from "../../ui/page";
import { journalNumber, useExponents } from "./shared";

const CRUMBS: Crumb[] = [{ label: t("nav.module.journals") }, { label: t("recurring.title") }];

export function RecurringPage() {
  const periods = usePeriods();
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) {
    return <PageHeader title={t("recurring.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  }
  return <Schedule entity={entity} />;
}

function Schedule({ entity }: { entity: string }) {
  const schedule = useRecurringSchedule(entity);
  const exponent = useExponents(entity);
  const header = <PageHeader title={t("recurring.title")} subtitle={t("recurring.intro", { entity })} crumbs={CRUMBS} />;
  if (schedule.isPending) return <>{header}<Loading /></>;
  if (schedule.isError) {
    return (
      <>
        {header}
        <ProblemNotice error={schedule.error} onRetry={() => void schedule.refetch()} />
      </>
    );
  }
  const items = schedule.data.items;
  return (
    <>
      {header}
      {items.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("recurring.none", { entity })}</Empty>
        </Paper>
      ) : (
        <ul className="cw-card-list">
          {items.map((item) => (
            <Recurring key={item.recurring_id} entity={entity} item={item} exponent={exponent?.(item.currency) ?? 2} />
          ))}
        </ul>
      )}
    </>
  );
}

function Recurring({ entity, item, exponent }: { entity: string; item: RecurringItem; exponent: number }) {
  const until = item.last_period === null ? t("recurring.open") : formatPeriod(item.last_period);
  const facts = [
    {
      label: t("recurring.schedule"),
      value: `${t(`recurring.frequency.${item.frequency}`, { day: item.day })} · ${t("recurring.from", {
        first: formatPeriod(item.first_period),
        until,
      })}`,
    },
    {
      label: t("recurring.amount"),
      value: (
        <>
          <Money minor={item.amount_minor} currency={item.currency} exponent={exponent} />{" "}
          <Text span size="sm" c="dimmed">
            {t("recurring.lines", { count: item.line_count })}
          </Text>
        </>
      ),
    },
    {
      label: t("recurring.preparer"),
      value: (
        <>
          <PersonName id={item.preparer} />
          {item.auto_approve && (
            <Text span size="sm" c="dimmed">
              {" "}
              · {t("recurring.autoApprove")}
            </Text>
          )}
        </>
      ),
    },
    {
      label: t("recurring.next"),
      value: item.next_due === null ? t("recurring.noneDue") : formatPeriod(item.next_due),
    },
  ];
  if (item.missed.length > 0) {
    facts.push({
      label: t("recurring.missed"),
      value: (
        <Stack gap={4}>
          <Group gap={6}>
            {item.missed.map((period) => (
              <Badge key={period} color="red" variant="light" radius="sm" tt="none">
                {formatPeriod(period)}
              </Badge>
            ))}
          </Group>
          <Text size="xs" c="dimmed">
            {t("recurring.missedHelp")}
          </Text>
        </Stack>
      ),
    });
  }
  return (
    <li>
      <Paper withBorder radius="md" p="lg" shadow="xs">
        <Stack gap="md">
          <Stack gap={2}>
            <Title order={2} fz={18} fw={650}>
              {item.description}
            </Title>
            <Text size="sm" c="dimmed">
              <code className="column-name">{item.recurring_id}</code> · {item.template_id}
            </Text>
          </Stack>
          <Facts items={facts} />
          <Stack gap={6}>
            <Title order={3} fz={14} fw={650}>
              {t("recurring.made")}
            </Title>
            {item.journals.length === 0 ? (
              <Empty>{t("recurring.madeNone")}</Empty>
            ) : (
              <Stack gap={6} component="ul" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                {item.journals.map((j) => (
                  <Group key={j.journal_id} component="li" gap="sm" wrap="nowrap">
                    <Text size="sm" c="dimmed" w={130}>
                      {formatPeriod(j.period)}
                    </Text>
                    <Anchor component={Link} to={`/journals/${j.journal_id}`} size="sm" fw={600}>
                      {journalNumber({ entity_id: entity, number: j.number })}
                    </Anchor>
                    <StatusTag status={j.status} />
                  </Group>
                ))}
              </Stack>
            )}
          </Stack>
        </Stack>
      </Paper>
    </li>
  );
}
