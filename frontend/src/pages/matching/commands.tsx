// People's commands on a match set's results (Stage 15b-2): confirm or reject a suggestion, unmatch a group, match
// items by hand, hold or release them, and the commands waiting or done with a second person's decision. A command
// is applied by the match set's next run, which checks again that nothing it names changed since.

import { Alert, Anchor, Badge, Button, Checkbox, Group, Modal, Paper, Select, Stack, Tabs, Text, Textarea, TextInput } from "@mantine/core";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";

import type { CommandVerb } from "../../api/endpoints";
import { newId } from "../../api/ids";
import {
  useBulkGroupCommands,
  useConfigVersion,
  useConfigVersions,
  useDecideMatchingCommand,
  useMatchingCommand,
  useMatchingCommands,
  useMatchingGroup,
} from "../../api/queries";
import type {
  CommandBody,
  MatchingCommand,
  MatchingCommandKind,
  MatchingCommandStatus,
  MatchingGroup,
  MatchingItem,
} from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { allows, byHand, reasonProblem, reasonsFor } from "../../matching/commands";
import { asMatchSet, DEFAULT_MANUAL, type ManualMatchSpec, type ReasonCodeSpec } from "../../matching/spec";
import type { GroupKind } from "../../matching/workspace";
import { Empty, RecordTable, type TableColumn } from "../../ui/page";
import { Amount, groupPath } from "./results";

const STATUS_COLOUR: Record<MatchingCommandStatus, string> = {
  awaiting_approval: "yellow",
  queued: "blue",
  in_run: "blue",
  applied: "teal",
  refused: "red",
  declined: "gray",
  cancelled: "gray",
};
export const WAITING: readonly MatchingCommandStatus[] = ["awaiting_approval", "queued", "in_run"];
const DONE: readonly MatchingCommandStatus[] = ["applied", "refused", "declined", "cancelled"];

export function CommandStatus({ status }: { status: MatchingCommandStatus }) {
  return (
    <Badge color={STATUS_COLOUR[status]} variant="light" radius="sm" tt="none">
      {t(`matching.command.status.${status}`)}
    </Badge>
  );
}

/** The match set's reason codes for a command, and whether it must give one (Stage 15b-3), from its active version. */
function useReasons(matchSetId: string, kind: MatchingCommandKind): { codes: ReasonCodeSpec[]; required: boolean } {
  const versions = useConfigVersions("match-sets", matchSetId);
  const active = versions.data?.items.find((v) => v.status === "active");
  const version = useConfigVersion("match-sets", matchSetId, active?.version);
  return reasonsFor(version.data === undefined ? undefined : asMatchSet(version.data.spec), kind);
}

/** The reason a command gives: one of the match set's codes for it, or (a match set without codes) any slug. */
function ReasonInput({ kind, reasons, reason, onChange }: {
  kind: MatchingCommandKind;
  reasons: { codes: ReasonCodeSpec[]; required: boolean };
  reason: string;
  onChange: (reason: string) => void;
}) {
  return reasons.codes.length > 0 ? (
    <Select
      id={`command-reason-${kind}`}
      label={t("matching.command.reasonCode")}
      description={t(reasons.required ? "matching.command.reasonRequired" : "matching.command.reasonOptional")}
      data={reasons.codes.map((r) => ({ value: r.code, label: r.label }))}
      value={reason === "" ? null : reason}
      required={reasons.required}
      clearable={!reasons.required}
      onChange={(value) => {
        onChange(value ?? "");
      }}
      data-autofocus
    />
  ) : (
    <TextInput
      id={`command-reason-${kind}`}
      label={t("matching.command.reasonCode")}
      description={t("matching.command.reasonHelp")}
      value={reason}
      maxLength={64}
      error={reasonProblem(reason) ? t("matching.command.reasonHelp") : undefined}
      onChange={(event) => {
        onChange(event.currentTarget.value);
      }}
      data-autofocus
    />
  );
}

