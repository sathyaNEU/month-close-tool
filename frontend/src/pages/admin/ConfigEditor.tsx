// A configuration's draft (Stage 9c; Closewise's design since Stage 14): a new configuration, the next version from an
// existing one, or a draft being edited. The specification is JSON in the shape of its kind's model; the server checks
// it on save and its problems are listed by path. Saving never activates anything: the draft still goes through
// maker-checker. (Stage 15 on builds each kind on screen, starting with matching.)

import { Alert, Button, Group, List, Paper, Stack, Textarea, TextInput } from "@mantine/core";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";

import { newId } from "../../api/ids";
import { parseJson, stringifyJson } from "../../api/json";
import { isApiError } from "../../api/problem";
import { useConfigChanges, useConfigVersion } from "../../api/queries";
import type { ConfigVersion } from "../../api/types";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import type { Crumb } from "../../ui/page";
import { ProfilesBuilder } from "../close/ProfilesBuilder";
import { DefinitionBuilder } from "../journaling/DefinitionBuilder";
import { EventTypeBuilder } from "../journaling/EventTypeBuilder";
import { MappingBuilder } from "../journaling/MappingBuilder";
import { RuleBuilder } from "../journals/RuleBuilder";
import { TemplateBuilder } from "../journals/TemplateBuilder";
import { kindOf, type Kind } from "./kinds";
import { MatrixBuilder } from "./MatrixBuilder";

const today = (): string => new Date().toISOString().slice(0, 10);
const crumbs = (kind?: Kind): Crumb[] => [
  { label: t("nav.admin") },
  { label: t("configs.title"), to: kind === undefined ? "/admin/configurations" : `/admin/configurations?kind=${kind.resource}` },
];

export function NewConfiguration() {
  const { resource = "" } = useParams();
  const kind = kindOf(resource);
  if (kind === undefined) return <PageHeader title={t("configs.title")} subtitle={t("configs.unknownKind")} crumbs={crumbs()} />;
  return <Editor kind={kind} configId={undefined} start={{ spec: {}, effective_from: today() }} />;
}

export function NextConfigVersion() {
  const { resource = "", configId = "" } = useParams();
  const [params] = useSearchParams();
  const kind = kindOf(resource);
  const from = useConfigVersion(resource, configId, Number(params.get("from") ?? 0));
  if (kind === undefined) return <PageHeader title={t("configs.title")} subtitle={t("configs.unknownKind")} crumbs={crumbs()} />;
  if (from.isPending) return <Loading />;
  if (from.isError) return <ProblemNotice error={from.error} onRetry={() => void from.refetch()} />;
  return <Editor kind={kind} configId={configId} start={{ spec: from.data.spec, effective_from: today() }} />;
}

export function EditConfigVersion() {
  const { resource = "", configId = "" } = useParams();
  const [params] = useSearchParams();
  const kind = kindOf(resource);
  const editing = useConfigVersion(resource, configId, Number(params.get("version") ?? 0));
  if (kind === undefined) return <PageHeader title={t("configs.title")} subtitle={t("configs.unknownKind")} crumbs={crumbs()} />;
  if (editing.isPending) return <Loading />;
  if (editing.isError) return <ProblemNotice error={editing.error} onRetry={() => void editing.refetch()} />;
  const v = editing.data;
  return <Editor kind={kind} configId={configId} editing={v} start={{ spec: v.spec, effective_from: v.effective_from }} />;
}

/** Stage 16a: the kinds with a builder of their own get it, with the JSON beside it; the others the JSON alone. Stage
 * 16e adds the journaling definitions'. */
