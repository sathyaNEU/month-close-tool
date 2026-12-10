// A definition in words (Stage 16e-3, ADR-0044): the period each journal it writes books in, for every source of every
// event type it covers, and its lines; in its builder, and on its configuration page beside the JSON.

import { Badge, List, Stack, Text } from "@mantine/core";

import { useJournalingCatalog, useJournalingSetup } from "../../api/queries";
import type { JournalingCatalog, JournalingSetup } from "../../api/types";
import { Loading, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import { asDefinition, type DefinitionSpec } from "../../journals/journalingSpecs";
import { lineWords, periodRuleWords, periodSources, periodSourceWords } from "../../journals/journalingWords";
import { Panel } from "../../ui/page";

/** A version's specification, in words, with the catalog and the live configuration it is read against. */
export function DefinitionInWords({ spec }: { spec: unknown }) {
  const catalog = useJournalingCatalog();
  const setup = useJournalingSetup();
  if (catalog.isPending || setup.isPending) return <Loading />;
  if (catalog.isError) return <ProblemNotice error={catalog.error} onRetry={() => void catalog.refetch()} />;
  if (setup.isError) return <ProblemNotice error={setup.error} onRetry={() => void setup.refetch()} />;
  return <InWords spec={asDefinition(spec)} setup={setup.data} catalog={catalog.data} />;
}

/** A definition's period and lines in words: in its builder, and on its configuration page. */
export function InWords({ spec, setup, catalog }: { spec: DefinitionSpec; setup: JournalingSetup; catalog: JournalingCatalog }) {
  const { sources, missing } = periodSources(spec, setup);
  return (
    <Panel title={t("definitionBuilder.inWords")}>
      <Stack gap="sm">
        <Text size="sm" fw={600}>
          {t("definitionBuilder.period")}
        </Text>
        {sources.length === 0 && missing.length === 0 ? (
          <Text size="sm" c="dimmed">
            {t("definitionBuilder.noEventTypes")}
          </Text>
        ) : (
          <List size="sm" spacing={4}>
            {sources.map((s) => (
              <List.Item key={`${s.eventType}-${s.sourceId}`}>{periodSourceWords(s)}</List.Item>
            ))}
            {missing.map((code) => (
              <List.Item key={code}>
                <Badge color="orange" variant="light" size="sm" mr={6}>
                  {code}
                </Badge>
                {t("definitionBuilder.notLive")}
              </List.Item>
            ))}
          </List>
        )}
        <Text size="sm">{periodRuleWords(catalog.stopped_statuses)}</Text>
        <Text size="sm" fw={600}>
          {t("definitionBuilder.lines")}
        </Text>
        <List size="sm" spacing={4}>
          {spec.lines.map((line, i) => (
            <List.Item key={`${line.line_id}-${String(i)}`}>
              <Text span size="sm" className="column-name">
                {line.line_id}
              </Text>
              {": "}
              {lineWords(line, setup.chart)}
            </List.Item>
          ))}
        </List>
      </Stack>
    </Panel>
  );
}
