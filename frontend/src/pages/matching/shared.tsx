// Transaction Matching (Stage 15c): what the module's pages share, a run's status and the columns of a list of runs.

import { Badge, Button, Text } from "@mantine/core";
import { Link } from "react-router";

import type { ConfigVersionSummary, MatchingRun } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { PersonName } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import type { Crumb, TableColumn } from "../../ui/page";
import { editPath, kindOf, mayAuthor, nextPath } from "../admin/kinds";

export const MATCHING: Crumb = { label: t("nav.module.matching") };

/** Edit the draft in progress in its builder, or start the next version from the latest one, where the caller may
 * author it. A version in review is the reviewers' until they move it. */
export function VersionActions({ resource, configId, latest }: {
  resource: "match-sets" | "data-sources";
  configId: string;
  latest: ConfigVersionSummary | undefined;
}) {
  const workspace = useWorkspace();
  const kind = kindOf(resource);
  if (kind === undefined || latest === undefined || !mayAuthor(workspace.can, kind, latest.entity_ids)) return null;
  if (latest.status === "draft") {
    return (
      <Button variant="default" component={Link} to={editPath(kind, configId, latest.version)}>
        {t("matching.builder.editDraft", { version: latest.version })}
      </Button>
    );
  }
  if (latest.status === "active" || latest.status === "retired") {
    return (
      <Button variant="default" component={Link} to={nextPath(kind, configId, latest.version)}>
        {t("config.nextVersion")}
      </Button>
    );
  }
  return null;
}

const COLOUR: Record<MatchingRun["status"], string> = {
  running: "blue",
  succeeded: "teal",
  refused: "orange",
  failed: "red",
};

export function RunStatus({ status }: { status: MatchingRun["status"] }) {
  return (
    <Badge color={COLOUR[status]} variant="light" radius="sm" tt="none">
      {t(`matching.run.${status}`)}
    </Badge>
  );
}

const count = (value: number | null | undefined) => (value === null || value === undefined ? "–" : String(value));

/** The columns of a list of runs; ``withSet`` adds the match set, for a list of every match set's runs. */
export function runColumns(withSet: boolean): TableColumn<MatchingRun>[] {
  return [
    ...(withSet
      ? [
          {
            key: "set",
            header: t("matching.col.matchSet"),
            cell: (run: MatchingRun) => t("matching.run.setVersion", { set: run.match_set_id, version: run.match_set_version }),
          },
        ]
      : []),
    { key: "status", header: t("matching.col.status"), cell: (run) => <RunStatus status={run.status} /> },
    { key: "asked", header: t("matching.col.asked"), cell: (run) => formatDateTime(run.requested_at) },
    { key: "by", header: t("matching.col.by"), cell: (run) => <PersonName id={run.requested_by} /> },
    { key: "items", header: t("matching.col.items"), cell: (run) => count(run.items), numeric: true },
    { key: "matched", header: t("matching.col.matched"), cell: (run) => count(run.matched), numeric: true },
    { key: "suggested", header: t("matching.col.suggested"), cell: (run) => count(run.suggested), numeric: true },
    { key: "open", header: t("matching.col.open"), cell: (run) => count(run.open), numeric: true },
    {
      key: "reason",
      header: t("matching.col.reason"),
      cell: (run) =>
        run.reason ? (
          <Text size="sm" className="prewrap">
            {run.reason}
          </Text>
        ) : (
          ""
        ),
    },
  ];
}
