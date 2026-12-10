// One configuration (Stage 9c; Closewise's design since Stage 14): its versions, and a chosen version's specification,
// what changed against the version in force, who did what when, and the moves the caller may make on it now (the
// server's allowed actions).

import { Box, Button, Code, Group, Modal, Stack, Tabs, Text, Textarea, TextInput, Title } from "@mantine/core";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";

import type { ConfigVerb } from "../../api/endpoints";
import { stringifyJson } from "../../api/json";
import { isApiError } from "../../api/problem";
import { useConfigChanges, useConfigVersion, useConfigVersions } from "../../api/queries";
import type { ConfigAction, ConfigVersion, ConfigVersionSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Facts, Notice, Panel, RecordTable, type Crumb, type Fact } from "../../ui/page";
import { DefinitionInWords } from "../journaling/DefinitionWords";
import { ConfigStatusTag } from "./ConfigurationsPage";
import { diff, shortly } from "./diff";
import { editPath, kindOf, mayAuthor, nextPath, type Kind } from "./kinds";

const crumbs = (resource: string): Crumb[] => [
  { label: t("nav.admin") },
  { label: t("configs.title"), to: `/admin/configurations?kind=${resource}` },
];

export function ConfigurationPage() {
  const { resource = "", configId = "" } = useParams();
  const kind = kindOf(resource);
  const versions = useConfigVersions(resource, configId);
  const [params, setParams] = useSearchParams();
  if (kind === undefined) return <PageHeader title={t("configs.title")} subtitle={t("configs.unknownKind")} crumbs={crumbs(resource)} />;
  if (versions.isPending) return <Loading />;
  if (versions.isError) return <ProblemNotice error={versions.error} onRetry={() => void versions.refetch()} />;
  const all = versions.data.items;
  const latest = all.at(-1);
  const chosen = Number(params.get("version") ?? latest?.version ?? 0);
  const active = all.find((v) => v.status === "active");
  return (
    <>
      <PageHeader
        title={t("config.title", { kind: t(kind.label), id: configId })}
        subtitle={t("config.intro")}
        crumbs={crumbs(resource)}
        actions={latest !== undefined && <NextVersion kind={kind} configId={configId} latest={latest} />}
      />
      <Stack gap="lg">
        <Chosen key={chosen} kind={kind} configId={configId} version={chosen} active={active} all={all} />
        <Versions
          all={all}
          chosen={chosen}
          onChoose={(v) => {
            setParams({ version: String(v) }, { replace: true });
          }}
        />
      </Stack>
    </>
  );
}

function Versions({ all, chosen, onChoose }: { all: ConfigVersionSummary[]; chosen: number; onChoose: (v: number) => void }) {
  return (
    <Panel title={t("config.versions")}>
      <RecordTable
        label={t("config.versions")}
        rows={[...all].reverse()}
        rowKey={(v) => String(v.version)}
        columns={[
          { key: "version", header: t("configs.col.version"), numeric: true, cell: (v) => v.version },
          { key: "status", header: t("configs.col.status"), cell: (v) => <ConfigStatusTag status={v.status} /> },
          { key: "from", header: t("configs.col.effective"), cell: (v) => formatDate(v.effective_from) },
          { key: "to", header: t("config.until"), cell: (v) => (v.effective_to === null ? "" : formatDate(v.effective_to)) },
          { key: "by", header: t("config.madeBy"), cell: (v) => <PersonName id={v.created_by} /> },
          {
            key: "show",
            header: "",
            cell: (v) =>
              v.version === chosen ? (
                <Text size="sm" c="dimmed">
                  {t("config.shown")}
                </Text>
              ) : (
                <Button
                  variant="subtle"
                  size="compact-sm"
                  onClick={() => {
                    onChoose(v.version);
                  }}
                >
                  {t("config.show", { version: v.version })}
                </Button>
              ),
          },
        ]}
      />
    </Panel>
  );
}

/** Start the next version from the latest one, when nothing is in progress and the caller may author it. */
function NextVersion({ kind, configId, latest }: { kind: Kind; configId: string; latest: ConfigVersionSummary }) {
  const workspace = useWorkspace();
  const navigate = useNavigate();
  const settled = latest.status === "active" || latest.status === "retired";
  if (!settled || !mayAuthor(workspace.can, kind, latest.entity_ids)) return null;
  return (
    <Button
      variant="default"
      onClick={() => {
        void navigate(nextPath(kind, configId, latest.version));
      }}
    >
      {t("config.nextVersion")}
    </Button>
  );
}

