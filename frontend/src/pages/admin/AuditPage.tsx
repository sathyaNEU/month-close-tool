// The audit log (Stage 9c): every recorded action the caller may read, newest first, filtered by action and actor;
// and, for an auditor of the whole platform, the hash chain's verification. The server checks the chain a slice at a
// time from where the last slice stopped, recomputing every record and link, so the page shows progress and no
// request runs long however big the log is.

import {
  Button,
  Form,
  InlineNotification,
  ProgressBar,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  TextInput,
  Tile,
} from "@carbon/react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { governanceApi } from "../../api/endpoints";
import type { ChainVerification } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";

export function AuditPage() {
  const workspace = useWorkspace();
  if (!workspace.can("audit.read")) return <PageHeader title={t("audit.title")} subtitle={t("audit.notAllowed")} />;
  return (
    <>
      <PageHeader title={t("audit.title")} subtitle={t("audit.intro")} />
      {workspace.can("audit.read", "GLOBAL") && <Verification />}
      <Events />
    </>
  );
}

function Events() {
  const [filters, setFilters] = useState<{ action?: string; actor?: string }>({});
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const events = useInfiniteQuery({
    queryKey: ["audit", filters],
    queryFn: ({ pageParam, signal }) =>
      governanceApi.auditEvents({ ...filters, before: pageParam }, signal),
    initialPageParam: Number.MAX_SAFE_INTEGER,
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
  const items = events.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <section aria-labelledby="audit-events" className="journal-section">
      <h2 id="audit-events" className="section-title">
        {t("audit.events")}
      </h2>
      <Form
        className="audit-filters"
        aria-label={t("audit.filters")}
        onSubmit={(e) => {
          e.preventDefault();
          setFilters({
            ...(action.trim() === "" ? {} : { action: action.trim() }),
            ...(actor.trim() === "" ? {} : { actor: actor.trim() }),
          });
        }}
      >
        <TextInput
          id="audit-action"
          labelText={t("audit.filter.action")}
          placeholder="journal.approve"
          value={action}
          onChange={(e) => {
            setAction(e.target.value);
          }}
        />
        <TextInput
          id="audit-actor"
          labelText={t("audit.filter.actor")}
          placeholder="1001"
          value={actor}
          onChange={(e) => {
            setActor(e.target.value);
          }}
        />
        <Button type="submit" kind="tertiary">
          {t("audit.filter.apply")}
        </Button>
      </Form>
      {events.isPending ? (
        <Loading />
      ) : events.isError ? (
        <ProblemNotice error={events.error} onRetry={() => void events.refetch()} />
      ) : items.length === 0 ? (
        <p className="empty-state">{t("audit.none")}</p>
      ) : (
        <TableContainer aria-busy={events.isFetching}>
          <div className="table-scroll" role="region" aria-labelledby="audit-events" tabIndex={0}>
            <Table size="sm" aria-labelledby="audit-events">
              <TableHead>
                <TableRow>
                  <TableHeader className="cell-number">{t("audit.col.seq")}</TableHeader>
                  <TableHeader>{t("audit.col.when")}</TableHeader>
                  <TableHeader>{t("audit.col.actor")}</TableHeader>
                  <TableHeader>{t("audit.col.action")}</TableHeader>
                  <TableHeader>{t("audit.col.outcome")}</TableHeader>
                  <TableHeader>{t("audit.col.entities")}</TableHeader>
                  <TableHeader>{t("audit.col.target")}</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((e) => (
                  <TableRow key={e.seq}>
                    <TableCell className="cell-number">{e.seq}</TableCell>
                    <TableCell className="cell-date">{formatDateTime(e.recorded_at)}</TableCell>
                    <TableCell>
                      <PersonName id={e.actor} />
                    </TableCell>
                    <TableCell>
                      <code className="column-name">{e.action}</code>
                    </TableCell>
                    <TableCell>
                      <Tag type={e.outcome === "allowed" || e.outcome === "ok" ? "green" : "red"} size="sm">
                        {e.outcome}
                      </Tag>
                    </TableCell>
                    <TableCell>{e.entity_ids.join(", ")}</TableCell>
                    <TableCell>
                      <code className="column-name">{e.target ?? ""}</code>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TableContainer>
      )}
      {events.hasNextPage && (
        <div className="pager">
          <Button
            kind="ghost"
            size="sm"
            disabled={events.isFetchingNextPage}
            onClick={() => {
              void events.fetchNextPage();
            }}
          >
            {t("audit.older")}
          </Button>
        </div>
      )}
    </section>
  );
}

type Run =
  | { state: "idle" }
  | { state: "running"; checked: number; head: number }
  | { state: "done"; result: ChainVerification; events: number }
  | { state: "failed"; error: unknown };

function Verification() {
  const [run, setRun] = useState<Run>({ state: "idle" });
  const stop = useRef<AbortController | null>(null);
  const start = async () => {
    stop.current?.abort();
    const controller = new AbortController();
    stop.current = controller;
    let after = 0;
    let prev: string | undefined;
    let events = 0;
    setRun({ state: "running", checked: 0, head: 0 });
    try {
      for (;;) {
        const part = await governanceApi.verifySlice(after, prev, controller.signal);
        events += part.events;
        if (!part.ok || part.done) {
          setRun({ state: "done", result: part, events });
          return;
        }
        after = part.checked_to;
        prev = part.prev;
        setRun({ state: "running", checked: part.checked_to, head: part.head_seq });
      }
    } catch (error) {
      if (!controller.signal.aborted) setRun({ state: "failed", error });
    }
  };
  return (
    <Tile className="journal-section verification">
      <h2 className="section-title">{t("audit.verify.title")}</h2>
      <p className="helper-block">{t("audit.verify.intro")}</p>
      <Button
        kind="tertiary"
        disabled={run.state === "running"}
        onClick={() => {
          void start();
        }}
      >
        {t("audit.verify.start")}
      </Button>
      <div aria-live="polite">
        {run.state === "running" && (
          <ProgressBar
            label={t("audit.verify.progress")}
            helperText={t("audit.verify.checked", { checked: run.checked, head: run.head })}
            value={run.head === 0 ? 0 : Math.round((run.checked / run.head) * 100)}
            max={100}
          />
        )}
        {run.state === "done" &&
          (run.result.ok ? (
            <InlineNotification
              kind="success"
              title={t("audit.verify.intact")}
              subtitle={t("audit.verify.intactDetail", { events: run.events, head: run.result.head_seq })}
              hideCloseButton
              lowContrast
            />
          ) : (
            <InlineNotification
              kind="error"
              title={t("audit.verify.broken", { seq: run.result.first_bad_seq ?? 0 })}
              subtitle={run.result.reason ?? ""}
              hideCloseButton
              lowContrast
            />
          ))}
        {run.state === "failed" && <ProblemNotice error={run.error} />}
      </div>
    </Tile>
  );
}
