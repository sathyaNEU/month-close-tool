// The match set library (Stage 15c): every match set the person may see, what it reconciles and how, and how its last
// run in the working entity went. A match set opens on its own page, with its rules in words and its runs.

import { Anchor, Button, Group, Paper, Stack, Text } from "@mantine/core";
import { Link, useNavigate } from "react-router";

import { useMatchSetLibrary } from "../../api/queries";
import type { MatchSetCard } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Add } from "../../ui/icons";
import { Empty, RecordTable } from "../../ui/page";
import { ConfigStatusTag } from "../admin/ConfigurationsPage";
import { MATCHING, RunStatus } from "./shared";

export function MatchSetsPage() {
  const workspace = useWorkspace();
  const navigate = useNavigate();
  const library = useMatchSetLibrary();
  const crumbs = [MATCHING, { label: t("nav.matchSets") }];
  if (!workspace.can("config.read")) {
    return <PageHeader title={t("matching.sets.title")} subtitle={t("configs.notAllowed")} crumbs={crumbs} />;
  }
  const entity = workspace.entity;
  return (
    <>
      <PageHeader
        title={t("matching.sets.title")}
        subtitle={t("matching.sets.intro")}
        crumbs={crumbs}
        actions={
          workspace.can("config.author") && (
            <Button
              leftSection={<Add size={16} />}
              onClick={() => {
                void navigate("/matching/sets/new");
              }}
            >
              {t("matching.sets.new")}
            </Button>
          )
        }
      />
      {library.isPending ? (
        <Loading />
      ) : library.isError ? (
        <ProblemNotice error={library.error} />
      ) : library.data.items.length === 0 ? (
        <Empty>{t("matching.sets.empty")}</Empty>
      ) : (
        <Paper withBorder radius="md">
          <RecordTable<MatchSetCard>
            label={t("matching.sets.title")}
            rows={library.data.items}
            rowKey={(card) => card.match_set_id}
            columns={[
              {
                key: "name",
                header: t("matching.col.name"),
                cell: (card) => (
                  <Stack gap={0}>
                    <Anchor component={Link} to={`/matching/sets/${card.match_set_id}`} fw={600}>
                      {card.name}
                    </Anchor>
                    <Text size="xs" c="dimmed" className="column-name">
                      {card.match_set_id}
                    </Text>
                  </Stack>
                ),
              },
              { key: "entities", header: t("matching.col.entities"), cell: (card) => card.entity_ids.join(", ") },
              {
                key: "sources",
                header: t("matching.col.sources"),
                cell: (card) => (
                  <Stack gap={0}>
                    {card.sources.map((source) => (
                      <Text key={source} size="sm" className="column-name">
                        {source}
                      </Text>
                    ))}
                  </Stack>
                ),
              },
              {
                key: "rules",
                header: t("matching.col.rules"),
                cell: (card) =>
                  t(card.pass_rules === 1 ? "matching.sets.rule" : "matching.sets.rules", {
                    rules: card.pass_rules,
                    automatic: card.automatic_rules,
                  }),
              },
              {
                key: "version",
                header: t("matching.col.version"),
                cell: (card) => (
                  <Group gap="xs" wrap="nowrap">
                    <ConfigStatusTag status={card.latest_status} />
                    <Text size="sm">{t("matching.sets.version", { version: card.latest_version })}</Text>
                  </Group>
                ),
              },
              {
                key: "last",
                header: t("matching.sets.lastRun", { entity: entity ?? "–" }),
                cell: (card) => {
                  const run = card.last_runs.find((r) => r.entity_id === entity);
                  if (run === undefined) return <Text size="sm" c="dimmed">{t("matching.sets.never")}</Text>;
                  return (
                    <Stack gap={2}>
                      <RunStatus status={run.status} />
                      <Text size="xs" c="dimmed">
                        {formatDateTime(run.requested_at)}
                      </Text>
                    </Stack>
                  );
                },
              },
            ]}
          />
        </Paper>
      )}
    </>
  );
}
