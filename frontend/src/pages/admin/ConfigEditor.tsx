// A configuration's draft (Stage 9c): a new configuration, the next version from an existing one, or a draft being
// edited. The specification is JSON in the shape of its kind's model; the server checks it on save and its problems
// are listed by path. Saving never activates anything: the draft still goes through maker-checker.

import { Breadcrumb, BreadcrumbItem, Button, InlineNotification, TextArea, TextInput } from "@carbon/react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { newId } from "../../api/ids";
import { parseJson, stringifyJson } from "../../api/json";
import { isApiError } from "../../api/problem";
import { useConfigChanges, useConfigVersion } from "../../api/queries";
import type { ConfigVersion } from "../../api/types";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import { kindOf, type Kind } from "./kinds";

const today = (): string => new Date().toISOString().slice(0, 10);

export function NewConfiguration() {
  const { resource = "" } = useParams();
  const kind = kindOf(resource);
  if (kind === undefined) return <PageHeader title={t("configs.title")} subtitle={t("configs.unknownKind")} />;
  return <SpecEditor kind={kind} configId={undefined} start={{ spec: {}, effective_from: today() }} />;
}

export function NextConfigVersion() {
  const { resource = "", configId = "" } = useParams();
  const [params] = useSearchParams();
  const kind = kindOf(resource);
  const from = useConfigVersion(resource, configId, Number(params.get("from") ?? 0));
  if (kind === undefined) return <PageHeader title={t("configs.title")} subtitle={t("configs.unknownKind")} />;
  if (from.isPending) return <Loading />;
  if (from.isError) return <ProblemNotice error={from.error} onRetry={() => void from.refetch()} />;
  return <SpecEditor kind={kind} configId={configId} start={{ spec: from.data.spec, effective_from: today() }} />;
}

export function EditConfigVersion() {
  const { resource = "", configId = "" } = useParams();
  const [params] = useSearchParams();
  const kind = kindOf(resource);
  const editing = useConfigVersion(resource, configId, Number(params.get("version") ?? 0));
  if (kind === undefined) return <PageHeader title={t("configs.title")} subtitle={t("configs.unknownKind")} />;
  if (editing.isPending) return <Loading />;
  if (editing.isError) return <ProblemNotice error={editing.error} onRetry={() => void editing.refetch()} />;
  const v = editing.data;
  return (
    <SpecEditor
      kind={kind}
      configId={configId}
      editing={v}
      start={{ spec: v.spec, effective_from: v.effective_from }}
    />
  );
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
      <PageHeader title={title} subtitle={t("editor.config.intro")}>
        <Breadcrumb noTrailingSlash>
          <BreadcrumbItem>
            <Link to={`/admin/configurations?kind=${kind.resource}`}>{t("configs.title")}</Link>
          </BreadcrumbItem>
        </Breadcrumb>
      </PageHeader>
      <div className="config-editor">
        <TextInput
          id="config-effective"
          type="date"
          labelText={t("editor.config.effective")}
          helperText={t("editor.config.effectiveHelp")}
          value={effective}
          onChange={(e) => {
            setEffective(e.target.value);
          }}
        />
        <TextArea
          id="config-spec"
          className="spec-input"
          labelText={t("editor.config.spec")}
          helperText={t("editor.config.specHelp")}
          rows={24}
          value={text}
          invalid={unreadable !== null}
          invalidText={unreadable ?? ""}
          onChange={(e) => {
            setText(e.target.value);
          }}
        />
        {issues.length > 0 && (
          <InlineNotification
            kind="error"
            title={t("editor.config.issues", { count: issues.length })}
            subtitle={t("editor.config.issuesHelp")}
            hideCloseButton
            lowContrast
          />
        )}
        {issues.length > 0 && (
          <ul className="plain-list config-issues">
            {issues.map((issue, i) => (
              <li key={`${issue.path}-${String(i)}`}>
                <code className="column-name">{issue.path || "/"}</code> {issue.message}
              </li>
            ))}
          </ul>
        )}
        {save.isError && issues.length === 0 && <ProblemNotice error={save.error} />}
        <div className="form-actions">
          <Button disabled={save.isPending} onClick={submit}>
            {save.isPending ? t("editor.config.saving") : t("editor.config.save")}
          </Button>
          <Button
            kind="ghost"
            onClick={() => {
              void navigate(-1);
            }}
          >
            {t("editor.config.cancel")}
          </Button>
        </div>
      </div>
    </>
  );
}
