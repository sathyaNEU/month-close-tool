// Journals (Stage 14, Closewise): every journal in the caller's entities, filtered, a page at a time, in a grid.

import { Add, Close, DocumentImport } from "../../ui/icons";
import { Button, Checkbox, Group, Paper, Select, Stack, Text } from "@mantine/core";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { useJournals } from "../../api/queries";
import type { JournalStatus } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, ProblemNotice } from "../../components/common";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, PageHeader } from "../../ui/page";
import { JournalTable } from "./JournalTable";

const STATUSES: JournalStatus[] = [
  "draft", "pending_approval", "approved", "posting", "posted", "erp_confirmed", "erp_rejected", "cancelled",
];
const PAGE = 50;

export function JournalList() {
  const workspace = useWorkspace();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const mine = params.get("mine") === "true";
  const rule = params.get("rule") ?? ""; // Stage 16b-3: a journal rule's journals, from its page
  const filters = { entity: workspace.entity, period: workspace.period, status, mine, rule };
  const [paging, setPaging] = useState<{ filters: string; cursors: string[] }>({ filters: "", cursors: [] });
  const key = JSON.stringify(filters);
  const cursors = paging.filters === key ? paging.cursors : []; // a change of filters starts again at page one
  const journals = useJournals({
    entity_id: workspace.entity,
    period: workspace.period,
    status: status === "" ? undefined : status,
    mine: mine || undefined,
    rule_id: rule === "" ? undefined : rule,
    limit: PAGE,
    cursor: cursors.at(-1),
  });
  const setFilter = (name: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(name);
    else next.set(name, value);
    setParams(next, { replace: true });
  };
  const canPrepare = workspace.entitiesWhere("journal.prepare").length > 0;
  const scope = [
    workspace.entity ?? t("context.allEntities"),
    workspace.period === undefined ? t("context.allPeriods") : formatPeriod(workspace.period),
  ].join(" · ");
  return (
    <>
      <PageHeader
        title={t("journals.title")}
        subtitle={scope}
        crumbs={[{ label: t("nav.module.journals") }, { label: t("journals.title") }]}
        actions={
          canPrepare && (
            <>
              <Button
                variant="default"
                leftSection={<DocumentImport size={16} />}
                onClick={() => {
                  void navigate("/journals/import");
                }}
              >
                {t("journals.import")}
              </Button>
              <Button
                leftSection={<Add size={16} />}
                onClick={() => {
                  void navigate("/journals/new");
                }}
              >
                {t("nav.newJournal")}
              </Button>
            </>
          )
        }
      />
      <Stack gap="md" aria-busy={journals.isFetching}>
        <Paper withBorder radius="md" px="md" py="sm" component="section" aria-label={t("journals.filters")}>
          <Group gap="lg" wrap="wrap" align="flex-end">
            <Select
              id="journal-status"
              label={t("journals.filter.status")}
              size="sm"
              w={220}
              allowDeselect={false}
              data={[
                { value: "", label: t("journals.filter.anyStatus") },
                ...STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) })),
              ]}
              value={status}
              onChange={(value) => {
                setFilter("status", value);
              }}
            />
            <Checkbox
              id="journal-mine"
              label={t("journals.filter.mine")}
              checked={mine}
              onChange={(event) => {
                setFilter("mine", event.currentTarget.checked ? "true" : null);
              }}
              mb={8}
            />
            {rule !== "" && (
              <Button
                variant="light"
                size="xs"
                mb={6}
                rightSection={<Close size={14} />}
                aria-label={t("journals.filter.ruleClear", { rule })}
                onClick={() => {
                  setFilter("rule", null);
                }}
              >
                {t("journals.filter.rule", { rule })}
              </Button>
            )}
            {journals.data !== undefined && (
              <Text size="sm" c="dimmed" ml="auto" mb={6}>
                {t("journals.shown", { count: journals.data.items.length })}
              </Text>
            )}
          </Group>
        </Paper>
        {journals.isPending ? (
          <Loading />
        ) : journals.isError ? (
          <ProblemNotice error={journals.error} onRetry={() => void journals.refetch()} />
        ) : journals.data.items.length === 0 ? (
          <Paper withBorder radius="md" p="xl">
            <Empty>{t("journals.empty")}</Empty>
          </Paper>
        ) : (
          <JournalTable
            journals={journals.data.items}
            label={t("journals.title")}
            columns={["number", "date", "description", "status", "amount", "preparedBy", "level"]}
          />
        )}
        <Group component="nav" aria-label={t("journals.page", { page: cursors.length + 1 })} justify="flex-end" gap="xs">
          <Button
            variant="subtle"
            size="xs"
            disabled={cursors.length === 0}
            onClick={() => {
              setPaging({ filters: key, cursors: cursors.slice(0, -1) });
            }}
          >
            {t("journals.previous")}
          </Button>
          <Text size="sm" c="dimmed">
            {t("journals.page", { page: cursors.length + 1 })}
          </Text>
          <Button
            variant="subtle"
            size="xs"
            disabled={!journals.data?.next_cursor || journals.isPlaceholderData}
            onClick={() => {
              const next = journals.data?.next_cursor;
              if (next) setPaging({ filters: key, cursors: [...cursors, next] });
            }}
          >
            {t("journals.next")}
          </Button>
        </Group>
      </Stack>
    </>
  );
}