/** The dialog that sends one command: why (a reason code and a comment), what it does, and who approves it. */
function CommandDialog({ opened, onClose, kind, title, matchSetId, body, note, blocked = false }: {
  opened: boolean;
  onClose: () => void;
  kind: MatchingCommandKind;
  title: string;
  matchSetId: string;
  body: (() => Omit<CommandBody, "reason_code" | "comment">) | null; // null: still reading what it names
  note?: ReactNode;
  blocked?: boolean;
}) {
  const send = useMatchingCommand(matchSetId);
  const reasons = useReasons(matchSetId, kind);
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const [key, setKey] = useState(newId);
  const close = () => {
    setReason("");
    setComment("");
    setKey(newId());
    send.reset();
    onClose();
  };
  const bad = reasonProblem(reason) || (reasons.required && reason === "");
  return (
    <Modal opened={opened} onClose={close} title={title} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      <Stack gap="md">
        <Text size="sm">{t(`matching.command.what.${kind}`)}</Text>
        {note}
        <ReasonInput kind={kind} reasons={reasons} reason={reason} onChange={setReason} />
        <Textarea
          id={`command-comment-${kind}`}
          label={t("matching.command.comment")}
          value={comment}
          maxLength={2000}
          autosize
          minRows={2}
          onChange={(event) => {
            setComment(event.currentTarget.value);
          }}
        />
        {send.isError && <ProblemNotice error={send.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={close}>
            {t("matching.command.back")}
          </Button>
          <Button
            loading={send.isPending}
            disabled={bad || blocked || body === null}
            onClick={() => {
              if (body === null) return;
              send.mutate(
                { body: { ...body(), reason_code: reason === "" ? null : reason, comment: comment.trim() }, key },
                { onSuccess: close },
              );
            }}
          >
            {t("matching.command.send")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

const GROUP_KINDS: Record<MatchingGroup["status"], readonly MatchingCommandKind[]> = {
  pending: ["confirm", "reject"],
  active: ["unmatch"],
  confirmed: ["unmatch"],
  rejected: [],
  superseded: [],
  unmatched: [],
  broken: [],
};

/** A group's commands: confirm or reject a suggestion, unmatch a live group. The dialog reads the group's items as
 * they are now, and the command names each with its version. */
export function GroupCommands({ matchSetId, entity, group }: { matchSetId: string; entity: string; group: MatchingGroup }) {
  const workspace = useWorkspace();
  const [kind, setKind] = useState<MatchingCommandKind | null>(null);
  const detail = useMatchingGroup(matchSetId, group.group_id, kind === null ? undefined : entity);
  const kinds = GROUP_KINDS[group.status];
  if (!workspace.can("matching.command", entity) || kinds.length === 0) return null;
  const members = detail.data?.members ?? null;
  const body =
    members === null
      ? null
      : () => ({
          entity_id: entity,
          kind: kind ?? "confirm",
          group_id: group.group_id,
          items: members.map((m) => ({ item_id: m.item_id, item_version: m.item?.item_version ?? m.item_version })),
        });
  return (
    <Group gap="xs" wrap="nowrap">
      {kinds.map((k) => (
        <Button key={k} size="compact-sm" variant={k === "reject" || k === "unmatch" ? "default" : "light"} onClick={() => {
          setKind(k);
        }}>
          {t(`matching.command.kind.${k}`)}
        </Button>
      ))}
      {kind !== null && (
        <CommandDialog
          opened
          onClose={() => {
            setKind(null);
          }}
          kind={kind}
          title={t(`matching.command.title.${kind as "confirm" | "reject" | "unmatch"}`)}
          matchSetId={matchSetId}
          body={body}
          note={
            <>
              {detail.isError && <ProblemNotice error={detail.error} />}
              {kind === "unmatch" && group.status === "confirmed" && (
                <Text size="sm" fw={600}>
                  {t("matching.command.secondPerson")}
                </Text>
              )}
            </>
          }
        />
      )}
    </Group>
  );
}

/** Groups picked across the pages of a list, for commands on them in bulk (Stage 15d). */
export interface GroupPicks {
  picked: ReadonlyMap<string, MatchingGroup>;
  toggle: (group: MatchingGroup) => void;
  togglePage: (groups: readonly MatchingGroup[]) => void;
  clear: () => void;
}

export function useGroupPicks(): GroupPicks {
  const [picked, setPicked] = useState<ReadonlyMap<string, MatchingGroup>>(new Map());
  return {
    picked,
    toggle: (group) => {
      const next = new Map(picked);
      if (next.has(group.group_id)) next.delete(group.group_id);
      else next.set(group.group_id, group);
      setPicked(next);
    },
    togglePage: (groups) => {
      const next = new Map(picked);
      const all = groups.every((g) => next.has(g.group_id));
      for (const g of groups) {
        if (all) next.delete(g.group_id);
        else next.set(g.group_id, g);
      }
      setPicked(next);
    },
    clear: () => {
      setPicked(new Map());
    },
  };
}

/** The leading column of a list of groups that picks them. */
export function groupSelectColumn(picks: GroupPicks, page: readonly MatchingGroup[]): TableColumn<MatchingGroup> {
  const all = page.length > 0 && page.every((g) => picks.picked.has(g.group_id));
  const some = page.some((g) => picks.picked.has(g.group_id));
  return {
    key: "select",
    header: (
      <Checkbox
        aria-label={t("matching.bulk.selectPage")}
        checked={all}
        indeterminate={some && !all}
        onChange={() => {
          picks.togglePage(page);
        }}
      />
    ),
    cell: (group) => (
      <Checkbox
        aria-label={t("matching.bulk.select", { group: group.group_id.slice(0, 12) })}
        checked={picks.picked.has(group.group_id)}
        onChange={() => {
          picks.toggle(group);
        }}
      />
    ),
    width: 44,
  };
}

/** The dialog that sends commands on picked groups together: why, once for all of them. */
function BulkDialog({ matchSetId, entity, kind, groups, onClose, onDone }: {
  matchSetId: string;
  entity: string;
  kind: GroupKind;
  groups: MatchingGroup[];
  onClose: () => void;
  onDone: () => void;
}) {
  const send = useBulkGroupCommands(matchSetId, entity);
  const reasons = useReasons(matchSetId, kind);
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const close = () => {
    send.reset();
    onClose();
  };
  const bad = reasonProblem(reason) || (reasons.required && reason === "");
  return (
    <Modal
      opened
      onClose={close}
      title={t(`matching.bulk.title.${kind}`, { count: groups.length })}
      closeButtonProps={{ "aria-label": t("app.close") }}
      size="lg"
    >
      <Stack gap="md">
        <Text size="sm">{t(`matching.command.what.${kind}`)}</Text>
        <Text size="sm">{t("matching.bulk.what")}</Text>
        {kind === "unmatch" && groups.some((g) => g.status === "confirmed") && (
          <Text size="sm" fw={600}>
            {t("matching.bulk.secondPerson")}
          </Text>
        )}
        <ReasonInput kind={kind} reasons={reasons} reason={reason} onChange={setReason} />
        <Textarea
          id={`bulk-comment-${kind}`}
          label={t("matching.command.comment")}
          value={comment}
          maxLength={2000}
          autosize
          minRows={2}
          onChange={(event) => {
            setComment(event.currentTarget.value);
          }}
        />
        {send.isError && <ProblemNotice error={send.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={close}>
            {t("matching.command.back")}
          </Button>
          <Button
            loading={send.isPending}
            disabled={bad}
            onClick={() => {
              send.mutate(
                { kind, groupIds: groups.map((g) => g.group_id), reason, comment: comment.trim() },
                { onSuccess: onDone },
              );
            }}
          >
            {t("matching.command.send")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** What picked groups allow (each kind every one of them takes), and the dialog that sends it. */
export function GroupBulkBar({ matchSetId, entity, picks }: { matchSetId: string; entity: string; picks: GroupPicks }) {
  const workspace = useWorkspace();
  const [kind, setKind] = useState<GroupKind | null>(null);
  const groups = [...picks.picked.values()];
  if (groups.length === 0 || !workspace.can("matching.command", entity)) return null;
  const kinds = (["confirm", "reject", "unmatch"] as const).filter((k) => groups.every((g) => GROUP_KINDS[g.status].includes(k)));
  return (
    <Paper withBorder radius="md" p="sm" bg="var(--mantine-color-default-hover)" role="group" aria-label={t("matching.bulk.label")}>
      <Group justify="space-between" gap="sm">
        <Text size="sm" fw={600}>
          {groups.length === 1 ? t("matching.bulk.pickedOne") : t("matching.bulk.picked", { count: groups.length })}
        </Text>
        <Group gap="xs">
          {kinds.map((k) => (
            <Button key={k} size="compact-sm" variant="light" onClick={() => {
              setKind(k);
            }}>
              {t(`matching.command.kind.${k}`)}
            </Button>
          ))}
          <Button size="compact-sm" variant="subtle" onClick={picks.clear}>
            {t("matching.command.clear")}
          </Button>
        </Group>
      </Group>
      {kind !== null && (
        <BulkDialog
          matchSetId={matchSetId}
          entity={entity}
          kind={kind}
          groups={groups}
          onClose={() => {
            setKind(null);
          }}
          onDone={() => {
            setKind(null);
            picks.clear();
          }}
        />
      )}
    </Paper>
  );
}

/** Items picked across the pages of a list, for a command on items. */
export interface Selection {
  picked: ReadonlyMap<string, MatchingItem>;
  toggle: (item: MatchingItem) => void;
  togglePage: (items: readonly MatchingItem[]) => void;
  clear: () => void;
}

export function useSelection(): Selection {
  const [picked, setPicked] = useState<ReadonlyMap<string, MatchingItem>>(new Map());
  return {
    picked,
    toggle: (item) => {
      setPicked((now) => {
        const next = new Map(now);
        if (next.has(item.item_id)) next.delete(item.item_id);
        else next.set(item.item_id, item);
        return next;
      });
    },
    togglePage: (items) => {
      setPicked((now) => {
        const next = new Map(now);
        const all = items.every((i) => next.has(i.item_id));
        for (const i of items) {
          if (all) next.delete(i.item_id);
          else next.set(i.item_id, i);
        }
        return next;
      });
    },
    clear: () => {
      setPicked(new Map());
    },
  };
}

/** The leading column of an item list that picks items. */
export function selectColumn(selection: Selection, page: readonly MatchingItem[]): TableColumn<MatchingItem> {
  const all = page.length > 0 && page.every((i) => selection.picked.has(i.item_id));
  const some = page.some((i) => selection.picked.has(i.item_id));
  return {
    key: "select",
    header: (
      <Checkbox
        aria-label={t("matching.command.selectPage")}
        checked={all}
        indeterminate={some && !all}
        onChange={() => {
          selection.togglePage(page);
        }}
      />
    ),
    cell: (item) => (
      <Checkbox
        aria-label={t("matching.command.select", { item: item.reference ?? item.item_id })}
        checked={selection.picked.has(item.item_id)}
        onChange={() => {
          selection.toggle(item);
        }}
      />
    ),
    width: 44,
  };
}

type ItemKind = "manual_match" | "hold" | "release";

/** What the picked items allow: match by hand (with the difference it would leave), hold, release. */
export function SelectionBar({ matchSetId, entity, selection, kinds, limits }: {
  matchSetId: string;
  entity: string;
  selection: Selection;
  kinds: readonly ItemKind[];
  limits: ManualMatchSpec | undefined;
}) {
  const workspace = useWorkspace();
  const [kind, setKind] = useState<ItemKind | null>(null);
  const items = [...selection.picked.values()];
  if (items.length === 0 || !workspace.can("matching.command", entity)) return null;
  const hand = byHand(items, limits ?? DEFAULT_MANUAL);
  const count = items.length;
  return (
    <Paper withBorder radius="md" p="sm" bg="var(--mantine-color-default-hover)">
      <Group justify="space-between" gap="sm">
        <Group gap="md">
          <Text size="sm" fw={600}>
            {count === 1 ? t("matching.command.selectedOne") : t("matching.command.selected", { count })}
          </Text>
          {kinds.includes("manual_match") && count >= 2 && hand.currencies.length === 1 && (
            <Text size="sm">
              {t("matching.command.difference")}{" "}
              <Text span fw={600}>
                <Amount minor={hand.difference} currency={hand.currency} />
              </Text>
            </Text>
          )}
        </Group>
        <Group gap="xs">
          {kinds.map((k) => (
            <Button key={k} size="compact-sm" variant="light" disabled={!allows(k, items)} onClick={() => {
              setKind(k);
            }}>
              {t(`matching.command.kind.${k}`)}
            </Button>
          ))}
          <Button size="compact-sm" variant="subtle" onClick={selection.clear}>
            {t("matching.command.clear")}
          </Button>
        </Group>
      </Group>
      {kind !== null && (
        <CommandDialog
          opened
          onClose={() => {
            setKind(null);
          }}
          kind={kind}
          title={t(`matching.command.title.${kind}`, { count })}
          matchSetId={matchSetId}
          body={() => ({
            entity_id: entity,
            kind,
            items: items.map((i) => ({ item_id: i.item_id, item_version: i.item_version })),
          })}
          blocked={kind === "manual_match" && hand.refusal !== null}
          note={
            kind === "manual_match" ? (
              <Stack gap={4}>
                {hand.currencies.length > 1 ? (
                  <Text size="sm">{t("matching.command.acrossCurrencies", { currencies: hand.currencies.join(", ") })}</Text>
                ) : (
                  <Text size="sm">
                    {t("matching.command.difference")}{" "}
                    <Text span fw={600}>
                      <Amount minor={hand.difference} currency={hand.currency} />
                    </Text>
                  </Text>
                )}
                {hand.refusal === "oneCurrency" && (
                  <Alert color="red" variant="light" p="xs">
                    {t("matching.command.oneCurrency")}
                  </Alert>
                )}
                {hand.refusal === "beyond" && (
                  <Alert color="red" variant="light" p="xs">
                    {t("matching.command.beyond", { limit: String((limits ?? DEFAULT_MANUAL).max_difference_minor) })}
                  </Alert>
                )}
                {hand.refusal === null && hand.secondPerson && (
                  <Text size="sm" fw={600}>
                    {t("matching.command.secondPerson")}
                  </Text>
                )}
              </Stack>
            ) : null
          }
        />
      )}
    </Paper>
  );
}

/** Approve or decline another person's command, or cancel one's own: with a comment, required to decline. */
function DecideButton({ command, verb }: { command: MatchingCommand; verb: CommandVerb }) {
  const decide = useDecideMatchingCommand();
  const [open, setOpen] = useState(false);
  const [comment, setComment] = useState("");
  const close = () => {
    setOpen(false);
    setComment("");
    decide.reset();
  };
  return (
    <>
      <Button size="compact-sm" variant={verb === "approve" ? "light" : "default"} onClick={() => {
        setOpen(true);
      }}>
        {t(`matching.command.${verb}`)}
      </Button>
      <Modal opened={open} onClose={close} title={t(`matching.command.decide.${verb}`)} closeButtonProps={{ "aria-label": t("app.close") }}>
        <Stack gap="md">
          <Text size="sm">{t(`matching.command.decide.${verb}What`)}</Text>
          {verb !== "cancel" && (
            <Textarea
              id={`decide-comment-${command.command_id}`}
              label={t("matching.command.comment")}
              value={comment}
              maxLength={2000}
              autosize
              minRows={2}
              data-autofocus
              onChange={(event) => {
                setComment(event.currentTarget.value);
              }}
            />
          )}
          {decide.isError && <ProblemNotice error={decide.error} />}
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={close}>
              {t("matching.command.back")}
            </Button>
            <Button
              color={verb === "approve" ? undefined : "red"}
              loading={decide.isPending}
              disabled={verb === "decline" && comment.trim() === ""}
              onClick={() => {
                decide.mutate({ commandId: command.command_id, verb, comment: comment.trim() }, { onSuccess: close });
              }}
            >
              {t(`matching.command.${verb}`)}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}

function CommandActions({ command }: { command: MatchingCommand }) {
  const workspace = useWorkspace();
  const mine = command.requested_by === workspace.me.user_id;
  const decides = command.status === "awaiting_approval" && !mine && workspace.can("matching.approve", command.entity_id);
  const cancels = mine && (command.status === "awaiting_approval" || command.status === "queued");
  if (!decides && !cancels) return null;
  return (
    <Group gap="xs" wrap="nowrap">
      {decides && <DecideButton command={command} verb="approve" />}
      {decides && <DecideButton command={command} verb="decline" />}
      {cancels && <DecideButton command={command} verb="cancel" />}
    </Group>
  );
}

function commandColumns(withSet: boolean): TableColumn<MatchingCommand>[] {
  return [
    {
      key: "command",
      header: t("matching.command.col.command"),
      cell: (c) => (
        <Stack gap={0}>
          <Text size="sm" fw={500}>
            {t(`matching.command.kind.${c.kind}`)}
          </Text>
          {withSet && <span className="column-name">{c.match_set_id}</span>}
        </Stack>
      ),
    },
    {
      key: "items",
      header: t("matching.command.col.items"),
      cell: (c) =>
        c.group_id !== null ? (
          <Anchor component={Link} to={groupPath(c.match_set_id, c.group_id)} size="sm">
            {t("matching.command.inGroup", { group: c.group_id.slice(0, 8) })}
          </Anchor>
        ) : (
          String(c.items.length)
        ),
    },
    {
      key: "difference",
      header: t("matching.command.difference"),
      cell: (c) =>
        c.difference_minor === null || c.currency === null || c.currency === "XXX" ? "–" : (
          <Amount minor={c.difference_minor} currency={c.currency} />
        ),
      numeric: true,
    },
    { key: "by", header: t("matching.command.col.by"), cell: (c) => <PersonName id={c.requested_by} /> },
    { key: "when", header: t("matching.command.col.when"), cell: (c) => formatDateTime(c.requested_at) },
    { key: "status", header: t("matching.command.col.status"), cell: (c) => <CommandStatus status={c.status} /> },
    {
      key: "outcome",
      header: t("matching.command.col.outcome"),
      cell: (c) =>
        c.outcome_reason ??
        c.decision_comment ??
        (c.status === "applied" && c.kind === "manual_match" && c.outcome_group_id !== null ? (
          <Anchor component={Link} to={groupPath(c.match_set_id, c.outcome_group_id)} size="sm">
            {t("matching.command.byHandGroup")}
          </Anchor>
        ) : (
          ""
        )),
    },
    { key: "actions", header: t("matching.command.actions"), cell: (c) => <CommandActions command={c} /> },
  ];
}

function CommandList({ query, label, empty, withSet = false }: {
  query: { entity_id: string; match_set_id?: string; status: readonly MatchingCommandStatus[] };
  label: string;
  empty: string;
  withSet?: boolean;
}) {
  const workspace = useWorkspace();
  const pager = usePager(query);
  const found = useMatchingCommands({ ...query, limit: 25, ...(pager.cursor === undefined ? {} : { cursor: pager.cursor }) });
  if (found.isPending) return <Loading />;
  if (found.isError) return <ProblemNotice error={found.error} />;
  const rows =
    query.status.length === 1 && query.status[0] === "awaiting_approval"
      ? found.data.items.filter((c) => c.requested_by !== workspace.me.user_id) // an approver's queue: not their own
      : found.data.items;
  if (rows.length === 0 && pager.page === 1) return <Empty>{empty}</Empty>;
  return (
    <Stack gap="sm">
      <Paper withBorder radius="md">
        <RecordTable label={label} rows={rows} rowKey={(c) => c.command_id} columns={commandColumns(withSet)} />
      </Paper>
      <Pager pager={pager} nextCursor={found.data.next_cursor ?? null} busy={found.isPlaceholderData} />
    </Stack>
  );
}

/** A match set's commands in the entity: those waiting (for a second person or a run) and those done. */
export function Commands({ matchSetId, entity }: { matchSetId: string; entity: string }) {
  const [tab, setTab] = useState<string | null>("waiting");
  return (
    <Tabs value={tab} onChange={setTab} keepMounted={false}>
      <Tabs.List mb="md">
        <Tabs.Tab value="waiting">{t("matching.command.waiting")}</Tabs.Tab>
        <Tabs.Tab value="done">{t("matching.command.done")}</Tabs.Tab>
      </Tabs.List>
      <Tabs.Panel value="waiting">
        <CommandList
          query={{ entity_id: entity, match_set_id: matchSetId, status: WAITING }}
          label={t("matching.command.waiting")}
          empty={t("matching.command.noneWaiting")}
        />
      </Tabs.Panel>
      <Tabs.Panel value="done">
        <CommandList
          query={{ entity_id: entity, match_set_id: matchSetId, status: DONE }}
          label={t("matching.command.done")}
          empty={t("matching.command.noneDone")}
        />
      </Tabs.Panel>
    </Tabs>
  );
}

/** The commands waiting for a second person in the entity, for the approvals page. */
export function CommandsToApprove({ entity }: { entity: string }) {
  return (
    <CommandList
      query={{ entity_id: entity, status: ["awaiting_approval"] }}
      label={t("approvals.commands")}
      empty={t("approvals.commandsEmpty")}
      withSet
    />
  );
}
