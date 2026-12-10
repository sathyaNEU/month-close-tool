// The audit log (Stage 9c; Closewise's design since Stage 14): every recorded action the caller may read, newest
// first, filtered by action and actor; and, for an auditor of the whole platform, the hash chain's verification. The
// server checks the chain a slice at a time from where the last slice stopped, recomputing every record and link, so
// the page shows progress and no request runs long however big the log is.

import { Security } from "@carbon/icons-react";
import { Alert, Badge, Button, Group, Progress, Stack, Text, TextInput } from "@mantine/core";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { governanceApi } from "../../api/endpoints";
import type { ChainVerification } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Panel, RecordTable, type Crumb } from "../../ui/page";

const CRUMBS: Crumb[] = [{ label: t("nav.admin") }, { label: t("audit.title") }];

export function AuditPage() {
  const workspace = useWorkspace();
  if (!workspace.can("audit.read")) return <PageHeader title={t("audit.title")} subtitle={t("audit.notAllowed")} crumbs={CRUMBS} />;
  return (
    <>
      <PageHeader title={t("audit.title")} subtitle={t("audit.intro")} crumbs={CRUMBS} />
      <Stack gap="lg">
        {workspace.can("audit.read", "GLOBAL") && <Verification />}
        <Events />
      </Stack>
    </>
  );
}

function Events() {
  const [filters, setFilters] = useState<{ action?: string; actor?: string }>({});
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const events = useInfiniteQuery({
    queryKey: ["audit", filters],
    queryFn: ({ pageParam, signal }) => governanceApi.auditEvents({ ...filters, before: pageParam }, signal),
    initialPageParam: Number.MAX_SAFE_INTEGER,
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
  const items = events.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Panel title={t("audit.events")}>
      <Stack gap="md" aria-busy={events.isFetching}>
        <form
          aria-label={t("audit.filters")}
          onSubmit={(event) => {
            event.preventDefault();
            setFilters({
              ...(action.trim() === "" ? {} : { action: action.trim() }),
              ...(actor.trim() === "" ? {} : { actor: actor.trim() }),
            });
          }}
        >
          <Group gap="md" align="flex-end">
            <TextInput
              id="audit-action"
              label={t("audit.filter.action")}
              placeholder="journal.approve"
              w={260}
              value={action}
              onChange={(event) => {
                setAction(event.currentTarget.value);
              }}
            />
            <TextInput
              id="audit-actor"
              label={t("audit.filter.actor")}
              placeholder="1001"
              w={200}
              value={actor}
              onChange={(event) => {
                setActor(event.currentTarget.value);
              }}
            />
            <Button type="submit" variant="light">
              {t("audit.filter.apply")}
            </Button>
          </Group>
        </form>
        {events.isPending ? (
          <Loading />
        ) : events.isError ? (
          <ProblemNotice error={events.error} onRetry={() => void events.refetch()} />
        ) : items.length === 0 ? (
          <Empty>{t("audit.none")}</Empty>
        ) : (
          <RecordTable
            label={t("audit.events")}
            rows={items}
            rowKey={(e) => String(e.seq)}
            columns={[
              { key: "seq", header: t("audit.col.seq"), numeric: true, cell: (e) => e.seq },
              { key: "when", header: t("audit.col.when"), cell: (e) => formatDateTime(e.recorded_at) },
              { key: "actor", header: t("audit.col.actor"), cell: (e) => <PersonName id={e.actor} /> },
              { key: "action", header: t("audit.col.action"), cell: (e) => <code className="column-name">{e.action}</code> },
              {
                key: "outcome",
                header: t("audit.col.outcome"),
                cell: (e) => (
                  <Badge
                    color={e.outcome === "allowed" || e.outcome === "ok" ? "teal" : "red"}
                    variant="light"
                    radius="sm"
                    tt="none"
                  >
                    {e.outcome}
                  </Badge>
                ),
              },
              { key: "entities", header: t("audit.col.entities"), cell: (e) => e.entity_ids.join(", ") },
              { key: "target", header: t("audit.col.target"), cell: (e) => <code className="column-name">{e.target ?? ""}</code> },
            ]}
          />
        )}
        {events.hasNextPage && (
          <Group justify="flex-end">
            <Button
              variant="subtle"
              size="xs"
              loading={events.isFetchingNextPage}
              onClick={() => {
                void events.fetchNextPage();
              }}
            >
              {t("audit.older")}
            </Button>
          </Group>
        )}
      </Stack>
    </Panel>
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
    <Panel
      title={t("audit.verify.title")}
      action={
        <Button
          variant="light"
          leftSection={<Security size={16} />}
          loading={run.state === "running"}
          onClick={() => {
            void start();
          }}
        >
          {t("audit.verify.start")}
        </Button>
      }
    >
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("audit.verify.intro")}
        </Text>
        <div aria-live="polite">
          {run.state === "running" && (
            <Stack gap={4}>
              <Progress
                value={run.head === 0 ? 0 : Math.round((run.checked / run.head) * 100)}
                aria-label={t("audit.verify.progress")}
              />
              <Text size="xs" c="dimmed">
                {t("audit.verify.checked", { checked: run.checked, head: run.head })}
              </Text>
            </Stack>
          )}
          {run.state === "done" &&
            (run.result.ok ? (
              <Alert color="teal" variant="light" title={t("audit.verify.intact")}>
                {t("audit.verify.intactDetail", { events: run.events, head: run.result.head_seq })}
              </Alert>
            ) : (
              <Alert color="red" variant="light" title={t("audit.verify.broken", { seq: run.result.first_bad_seq ?? 0 })}>
                {run.result.reason ?? ""}
              </Alert>
            ))}
          {run.state === "failed" && <ProblemNotice error={run.error} />}
        </div>
      </Stack>
    </Panel>
  );
}
