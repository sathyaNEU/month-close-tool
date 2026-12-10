// What the journaling definitions' builders share (Stage 16e, ADR-0044): their props as the configuration editor gives
// them, a problem in words beside its field, and saving a draft.

import { useNavigate } from "react-router";

import { useConfigChanges } from "../../api/queries";
import type { ConfigVersion } from "../../api/types";
import { t, type MessageKey } from "../../i18n/i18n";
import { problemAt, type Problem } from "../../journals/journalingSpecs";
import type { Crumb } from "../../ui/page";

export const MONO = { input: { fontFamily: "var(--mantine-font-family-monospace)" } };

/** What the configuration editor gives each builder: where it starts from, and which version it drafts. */
export interface BuilderProps {
  start: unknown;
  effective: string;
  configId: string | undefined;
  editing?: ConfigVersion;
  crumbs: Crumb[];
}

/** The problem at ``path`` in words, for the field that shows it. */
export function said(problems: readonly Problem[], path: string): string | undefined {
  const key = problemAt(problems, path);
  return key === undefined ? undefined : t(`journaling.problem.${key}` as MessageKey);
}

/** The first problem at or under ``path`` in words, for a field that holds a list. */
export function saidUnder(problems: readonly Problem[], path: string): string | undefined {
  const found = problems.find((p) => p.path === path || p.path.startsWith(`${path}/`));
  return found === undefined ? undefined : t(`journaling.problem.${found.key}` as MessageKey);
}

/** The builder's title: a new configuration, the next version of one, or a draft being edited. */
export function builderTitle(props: BuilderProps, newTitle: MessageKey): string {
  if (props.editing !== undefined) return t("editor.config.edit", { id: props.editing.config_id, version: props.editing.version });
  return props.configId !== undefined ? t("editor.config.next", { id: props.configId }) : t(newTitle);
}

/** Saving the draft: a new version, or the draft being edited; then the configuration's page. */
export function useSaveDraft(resource: string, props: BuilderProps, key: string) {
  const navigate = useNavigate();
  const { save } = useConfigChanges(resource);
  const run = (effective: string, spec: unknown) => {
    const change = { body: { effective_from: effective, spec } };
    save.mutate(props.editing !== undefined ? { ...change, editing: props.editing } : { ...change, configId: props.configId, key }, {
      onSuccess: (saved) => {
        void navigate(`/admin/configurations/${resource}/${encodeURIComponent(saved.config_id)}?version=${String(saved.version)}`);
      },
    });
  };
  return { save, run };
}
