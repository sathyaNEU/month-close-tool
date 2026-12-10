// Exceptions (Stage 15b-3): the items match sets left open past their threshold in the working entity, the caller's
// own first, then every one, the oldest item first, each with its owner, status and resolution.

import { Stack, Title } from "@mantine/core";

import { useWorkspace } from "../../app/workspace";
import { PageHeader } from "../../components/common";
import { t } from "../../i18n/i18n";
import { Exceptions } from "./review";
import { MATCHING } from "./shared";

export function ExceptionsPage() {
  const workspace = useWorkspace();
  const entity = workspace.entity;
  const crumbs = [MATCHING, { label: t("nav.matchingExceptions") }];
  const title = t("matching.exception.title");
  if (entity === undefined) return <PageHeader title={title} subtitle={t("context.pickEntity")} crumbs={crumbs} />;
  if (!workspace.can("matching.read", entity)) {
    return <PageHeader title={title} subtitle={t("matching.runs.notAllowed")} crumbs={crumbs} />;
  }
  return (
    <>
      <PageHeader title={title} subtitle={t("matching.exception.intro", { entity })} crumbs={crumbs} />
      <Stack gap="xl">
        {workspace.can("matching.command", entity) && (
          <Stack gap="sm">
            <Title order={2} size="h4">
              {t("matching.exception.mine")}
            </Title>
            <Exceptions entity={entity} mine />
          </Stack>
        )}
        <Stack gap="sm">
          <Title order={2} size="h4">
            {t("matching.exception.everyone", { entity })}
          </Title>
          <Exceptions entity={entity} />
        </Stack>
      </Stack>
    </>
  );
}
