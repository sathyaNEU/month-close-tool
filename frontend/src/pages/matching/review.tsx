// Comments and exceptions on a match set's results (Stage 15b-3): what people write about an item or a group, and the
// items left open past the match set's threshold, each with an owner, a status and a resolution.

import { Anchor, Badge, Button, Group, Modal, Paper, SegmentedControl, Stack, Text, Textarea } from "@mantine/core";
import { useState } from "react";
import { Link } from "react-router";

import type { CommentOn } from "../../api/endpoints";
import { newId } from "../../api/ids";
import { useAddMatchingComment, useMatchingComments, useMatchingExceptions, useMoveMatchingException } from "../../api/queries";
import type { MatchingException, MatchingExceptionStatus } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Panel, RecordTable, type TableColumn } from "../../ui/page";
import { Amount, itemPath } from "./results";

/** An item's or a group's comments, the oldest first, and a box to add one for those who work on matching. */
export function Comments({ matchSetId, entity, on }: { matchSetId: string; entity: string; on: CommentOn }) {
  const workspace = useWorkspace();
  const found = useMatchingComments(matchSetId, entity, on);
  const add = useAddMatchingComment(matchSetId, entity, on);
  const [text, setText] = useState("");
  const [key, setKey] = useState(newId);
  const writes = workspace.can("matching.command", entity) || workspace.can("matching.approve", entity);
  return (
    <Panel title={t("matching.comments.title")}>
      <Stack gap="md">
        {found.isPending ? (
          <Loading />
        ) : found.isError ? (
          <ProblemNotice error={found.error} />
        ) : found.data.items.length === 0 ? (
          <Empty>{t("matching.comments.none")}</Empty>
        ) : (
          <Stack gap="sm" component="ol" style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {found.data.items.map((c) => (
              <Paper key={c.comment_id} withBorder radius="md" p="sm" component="li">
                <Group gap="xs" mb={4}>
                  <Text size="sm" fw={600}>
                    <PersonName id={c.author} />
                  </Text>
                  <Text size="xs" c="dimmed">
                    {formatDateTime(c.created_at)}
                  </Text>
                </Group>
                <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>
                  {c.body}
                </Text>
              </Paper>
            ))}
          </Stack>
        )}
        {writes && (
          <Stack gap="xs">
            <Textarea
              id="matching-comment"
              label={t("matching.comments.add")}
              value={text}
              maxLength={4000}
              autosize
              minRows={2}
              onChange={(event) => {
                setText(event.currentTarget.value);
              }}
            />
            {add.isError && <ProblemNotice error={add.error} />}
            <Group justify="flex-end">
              <Button
                loading={add.isPending}
                disabled={text.trim() === ""}
                onClick={() => {
                  add.mutate(
                    { body: text.trim(), key },
                    {
                      onSuccess: () => {
                        setText("");
                        setKey(newId());
                      },
                    },
                  );
                }}
              >
                {t("matching.comments.send")}
              </Button>
            </Group>
          </Stack>
        )}
      </Stack>
    </Panel>
  );
}

const EXCEPTION_COLOUR: Record<MatchingExceptionStatus, string> = { open: "orange", investigating: "blue", resolved: "teal" };

export function ExceptionStatus({ status }: { status: MatchingExceptionStatus }) {
  return (
    <Badge color={EXCEPTION_COLOUR[status]} variant="light" radius="sm" tt="none">
      {t(`matching.exception.status.${status}`)}
    </Badge>
  );
}

/** Days from the item's transaction date to today. */
function age(transactionDate: string): number {
  const day = 86_400_000;
  return Math.max(0, Math.floor((Date.now() - Date.parse(`${transactionDate}T00:00:00Z`)) / day));
}