function Chosen({ kind, configId, version, active, all }: {
  kind: Kind;
  configId: string;
  version: number;
  active: ConfigVersionSummary | undefined;
  all: ConfigVersionSummary[];
}) {
  const shown = useConfigVersion(kind.resource, configId, version);
  const previous = all.filter((v) => v.version < version).at(-1);
  const against = active !== undefined && active.version !== version ? active : previous;
  const base = useConfigVersion(kind.resource, configId, against?.version);
  if (shown.isPending) return <Loading />;
  if (shown.isError) return <ProblemNotice error={shown.error} onRetry={() => void shown.refetch()} />;
  const v = shown.data;
  const step = (label: string, by: string | null, at: string | null): Fact[] =>
    by === null || at === null
      ? []
      : [
          {
            label,
            value: (
              <>
                <PersonName id={by} />, {formatDateTime(at)}
              </>
            ),
          },
        ];
  const facts: Fact[] = [
    {
      label: t("config.effective"),
      value: `${formatDate(v.effective_from)}${v.effective_to === null ? "" : ` – ${formatDate(v.effective_to)}`}`,
    },
    ...(v.entity_ids.length > 0 ? [{ label: t("configs.col.entities"), value: v.entity_ids.join(", ") }] : []),
    {
      label: t("config.authors"),
      value: v.authors.map((a, i) => (
        <span key={a}>
          {i > 0 && ", "}
          <PersonName id={a} />
        </span>
      )),
    },
    ...step(t("config.created"), v.created_by, v.created_at),
    ...step(t("config.submitted"), v.submitted_by, v.submitted_at),
    ...step(t("config.approved"), v.approved_by, v.approved_at),
    ...step(t("config.activated"), v.activated_by, v.activated_at),
    ...step(t("config.retired"), v.retired_by, v.retired_at),
  ];
  return (
    <Stack gap="md">
      <Group justify="space-between" align="center">
        <Group gap="sm">
          <Title order={2} fz={18} fw={650}>
            {t("config.version", { version: v.version })}
          </Title>
          <ConfigStatusTag status={v.status} />
        </Group>
      </Group>
      <Actions kind={kind} version={v} />
      <Panel>
        <Facts items={facts} />
      </Panel>
      {kind.resource === "auto-journal-definitions" && <DefinitionInWords spec={v.spec} /> /* Stage 16e-3 */}
      <Panel>
        <Tabs defaultValue="changes" keepMounted={false}>
          <Tabs.List aria-label={t("config.version", { version: v.version })} mb="md">
            <Tabs.Tab value="changes">{t("config.tab.changes")}</Tabs.Tab>
            <Tabs.Tab value="spec">{t("config.tab.spec")}</Tabs.Tab>
          </Tabs.List>
          <Tabs.Panel value="changes">
            {against === undefined ? (
              <Empty>{t("config.firstVersion")}</Empty>
            ) : base.isPending ? (
              <Loading />
            ) : base.isError ? (
              <ProblemNotice error={base.error} />
            ) : (
              <Changes before={base.data.spec} after={v.spec} against={against} />
            )}
          </Tabs.Panel>
          <Tabs.Panel value="spec">
            <Box component="section" aria-label={t("config.tab.spec")}>
              <Code block tabIndex={0} style={{ maxHeight: 560, overflow: "auto" }}>
                {stringifyJson(v.spec, 2)}
              </Code>
            </Box>
          </Tabs.Panel>
        </Tabs>
      </Panel>
    </Stack>
  );
}

function Changes({ before, after, against }: { before: unknown; after: unknown; against: ConfigVersionSummary }) {
  const changes = diff(before, after);
  const heading = t("config.changesAgainst", { version: against.version, status: t(`config.status.${against.status}`) });
  if (changes.length === 0) return <Empty>{t("config.noChanges", { version: against.version })}</Empty>;
  return (
    <Stack gap="sm">
      <Text size="sm" c="dimmed">
        {heading}
      </Text>
      <RecordTable
        label={heading}
        rows={changes}
        rowKey={(c) => c.path}
        columns={[
          { key: "path", header: t("config.col.path"), cell: (c) => <code className="column-name">{c.path}</code> },
          { key: "change", header: t("config.col.change"), cell: (c) => t(`config.change.${c.kind}`) },
          { key: "before", header: t("config.col.before"), cell: (c) => <code className="column-name">{shortly(c.before)}</code> },
          { key: "after", header: t("config.col.after"), cell: (c) => <code className="column-name">{shortly(c.after)}</code> },
        ]}
      />
    </Stack>
  );
}

/** The earliest a version can stop applying: the day after it took effect, or today if that is later. */
function dayAfter(effectiveFrom: string): string {
  const next = new Date(`${effectiveFrom}T00:00:00Z`);
  next.setUTCDate(next.getUTCDate() + 1);
  const earliest = next.toISOString().slice(0, 10);
  const today = new Date().toISOString().slice(0, 10);
  return today > earliest ? today : earliest;
}