function Editor(props: { kind: Kind; configId: string | undefined; editing?: ConfigVersion; start: { spec: unknown; effective_from: string } }) {
  const { kind, configId, editing, start } = props;
  const common = {
    start: start.spec,
    effective: start.effective_from,
    configId,
    crumbs: crumbs(kind),
    ...(editing === undefined ? {} : { editing }),
  };
  if (kind.resource === "journal-templates") return <TemplateBuilder {...common} />;
  if (kind.resource === "approval-matrices") return <MatrixBuilder {...common} />;
  if (kind.resource === "journal-rules") return <RuleBuilder {...common} />; // Stage 16b-3
  if (kind.resource === "event-types") return <EventTypeBuilder {...common} />; // Stage 16e-2
  if (kind.resource === "account-mappings") return <MappingBuilder {...common} />;
  if (kind.resource === "auto-journal-definitions") return <DefinitionBuilder {...common} />; // Stage 16e-3
  if (kind.resource === "reconciliation-profiles") return <ProfilesBuilder {...common} />; // Stage 17d-2
  return <SpecEditor {...props} />;
}

function SpecEditor({ kind, configId, editing, start }: {
  kind: Kind;
  configId: string | undefined;
  editing?: ConfigVersion;
  start: { spec: unknown; effective_from: string };
}) {
  const navigate = useNavigate();
  const { save } = useConfigChanges(kind.resource);
  const [text, setText] = useState(() => stringifyJson(start.spec, 2));
  const [effective, setEffective] = useState(start.effective_from);
  const [unreadable, setUnreadable] = useState<string | null>(null);
  const [key] = useState(newId); // one key for this draft: saving again can't make a second one
  const title =
    editing !== undefined
      ? t("editor.config.edit", { id: editing.config_id, version: editing.version })
      : configId !== undefined
        ? t("editor.config.next", { id: configId })
        : t("editor.config.new", { kind: t(kind.label) });
  const issues = isApiError(save.error) && save.error.status === 422 ? (save.error.problem.issues ?? []) : [];
  const submit = () => {
    let spec: unknown;
    try {
      spec = parseJson(text); // amounts (*_minor) read exactly, as the server will
    } catch (error) {
      setUnreadable(String(error));
      return;
    }
    setUnreadable(null);
    const body = { effective_from: effective, spec };
    save.mutate(editing !== undefined ? { body, editing } : { body, configId, key }, {
      onSuccess: (saved) => {
        void navigate(
          `/admin/configurations/${kind.resource}/${encodeURIComponent(saved.config_id)}?version=${String(saved.version)}`,
        );
      },
    });
  };
  return (
    <>
      <PageHeader title={title} subtitle={t("editor.config.intro")} crumbs={crumbs(kind)} />
      <Paper withBorder radius="md" p="lg" shadow="xs">
        <Stack gap="md">
          <TextInput
            id="config-effective"
            type="date"
            label={t("editor.config.effective")}
            description={t("editor.config.effectiveHelp")}
            w={260}
            value={effective}
            onChange={(event) => {
              setEffective(event.currentTarget.value);
            }}
          />
          <Textarea
            id="config-spec"
            label={t("editor.config.spec")}
            description={t("editor.config.specHelp")}
            autosize
            minRows={16}
            maxRows={40}
            styles={{ input: { fontFamily: "var(--mantine-font-family-monospace)", fontSize: 13 } }}
            value={text}
            error={unreadable ?? undefined}
            onChange={(event) => {
              setText(event.currentTarget.value);
            }}
          />
          {issues.length > 0 && (
            <Alert color="red" variant="light" title={t("editor.config.issues", { count: issues.length })}>
              <Stack gap={6}>
                {t("editor.config.issuesHelp")}
                <List size="sm" spacing={4}>
                  {issues.map((issue, i) => (
                    <List.Item key={`${issue.path}-${String(i)}`}>
                      <code className="column-name">{issue.path || "/"}</code> {issue.message}
                    </List.Item>
                  ))}
                </List>
              </Stack>
            </Alert>
          )}
          {save.isError && issues.length === 0 && <ProblemNotice error={save.error} />}
          <Group gap="sm">
            <Button loading={save.isPending} onClick={submit}>
              {t("editor.config.save")}
            </Button>
            <Button
              variant="subtle"
              color="gray"
              onClick={() => {
                void navigate(-1);
              }}
            >
              {t("editor.config.cancel")}
            </Button>
          </Group>
        </Stack>
      </Paper>
    </>
  );
}