function ResolveButton({ exception }: { exception: MatchingException }) {
  const move = useMoveMatchingException();
  const [open, setOpen] = useState(false);
  const [resolution, setResolution] = useState("");
  const close = () => {
    setOpen(false);
    setResolution("");
    move.reset();
  };
  return (
    <>
      <Button size="compact-sm" variant="light" onClick={() => {
        setOpen(true);
      }}>
        {t("matching.exception.resolve")}
      </Button>
      <Modal opened={open} onClose={close} title={t("matching.exception.resolveTitle")} closeButtonProps={{ "aria-label": t("app.close") }}>
        <Stack gap="md">
          <Text size="sm">{t("matching.exception.resolveWhat")}</Text>
          <Textarea
            id={`resolution-${exception.exception_id}`}
            label={t("matching.exception.resolution")}
            value={resolution}
            maxLength={2000}
            autosize
            minRows={2}
            data-autofocus
            onChange={(event) => {
              setResolution(event.currentTarget.value);
            }}
          />
          {move.isError && <ProblemNotice error={move.error} />}
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={close}>
              {t("matching.command.back")}
            </Button>
            <Button
              loading={move.isPending}
              disabled={resolution.trim() === ""}
              onClick={() => {
                move.mutate(
                  { exceptionId: exception.exception_id, verb: "resolve", body: { resolution: resolution.trim() } },
                  { onSuccess: close },
                );
              }}
            >
              {t("matching.exception.resolve")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

function ExceptionActions({ exception }: { exception: MatchingException }) {
  const workspace = useWorkspace();
  const move = useMoveMatchingException();
  if (!workspace.can("matching.command", exception.entity_id)) return null;
  const step = (verb: "assign" | "investigate" | "reopen") => {
    move.mutate({ exceptionId: exception.exception_id, verb, body: verb === "assign" ? { owner: "me" } : null });
  };
  return (
    <Group gap="xs" wrap="nowrap">
      {exception.status !== "resolved" && exception.owner !== workspace.me.user_id && (
        <Button size="compact-sm" variant="default" loading={move.isPending} onClick={() => {
          step("assign");
        }}>
          {t("matching.exception.takeIt")}
        </Button>
      )}
      {exception.status === "open" && (
        <Button size="compact-sm" variant="default" loading={move.isPending} onClick={() => {
          step("investigate");
        }}>
          {t("matching.exception.investigate")}
        </Button>
      )}
      {exception.status !== "resolved" && <ResolveButton exception={exception} />}
      {exception.status === "resolved" && (
        <Button size="compact-sm" variant="default" loading={move.isPending} onClick={() => {
          step("reopen");
        }}>
          {t("matching.exception.reopen")}
        </Button>
      )}
    </Group>
  );
}

function exceptionColumns(withSet: boolean): TableColumn<MatchingException>[] {
  return [
    {
      key: "item",
      header: t("matching.col.item"),
      cell: (e) => (
        <Stack gap={0}>
          <Anchor component={Link} to={itemPath(e.match_set_id, e.item_id)} size="sm" className="column-name">
            {e.reference ?? e.item_id.slice(0, 12)}
          </Anchor>
          {withSet && <span className="column-name">{e.match_set_id}</span>}
        </Stack>
      ),
    },
    { key: "side", header: t("matching.col.side"), cell: (e) => t("matching.set.role", { role: e.role }), width: 90 },
    { key: "date", header: t("matching.col.date"), cell: (e) => formatDate(e.transaction_date) },
    { key: "age", header: t("matching.exception.age"), cell: (e) => t("matching.exception.days", { days: age(e.transaction_date) }), numeric: true },
    { key: "amount", header: t("matching.col.amount"), cell: (e) => <Amount minor={e.amount_minor} currency={e.currency} />, numeric: true },
    { key: "status", header: t("matching.col.status"), cell: (e) => <ExceptionStatus status={e.status} /> },
    { key: "owner", header: t("matching.exception.owner"), cell: (e) => (e.owner === null ? "–" : <PersonName id={e.owner} />) },
    { key: "resolution", header: t("matching.exception.resolution"), cell: (e) => e.resolution ?? "" },
    { key: "actions", header: t("matching.command.actions"), cell: (e) => <ExceptionActions exception={e} /> },
  ];
}

type Shown = "waiting" | "resolved";

/** Exceptions in the entity: of one match set, or the caller's own across match sets. */
export function Exceptions({ entity, matchSetId, mine = false }: { entity: string; matchSetId?: string; mine?: boolean }) {
  const [shown, setShown] = useState<Shown>("waiting");
  const status = shown === "waiting" ? ["open", "investigating"] : ["resolved"];
  const query = {
    entity_id: entity,
    status,
    ...(matchSetId === undefined ? {} : { match_set_id: matchSetId }),
    ...(mine ? { owner: "me" } : {}),
  };
  const pager = usePager(query);
  const found = useMatchingExceptions({ ...query, limit: 25, ...(pager.cursor === undefined ? {} : { cursor: pager.cursor }) });
  const label = t(mine ? "matching.exception.mine" : "matching.exception.title");
  return (
    <Stack gap="sm">
      <SegmentedControl
        aria-label={t("matching.exception.which")}
        value={shown}
        onChange={(value) => {
          setShown(value === "resolved" ? "resolved" : "waiting");
        }}
        data={[
          { value: "waiting", label: t("matching.exception.waiting") },
          { value: "resolved", label: t("matching.exception.resolved") },
        ]}
        style={{ alignSelf: "flex-start" }}
      />
      {found.isPending ? (
        <Loading />
      ) : found.isError ? (
        <ProblemNotice error={found.error} />
      ) : found.data.items.length === 0 && pager.page === 1 ? (
        <Empty>{t(shown === "waiting" ? "matching.exception.none" : "matching.exception.noneResolved")}</Empty>
      ) : (
        <>
          <Paper withBorder radius="md">
            <RecordTable label={label} rows={found.data.items} rowKey={(e) => e.exception_id} columns={exceptionColumns(matchSetId === undefined)} />
          </Paper>
          <Pager pager={pager} nextCursor={found.data.next_cursor ?? null} busy={found.isPlaceholderData} />
        </>
      )}
    </Stack>
  );
}
