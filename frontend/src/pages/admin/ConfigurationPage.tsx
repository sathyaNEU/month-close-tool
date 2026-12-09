// One configuration (Stage 9c): its versions, and a chosen version's specification, what changed against the version
// in force, who did what when, and the moves the caller may make on it now (the server's allowed actions).

import {
  Breadcrumb,
  BreadcrumbItem,
  Button,
  InlineNotification,
  Modal,
  Tab,
  TabList,
  TabPanel,
  TabPanels,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tabs,
  TextArea,
  TextInput,
  Tile,
} from "@carbon/react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import type { ConfigVerb } from "../../api/endpoints";
import { stringifyJson } from "../../api/json";
import { isApiError } from "../../api/problem";
import { useConfigChanges, useConfigVersion, useConfigVersions } from "../../api/queries";
import type { ConfigAction, ConfigVersion, ConfigVersionSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { ConfigStatusTag } from "./ConfigurationsPage";
import { diff, shortly } from "./diff";
import { kindOf, mayAuthor, type Kind } from "./kinds";

export function ConfigurationPage() {
  const { resource = "", configId = "" } = useParams();
  const kind = kindOf(resource);
  const versions = useConfigVersions(resource, configId);
  const [params, setParams] = useSearchParams();
  if (kind === undefined) return <PageHeader title={t("configs.title")} subtitle={t("configs.unknownKind")} />;
  if (versions.isPending) return <Loading />;
  if (versions.isError) return <ProblemNotice error={versions.error} onRetry={() => void versions.refetch()} />;
  const all = versions.data.items;
  const latest = all.at(-1);
  const chosen = Number(params.get("version") ?? latest?.version ?? 0);
  const active = all.find((v) => v.status === "active");
  return (
    <>
      <PageHeader title={t("config.title", { kind: t(kind.label), id: configId })} subtitle={t("config.intro")}>
        <Breadcrumb noTrailingSlash>
          <BreadcrumbItem>
            <Link to={`/admin/configurations?kind=${resource}`}>{t("configs.title")}</Link>
          </BreadcrumbItem>
        </Breadcrumb>
      </PageHeader>
      <Versions
        all={all}
        chosen={chosen}
        onChoose={(v) => {
          setParams({ version: String(v) }, { replace: true });
        }}
      />
      {latest !== undefined && (
        <NextVersion kind={kind} configId={configId} latest={latest} />
      )}
      <Chosen key={chosen} kind={kind} configId={configId} version={chosen} active={active} all={all} />
    </>
  );
}

function Versions({ all, chosen, onChoose }: { all: ConfigVersionSummary[]; chosen: number; onChoose: (v: number) => void }) {
  return (
    <section aria-labelledby="config-versions" className="journal-section">
      <h2 id="config-versions" className="section-title">
        {t("config.versions")}
      </h2>
      <div className="table-scroll" role="region" aria-labelledby="config-versions" tabIndex={0}>
        <Table size="sm" aria-labelledby="config-versions">
          <TableHead>
            <TableRow>
              <TableHeader>{t("configs.col.version")}</TableHeader>
              <TableHeader>{t("configs.col.status")}</TableHeader>
              <TableHeader>{t("configs.col.effective")}</TableHeader>
              <TableHeader>{t("config.until")}</TableHeader>
              <TableHeader>{t("config.madeBy")}</TableHeader>
              <TableHeader>{""}</TableHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {[...all].reverse().map((v) => (
              <TableRow key={v.version} aria-current={v.version === chosen ? "true" : undefined}>
                <TableCell className="cell-number">{v.version}</TableCell>
                <TableCell>
                  <ConfigStatusTag status={v.status} />
                </TableCell>
                <TableCell className="cell-date">{formatDate(v.effective_from)}</TableCell>
                <TableCell className="cell-date">{v.effective_to === null ? "" : formatDate(v.effective_to)}</TableCell>
                <TableCell>
                  <PersonName id={v.created_by} />
                </TableCell>
                <TableCell>
                  {v.version === chosen ? (
                    <span className="muted">{t("config.shown")}</span>
                  ) : (
                    <Button
                      kind="ghost"
                      size="sm"
                      onClick={() => {
                        onChoose(v.version);
                      }}
                    >
                      {t("config.show", { version: v.version })}
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

/** Start the next version from the latest one, when nothing is in progress and the caller may author it. */
function NextVersion({ kind, configId, latest }: { kind: Kind; configId: string; latest: ConfigVersionSummary }) {
  const workspace = useWorkspace();
  const navigate = useNavigate();
  const settled = latest.status === "active" || latest.status === "retired";
  if (!settled || !mayAuthor(workspace.can, kind, latest.entity_ids)) return null;
  return (
    <div className="helper-block">
      <Button
        kind="tertiary"
        onClick={() => {
          void navigate(`/admin/configurations/${kind.resource}/${encodeURIComponent(configId)}/new?from=${String(latest.version)}`);
        }}
      >
        {t("config.nextVersion")}
      </Button>
    </div>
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
  return (
    <section aria-labelledby="config-chosen" className="journal-section">
      <h2 id="config-chosen" className="section-title">
        {t("config.version", { version: v.version })} <ConfigStatusTag status={v.status} />
      </h2>
      <Actions kind={kind} version={v} />
      <Tile className="journal-section">
        <dl className="facts">
          <Fact label={t("config.effective")}>
            {formatDate(v.effective_from)}
            {v.effective_to === null ? "" : ` – ${formatDate(v.effective_to)}`}
          </Fact>
          {v.entity_ids.length > 0 && <Fact label={t("configs.col.entities")}>{v.entity_ids.join(", ")}</Fact>}
          <Fact label={t("config.authors")}>
            {v.authors.map((a, i) => (
              <span key={a}>
                {i > 0 && ", "}
                <PersonName id={a} />
              </span>
            ))}
          </Fact>
          <Step label={t("config.created")} by={v.created_by} at={v.created_at} />
          <Step label={t("config.submitted")} by={v.submitted_by} at={v.submitted_at} />
          <Step label={t("config.approved")} by={v.approved_by} at={v.approved_at} />
          <Step label={t("config.activated")} by={v.activated_by} at={v.activated_at} />
          <Step label={t("config.retired")} by={v.retired_by} at={v.retired_at} />
        </dl>
      </Tile>
      <Tabs>
        <TabList aria-label={t("config.version", { version: v.version })}>
          <Tab>{t("config.tab.changes")}</Tab>
          <Tab>{t("config.tab.spec")}</Tab>
        </TabList>
        <TabPanels>
          <TabPanel>
            {against === undefined ? (
              <p className="muted">{t("config.firstVersion")}</p>
            ) : base.isPending ? (
              <Loading />
            ) : base.isError ? (
              <ProblemNotice error={base.error} lowContrast />
            ) : (
              <Changes before={base.data.spec} after={v.spec} against={against} />
            )}
          </TabPanel>
          <TabPanel>
            <pre className="spec" role="region" tabIndex={0} aria-label={t("config.tab.spec")}>
              {stringifyJson(v.spec, 2)}
            </pre>
          </TabPanel>
        </TabPanels>
      </Tabs>
    </section>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="facts__row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Step({ label, by, at }: { label: string; by: string | null; at: string | null }) {
  if (by === null || at === null) return null;
  return (
    <Fact label={label}>
      <PersonName id={by} />, {formatDateTime(at)}
    </Fact>
  );
}

function Changes({ before, after, against }: { before: unknown; after: unknown; against: ConfigVersionSummary }) {
  const changes = diff(before, after);
  const heading = t("config.changesAgainst", { version: against.version, status: t(`config.status.${against.status}`) });
  if (changes.length === 0) return <p className="muted">{t("config.noChanges", { version: against.version })}</p>;
  return (
    <>
      <p className="helper-block">{heading}</p>
      <div className="table-scroll" role="region" aria-label={heading} tabIndex={0}>
        <Table size="sm" aria-label={heading}>
          <TableHead>
            <TableRow>
              <TableHeader>{t("config.col.path")}</TableHeader>
              <TableHeader>{t("config.col.change")}</TableHeader>
              <TableHeader>{t("config.col.before")}</TableHeader>
              <TableHeader>{t("config.col.after")}</TableHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {changes.map((c) => (
              <TableRow key={c.path}>
                <TableCell>
                  <code className="column-name">{c.path}</code>
                </TableCell>
                <TableCell>{t(`config.change.${c.kind}`)}</TableCell>
                <TableCell>
                  <code className="column-name">{shortly(c.before)}</code>
                </TableCell>
                <TableCell>
                  <code className="column-name">{shortly(c.after)}</code>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </>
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
  return (
    <div className="journal-actions">
      <div className="journal-actions__buttons">
        {allowed.has("edit") && (
          <Button
            kind="secondary"
            disabled={move.isPending}
            onClick={() => {
              void navigate(`/admin/configurations/${kind.resource}/${encodeURIComponent(version.config_id)}/edit?version=${String(version.version)}`);
            }}
          >
            {t("config.action.edit")}
          </Button>
        )}
        {(["submit", "approve", "activate"] as const)
          .filter((verb) => allowed.has(verb))
          .map((verb) => (
            <Button key={verb} disabled={move.isPending} onClick={() => { act(verb); }}>
              {t(`config.action.${verb}`)}
            </Button>
          ))}
        {allowed.has("reject") && (
          <Button kind="danger--tertiary" disabled={move.isPending} onClick={() => { setAsking("reject"); }}>
            {t("config.action.reject")}
          </Button>
        )}
        {allowed.has("retire") && (
          <Button kind="danger--ghost" disabled={move.isPending} onClick={() => { setAsking("retire"); }}>
            {t("config.action.retire")}
          </Button>
        )}
      </div>
      <div aria-live="polite" className="journal-actions__status">
        {done !== null && (
          <InlineNotification kind="success" title={done} lowContrast onClose={() => { setDone(null); }} />
        )}
      </div>
      {move.error !== null && (
        <ProblemNotice
          error={move.error}
          issues
          {...(stale ? { onRetry: () => { move.reset(); window.location.reload(); } } : {})}
        />
      )}
      <Modal
        open={asking === "reject"}
        danger
        modalHeading={t("config.reject.title", { version: version.version })}
        primaryButtonText={t("config.action.reject")}
        secondaryButtonText={t("journal.confirm.back")}
        primaryButtonDisabled={reason.trim() === ""}
        onRequestClose={() => { setAsking(null); }}
        onRequestSubmit={() => {
          setAsking(null);
          act("reject", { reason: reason.trim() });
          setReason("");
        }}
      >
        <TextArea
          id="config-reject-reason"
          labelText={t("journal.reject.reason")}
          helperText={t("config.reject.help")}
          value={reason}
          maxLength={2000}
          onChange={(e) => { setReason(e.target.value); }}
        />
      </Modal>
      <Modal
        open={asking === "retire"}
        danger
        modalHeading={t("config.retire.title", { version: version.version })}
        primaryButtonText={t("config.action.retire")}
        secondaryButtonText={t("journal.confirm.back")}
        onRequestClose={() => { setAsking(null); }}
        primaryButtonDisabled={until <= version.effective_from}
        onRequestSubmit={() => {
          setAsking(null);
          act("retire", { effective_to: until });
        }}
      >
        <p className="helper-block">{t("config.retire.detail")}</p>
        <TextInput
          id="config-retire-until"
          type="date"
          labelText={t("config.retire.until")}
          helperText={t("config.retire.untilHelp", { from: formatDate(version.effective_from) })}
          value={until}
          invalid={until <= version.effective_from}
          invalidText={t("config.retire.untilAfter", { from: formatDate(version.effective_from) })}
          onChange={(e) => { setUntil(e.target.value); }}
        />
      </Modal>
    </div>
  );
}