const DONE: Record<ConfigVerb, string> = {
  submit: t("config.done.submit"),
  approve: t("config.done.approve"),
  reject: t("config.done.reject"),
  activate: t("config.done.activate"),
  retire: t("config.done.retire"),
};

function Actions({ kind, version }: { kind: Kind; version: ConfigVersion }) {
  const navigate = useNavigate();
  const { move } = useConfigChanges(kind.resource);
  const [asking, setAsking] = useState<"reject" | "retire" | null>(null);
  const [reason, setReason] = useState("");
  const [until, setUntil] = useState(() => dayAfter(version.effective_from));
  const [done, setDone] = useState<string | null>(null);
  const allowed = new Set<ConfigAction>(version.allowed_actions);
  const act = (verb: ConfigVerb, body?: object) => {
    setDone(null);
    move.mutate(body === undefined ? { version, verb } : { version, verb, body }, {
      onSuccess: () => {
        setDone(DONE[verb]);
      },
    });
  };
  const stale = isApiError(move.error) && move.error.status === 412;
  if (allowed.size === 0 && done === null && move.error === null) return null;
  const close = () => {
    setAsking(null);
  };
  return (
    <Stack gap="sm">
      <Group gap="sm">
        {allowed.has("edit") && (
          <Button
            variant="default"
            disabled={move.isPending}
            onClick={() => {
              void navigate(editPath(kind, version.config_id, version.version));
            }}
          >
            {t("config.action.edit")}
          </Button>
        )}
        {(["submit", "approve", "activate"] as const)
          .filter((verb) => allowed.has(verb))
          .map((verb) => (
            <Button
              key={verb}
              disabled={move.isPending}
              onClick={() => {
                act(verb);
              }}
            >
              {t(`config.action.${verb}`)}
            </Button>
          ))}
        {allowed.has("reject") && (
          <Button
            variant="outline"
            color="red"
            disabled={move.isPending}
            onClick={() => {
              setAsking("reject");
            }}
          >
            {t("config.action.reject")}
          </Button>
        )}
        {allowed.has("retire") && (
          <Button
            variant="subtle"
            color="red"
            disabled={move.isPending}
            onClick={() => {
              setAsking("retire");
            }}
          >
            {t("config.action.retire")}
          </Button>
        )}
      </Group>
      {done !== null && (
        <Notice
          onClose={() => {
            setDone(null);
          }}
        >
          {done}
        </Notice>
      )}
      {move.error !== null && (
        <ProblemNotice
          error={move.error}
          issues
          {...(stale
            ? {
                onRetry: () => {
                  move.reset();
                  window.location.reload();
                },
              }
            : {})}
        />
      )}
      <Modal
        opened={asking === "reject"}
        onClose={close}
        title={t("config.reject.title", { version: version.version })}
        closeButtonProps={{ "aria-label": t("app.close") }}
        size="lg"
      >
        <Stack gap="md">
          <Textarea
            id="config-reject-reason"
            label={t("journal.reject.reason")}
            description={t("config.reject.help")}
            value={reason}
            maxLength={2000}
            autosize
            minRows={3}
            data-autofocus
            onChange={(event) => {
              setReason(event.currentTarget.value);
            }}
          />
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={close}>
              {t("journal.confirm.back")}
            </Button>
            <Button
              color="red"
              disabled={reason.trim() === ""}
              onClick={() => {
                setAsking(null);
                act("reject", { reason: reason.trim() });
                setReason("");
              }}
            >
              {t("config.action.reject")}
            </Button>
          </Group>
        </Stack>
      </Modal>
      <Modal
        opened={asking === "retire"}
        onClose={close}
        title={t("config.retire.title", { version: version.version })}
        closeButtonProps={{ "aria-label": t("app.close") }}
      >
        <Stack gap="md">
          <Text size="sm">{t("config.retire.detail")}</Text>
          <TextInput
            id="config-retire-until"
            type="date"
            label={t("config.retire.until")}
            description={t("config.retire.untilHelp", { from: formatDate(version.effective_from) })}
            value={until}
            error={until <= version.effective_from ? t("config.retire.untilAfter", { from: formatDate(version.effective_from) }) : undefined}
            onChange={(event) => {
              setUntil(event.currentTarget.value);
            }}
          />
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={close}>
              {t("journal.confirm.back")}
            </Button>
            <Button
              color="red"
              disabled={until <= version.effective_from}
              onClick={() => {
                setAsking(null);
                act("retire", { effective_to: until });
              }}
            >
              {t("config.action.retire")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
