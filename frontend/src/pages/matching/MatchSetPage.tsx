// A match set (Stage 15c): the version that runs, read as people say it (its sources and their scopes, its pass rules
// in order with each condition in words, its timing rules, owners and schedule), and its runs in the working entity,
// with Run now for a match preparer or controller of the entity.

import { Alert, Anchor, Badge, Button, Group, List, Paper, Stack, Text, Title } from "@mantine/core";
import { Link, useParams } from "react-router";

import { useConfigVersion, useConfigVersions, useMatchingRuns, useStartMatchingRun } from "../../api/queries";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { type MessageKey, t } from "../../i18n/i18n";
import { printExpr } from "../../matching/expr";
import { asMatchSet, DEFAULT_MANUAL, type MatchSetSpec, type PassRule } from "../../matching/spec";
import { conditionInWords, ruleInWords, timingInWords } from "../../matching/words";
import { Play } from "../../ui/icons";
import { Empty, Facts, Panel, RecordTable } from "../../ui/page";
import { ConfigStatusTag } from "../admin/ConfigurationsPage";
import { Results } from "./results";
import { MATCHING, runColumns, VersionActions } from "./shared";

function Rule({ rule, position }: { rule: PassRule; position: number }) {
  return (
    <Paper withBorder radius="md" p="md">
      <Stack gap="xs">
        <Group justify="space-between" wrap="nowrap">
          <Title order={3} size="h5">
            {t("matching.set.ruleTitle", { position, name: rule.name })}
          </Title>
          <Badge color={rule.outcome === "auto" ? "teal" : "blue"} variant="light" radius="sm" tt="none">
            {t(rule.outcome === "auto" ? "matching.outcome.auto" : "matching.outcome.suggested")}
          </Badge>
        </Group>
        <Text size="sm">{ruleInWords(rule)}</Text>
        <List size="sm" spacing={4}>
          {rule.conditions.map((condition, i) => (
            <List.Item key={i}>{conditionInWords(condition)}</List.Item>
          ))}
        </List>
        {rule.group_by.length > 0 && (
          <Text size="sm" c="dimmed">
            {t("matching.set.groupBy", { keys: rule.group_by.map(printExpr).join(", ") })}
          </Text>
        )}
        <Text size="xs" c="dimmed">
          {t("matching.set.ambiguity", { ambiguity: t(`matching.ambiguity.${rule.ambiguity as "unique_only"}`) })}
        </Text>
      </Stack>
    </Paper>
  );
}

function Definition({ spec }: { spec: MatchSetSpec }) {
  return (
    <Stack gap="lg">
      <Panel title={t("matching.set.sources")}>
        <Facts
          items={spec.sources.map((binding) => ({
            key: binding.role,
            label: t("matching.set.role", { role: binding.role }),
            value: (
              <Stack gap={0}>
                <Anchor component={Link} to={`/matching/data-sources/${binding.source_id}`} className="column-name">
                  {binding.source_id}
                </Anchor>
                <Text size="sm" c="dimmed">
                  {binding.scope ? t("matching.set.scope", { scope: printExpr(binding.scope) }) : t("matching.set.everything")}
                </Text>
              </Stack>
            ),
          }))}
        />
      </Panel>
      <Panel title={t("matching.set.rules")}>
        <Stack gap="sm">
          {spec.pass_rules.map((rule, i) => (
            <Rule key={rule.rule_id} rule={rule} position={i + 1} />
          ))}
        </Stack>
      </Panel>
      {spec.timing_rules.length > 0 && (
        <Panel title={t("matching.set.timing")}>
          <List size="sm" spacing={4}>
            {spec.timing_rules.map((rule) => (
              <List.Item key={rule.rule_id}>{timingInWords(rule)}</List.Item>
            ))}
          </List>
        </Panel>
      )}
      <Panel title={t("matching.set.governance")}>
        <Facts
          items={[
            { label: t("matching.set.entities"), value: spec.entity_ids.join(", ") },
            { label: t("matching.set.preparer"), value: spec.owners.preparer },
            { label: t("matching.set.reviewer"), value: spec.owners.reviewer },
            {
              label: t("matching.set.reasons"),
              value:
                (spec.reason_codes ?? []).length === 0
                  ? t("matching.set.noReasons")
                  : (spec.reason_codes ?? []).map((r) => `${r.label} (${r.code})`).join(", "),
            },
            {
              label: t("matching.set.exceptions"),
              value:
                spec.exception_after_days === undefined || spec.exception_after_days === null
                  ? t("matching.set.noExceptions")
                  : t("matching.set.exceptionsAfter", { days: spec.exception_after_days }),
            },
            {
              label: t("matching.set.workspaceColumns"),
              value:
                (spec.workspace_columns ?? []).length === 0
                  ? t("matching.set.defaultColumns")
                  : (spec.workspace_columns ?? [])
                      .map((c) => `${c.role}: ${c.fields.map((f) => t(`matching.field.${f}` as MessageKey)).join(", ")}`)
                      .join("; "),
            },
            {
              label: t("matching.builder.byHand"),
              value: t("matching.set.byHand", {
                limit: String((spec.manual_match ?? DEFAULT_MANUAL).max_difference_minor),
                who: t(`matching.builder.secondPerson.${(spec.manual_match ?? DEFAULT_MANUAL).second_person}`),
              }),
            },
            {
              label: t("matching.set.schedule"),
              value:
                spec.schedule.mode === "daily"
                  ? t("matching.schedule.daily", { at: spec.schedule.at_utc ?? "" })
                  : t("matching.schedule.manual"),
            },
          ]}
        />
      </Panel>
    </Stack>
  );
}

