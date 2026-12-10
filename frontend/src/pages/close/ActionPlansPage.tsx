// Action plans (Stage 17c-1): the working entity's plans on required adjustments, of every period, by due date:
// open ones first, or the overdue, the done, or all; everyone's, or only the caller's.

import { Anchor, Badge, Group, Paper, SegmentedControl, Stack, Switch, Text } from "@mantine/core";
import { useState } from "react";
import { Link } from "react-router";

import type { ActionPlanQuery } from "../../api/endpoints";
import { useActionPlans, useSetup } from "../../api/queries";
import type { ReconActionPlanRow } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Pager, usePager } from "../../components/Pager";
import { Loading, Money, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDate, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, RecordTable, type TableColumn } from "../../ui/page";
import { planState } from "./plans";

type State = NonNullable<ActionPlanQuery["state"]>;
const STATES: State[] = ["open", "overdue", "done", "all"];

export function ActionPlansPage() {
  const workspace = useWorkspace();
  const entity = workspace.entity;
  const setup = useSetup(entity);
  const [state, setState] = useState<State>("open");
  const [mine, setMine] = useState(false);
  const title = t("recs.plans.title");
  const crumbs = [{ label: t("nav.module.reconciliations"), to: "/reconciliations" }, { label: title }];
  const query: ActionPlanQuery | undefined =
    entity === undefined ? undefined : { entity_id: entity, state, ...(mine ? { mine: true } : {}) };
  const pager = usePager(query ?? null);
  const found = useActionPlans(
    query === undefined ? undefined : { ...query, limit: 50, ...(pager.cursor === undefined ? {} : { cursor: pager.cursor }) },
  );
  if (entity === undefined) return <PageHeader title={title} subtitle={t("context.pickEntity")} crumbs={crumbs} />;
  const columns: TableColumn<ReconActionPlanRow>[] = [
    {
      key: "due",
      header: t("recs.plans.col.due"),
      cell: (plan) => (
        <Group gap={6} wrap="nowrap">
          <Text size="sm" style={{ whiteSpace: "nowrap" }}>
            {formatDate(plan.due_on)}
          </Text>
          {plan.overdue && (
            <Badge color="red" variant="light" radius="sm" tt="none" size="sm">
              {t("recs.plan.overdue")}
            </Badge>
          )}
        </Group>
      ),
    },
    {
      key: "reconciliation",
      header: t("recs.plans.col.reconciliation"),
      cell: (plan) => (
        <Anchor component={Link} to={`/reconciliations/${plan.entity_id}/${plan.period}/${plan.profile_id}`} size="sm">
          {`${plan.account} ${plan.name} · ${formatPeriod(plan.period)}`}
        </Anchor>
      ),
    },
    { key: "item", header: t("recs.plans.col.item"), cell: (plan) => plan.item_description },
    {
      key: "amount",
      header: t("recs.plans.col.amount"),
      numeric: true,
      cell: (plan) => (
        <Money minor={plan.item_minor} currency={plan.currency} exponent={setup.data?.currency_exponents[plan.currency] ?? 2} />
      ),
    },
    { key: "owner", header: t("recs.plans.col.owner"), cell: (plan) => <PersonName id={plan.owner} /> },
    { key: "action", header: t("recs.plans.col.action"), cell: (plan) => plan.action },
    { key: "state", header: t("recs.plans.col.state"), cell: (plan) => planState(plan) },
  ];
  return (
    <>
      <PageHeader title={title} subtitle={t("recs.plans.intro", { entity })} crumbs={crumbs} />
      <Stack gap="sm">
        <Group gap="lg" align="center">
          <SegmentedControl
            aria-label={t("recs.plans.which")}
            value={state}
            onChange={(value) => {
              setState(STATES.find((s) => s === value) ?? "open");
            }}
            data={STATES.map((value) => ({ value, label: t(`recs.plans.state.${value}`) }))}
          />
          <Switch
            label={t("recs.plans.mine")}
            checked={mine}
            onChange={(event) => {
              setMine(event.currentTarget.checked);
            }}
          />
        </Group>
        {found.isPending ? (
          <Loading />
        ) : found.isError ? (
          <ProblemNotice error={found.error} />
        ) : found.data.items.length === 0 && pager.page === 1 ? (
          <Empty>{t("recs.plans.none")}</Empty>
        ) : (
          <>
            <Paper withBorder radius="md">
              <RecordTable label={title} rows={found.data.items} rowKey={(plan) => plan.plan_id} columns={columns} />
            </Paper>
            <Pager pager={pager} nextCursor={found.data.next_cursor} busy={found.isPlaceholderData} />
          </>
        )}
      </Stack>
    </>
  );
}