function Runs({ matchSetId, spec, entity }: { matchSetId: string; spec: MatchSetSpec; entity: string }) {
  const workspace = useWorkspace();
  const runs = useMatchingRuns(entity, matchSetId);
  const start = useStartMatchingRun(entity);
  const covered = spec.entity_ids.includes(entity);
  const busy = runs.data?.items.some((run) => run.status === "running") ?? false;
  const mayRun = workspace.can("matching.run", entity);
  return (
    <Panel
      title={t("matching.set.runs", { entity })}
      action={
        mayRun &&
        covered && (
          <Button
            leftSection={<Play size={16} />}
            loading={start.isPending}
            disabled={busy}
            onClick={() => {
              start.mutate(matchSetId);
            }}
          >
            {t("matching.set.runNow")}
          </Button>
        )
      }
    >
      <Stack gap="sm">
        {!covered && <Text size="sm">{t("matching.set.notCovered", { entity })}</Text>}
        {start.isError && <ProblemNotice error={start.error} />}
        {!workspace.can("matching.read", entity) ? (
          <Empty>{t("matching.runs.notAllowed")}</Empty>
        ) : runs.isPending ? (
          <Loading />
        ) : runs.isError ? (
          <ProblemNotice error={runs.error} />
        ) : runs.data.items.length === 0 ? (
          <Empty>{t("matching.runs.empty")}</Empty>
        ) : (
          <RecordTable
            label={t("matching.set.runs", { entity })}
            rows={runs.data.items}
            rowKey={(run) => run.run_id}
            columns={runColumns(false)}
          />
        )}
      </Stack>
    </Panel>
  );
}

export function MatchSetPage() {
  const { configId = "" } = useParams();
  const workspace = useWorkspace();
  const versions = useConfigVersions("match-sets", configId);
  const items = versions.data?.items ?? [];
  const active = items.find((v) => v.status === "active");
  const shown = active ?? items.at(-1);
  const version = useConfigVersion("match-sets", configId, shown?.version);
  const crumbs = [MATCHING, { label: t("nav.matchSets"), to: "/matching/sets" }, { label: configId }];
  if (versions.isPending || (shown !== undefined && version.isPending)) return <Loading />;
  if (versions.isError) return <ProblemNotice error={versions.error} />;
  if (version.isError) return <ProblemNotice error={version.error} />;
  if (shown === undefined || version.data === undefined) {
    return <PageHeader title={configId} subtitle={t("matching.set.missing")} crumbs={crumbs} />;
  }
  const spec = asMatchSet(version.data.spec);
  const latest = items.at(-1);
  return (
    <>
      <PageHeader
        title={spec.name}
        subtitle={t("matching.set.subtitle", { id: configId, version: shown.version, kind: spec.kind })}
        crumbs={crumbs}
        status={<ConfigStatusTag status={shown.status} />}
        actions={
          <>
            {active !== undefined && workspace.entity !== undefined && workspace.can("matching.read", workspace.entity) && (
              <Button component={Link} to={`/matching/sets/${configId}/workspace`}>
                {t("matching.set.workspace")}
              </Button>
            )}
            <VersionActions resource="match-sets" configId={configId} latest={latest} />
            {workspace.can("config.read") && (
              <Button variant="default" component={Link} to={`/admin/configurations/match-sets/${configId}`}>
                {t("matching.set.versions")}
              </Button>
            )}
          </>
        }
      />
      <Stack gap="lg">
        {active === undefined && <Alert color="blue">{t("matching.set.notActive")}</Alert>}
        {latest !== undefined && latest.version !== shown.version && (
          <Alert color="blue">{t("matching.set.inProgress", { version: latest.version, status: t(`config.status.${latest.status}`) })}</Alert>
        )}
        {workspace.entity !== undefined && active !== undefined && (
          <Runs matchSetId={configId} spec={spec} entity={workspace.entity} />
        )}
        {workspace.entity !== undefined && workspace.can("matching.read", workspace.entity) && (
          <Results matchSetId={configId} entity={workspace.entity} limits={spec.manual_match} />
        )}
        <Definition spec={spec} />
      </Stack>
    </>
  );
}
