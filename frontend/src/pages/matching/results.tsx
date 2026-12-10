// A match set's results (Stage 15b): its suggestions waiting for a person, its matches, and its open items, in the
// working entity, as the latest run left them, a page at a time. Each group and item opens on a page of its own.
// Stage 15b-2: a person's commands on them (confirm, reject, unmatch, match by hand, hold, release), applied by the
// next run, and the commands waiting or done.

import { Anchor, Badge, Group, Paper, Stack, Tabs, Text } from "@mantine/core";
import { useState } from "react";
import { Link } from "react-router";

import { useMatchingGroups, useMatchingItems } from "../../api/queries";
import type { MatchingGroup, MatchingItem, MatchingTotal } from "../../api/types";
import { Loading, Money, ProblemNotice } from "../../components/common";
import { useWorkspace } from "../../app/workspace";
import { Pager, usePager } from "../../components/Pager";
import { currencyExponent, formatDate, formatDateTime } from "../../i18n/format";
import { type MessageKey, t } from "../../i18n/i18n";
import type { ManualMatchSpec } from "../../matching/spec";
import { Empty, Panel, RecordTable, type TableColumn } from "../../ui/page";
import {
  Commands,
  GroupBulkBar,
  GroupCommands,
  groupSelectColumn,
  selectColumn,
  SelectionBar,
  useGroupPicks,
  useSelection,
} from "./commands";
import { Exceptions } from "./review";

const ITEM_COLOUR: Record<MatchingItem["status"], string> = {
  open: "orange",
  matched: "teal",
  suggested: "blue",
  in_transit: "violet",
  held: "yellow",
  voided: "gray",
};
const GROUP_COLOUR: Record<MatchingGroup["status"], string> = {
  active: "teal",
  confirmed: "teal",
  pending: "blue",
  rejected: "gray",
  superseded: "gray",
  unmatched: "gray",
  broken: "red",
};

export function ItemStatus({ status }: { status: MatchingItem["status"] }) {
  return (
    <Badge color={ITEM_COLOUR[status]} variant="light" radius="sm" tt="none">
      {t(`matching.item.${status}`)}
    </Badge>
  );
}

export function GroupStatus({ status }: { status: MatchingGroup["status"] }) {
  return (
    <Badge color={GROUP_COLOUR[status]} variant="light" radius="sm" tt="none">
      {t(`matching.group.${status}`)}
    </Badge>
  );
}

export function Amount({ minor, currency }: { minor: bigint; currency: string }) {
  return <Money minor={minor} currency={currency} exponent={currencyExponent(currency)} />;
}

export const itemPath = (matchSetId: string, itemId: string) =>
  `/matching/sets/${encodeURIComponent(matchSetId)}/items/${encodeURIComponent(itemId)}`;
export const groupPath = (matchSetId: string, groupId: string) =>
  `/matching/sets/${encodeURIComponent(matchSetId)}/groups/${encodeURIComponent(groupId)}`;

/** What identifies an item to a person: its reference, or else its landing row's identity. */
export function itemName(item: MatchingItem): string {
  return item.reference ?? item.source_key ?? item.item_id;
}

export function itemColumns(matchSetId: string): TableColumn<MatchingItem>[] {
  return [
    { key: "side", header: t("matching.col.side"), cell: (i) => t("matching.set.role", { role: i.role }), width: 90 },
    {
      key: "item",
      header: t("matching.col.item"),
      cell: (i) => (
        <Anchor component={Link} to={itemPath(matchSetId, i.item_id)} className="column-name" size="sm">
          {itemName(i)}
        </Anchor>
      ),
    },
    { key: "date", header: t("matching.col.date"), cell: (i) => formatDate(i.transaction_date) },
    { key: "source", header: t("matching.col.source"), cell: (i) => <span className="column-name">{i.data_source_id}</span> },
    { key: "amount", header: t("matching.col.amount"), cell: (i) => <Amount minor={i.amount_minor} currency={i.currency} />, numeric: true },
    { key: "status", header: t("matching.col.status"), cell: (i) => <ItemStatus status={i.status} /> },
  ];
}

export function groupColumns(matchSetId: string): TableColumn<MatchingGroup>[] {
  return [
    {
      key: "group",
      header: t("matching.col.group"),
      cell: (g) => (
        <Anchor component={Link} to={groupPath(matchSetId, g.group_id)} size="sm">
          {g.rule_id === null ? t(`matching.type.${g.match_type}` as MessageKey) : t("matching.group.byRule", { rule: g.rule_id })}
        </Anchor>
      ),
    },
    { key: "items", header: t("matching.col.items"), cell: (g) => String(g.item_count), numeric: true },
    {
      key: "difference",
      header: t("matching.col.difference"),
      cell: (g) => (g.currency === "XXX" ? "–" : <Amount minor={g.difference_minor} currency={g.currency} />),
      numeric: true,
    },
    { key: "status", header: t("matching.col.status"), cell: (g) => <GroupStatus status={g.status} /> },
    { key: "when", header: t("matching.col.changed"), cell: (g) => formatDateTime(g.updated_at) },
  ];
}

function Totals({ totals }: { totals: MatchingTotal[] }) {
  if (totals.length === 0) return null;
  return (
    <Group gap="lg" px="md" pt="sm">
      {totals.map((total) => (
        <Text key={total.currency} size="sm">
          {t(total.items === 1 ? "matching.results.totalOne" : "matching.results.total", { count: total.items })}{" "}
          <Text span fw={600}>
            <Amount minor={total.amount_minor} currency={total.currency} />
          </Text>
        </Text>
      ))}
    </Group>
  );
}

function Groups({ matchSetId, entity, statuses, label, empty }: {
  matchSetId: string;
  entity: string;
  statuses: readonly string[];
  label: string;
  empty: MessageKey;
}) {
  const columns: TableColumn<MatchingGroup>[] = [
    ...groupColumns(matchSetId),
    {
      key: "actions",
      header: t("matching.command.actions"),
      cell: (g) => <GroupCommands matchSetId={matchSetId} entity={entity} group={g} />,
    },
  ];
  const workspace = useWorkspace();
  const picks = useGroupPicks(); // Stage 15d: groups worked in bulk
  const pager = usePager({ matchSetId, entity, statuses });
  const found = useMatchingGroups(matchSetId, { entity_id: entity, status: statuses, page_size: 25, cursor: pager.cursor });
  if (found.isPending) return <Loading />;
  if (found.isError) return <ProblemNotice error={found.error} />;
  if (found.data.items.length === 0 && pager.page === 1) return <Empty>{t(empty)}</Empty>;
  const bulk = workspace.can("matching.command", entity);
  return (
    <Stack gap="sm">
      <GroupBulkBar matchSetId={matchSetId} entity={entity} picks={picks} />
      <Paper withBorder radius="md">
        <RecordTable
          label={label}
          rows={found.data.items}
          rowKey={(g) => g.group_id}
          columns={bulk ? [groupSelectColumn(picks, found.data.items), ...columns] : columns}
        />
      </Paper>
      <Pager pager={pager} nextCursor={found.data.next_cursor ?? null} busy={found.isPlaceholderData} />
    </Stack>
  );
}

function Items({ matchSetId, entity, statuses, label, empty, kinds, limits }: {
  matchSetId: string;
  entity: string;
  statuses: readonly string[];
  label: string;
  empty: MessageKey;
  kinds: readonly ("manual_match" | "hold" | "release")[]; // what the picked items may be asked
  limits: ManualMatchSpec | undefined;
}) {
  const workspace = useWorkspace();
  const selection = useSelection();
  const pager = usePager({ matchSetId, entity, statuses });
  const found = useMatchingItems(matchSetId, { entity_id: entity, status: statuses, page_size: 25, cursor: pager.cursor });
  const [totals, setTotals] = useState<MatchingTotal[] | null>(null);
  const shown = found.data?.totals ?? null;
  if (shown !== null && shown !== totals) setTotals(shown); // the first page's totals, kept while paging on
  if (found.isPending) return <Loading />;
  if (found.isError) return <ProblemNotice error={found.error} />;
  if (found.data.items.length === 0 && pager.page === 1) return <Empty>{t(empty)}</Empty>;
  const picks = workspace.can("matching.command", entity);
  const columns = [...(picks ? [selectColumn(selection, found.data.items)] : []), ...itemColumns(matchSetId)];
  return (
    <Stack gap="sm">
      <SelectionBar matchSetId={matchSetId} entity={entity} selection={selection} kinds={kinds} limits={limits} />
      <Paper withBorder radius="md">
        <Totals totals={totals ?? []} />
        <RecordTable label={label} rows={found.data.items} rowKey={(i) => i.item_id} columns={columns} />
      </Paper>
      <Pager pager={pager} nextCursor={found.data.next_cursor ?? null} busy={found.isPlaceholderData} />
    </Stack>
  );
}

const SUGGESTIONS = ["pending"] as const;
const MATCHES = ["active", "confirmed"] as const;
const OPEN = ["open", "in_transit"] as const;
const HELD = ["held"] as const;

/** The results panel of a match set's page: suggestions, matches, open and held items in the entity, and the
 * commands people made on them. */
export function Results({ matchSetId, entity, limits }: { matchSetId: string; entity: string; limits?: ManualMatchSpec }) {
  const [tab, setTab] = useState<string | null>("suggestions");
  return (
    <Panel title={t("matching.results.title", { entity })}>
      <Tabs value={tab} onChange={setTab} keepMounted={false}>
        <Tabs.List mb="md">
          <Tabs.Tab value="suggestions">{t("matching.results.suggestions")}</Tabs.Tab>
          <Tabs.Tab value="matches">{t("matching.results.matches")}</Tabs.Tab>
          <Tabs.Tab value="open">{t("matching.results.open")}</Tabs.Tab>
          <Tabs.Tab value="held">{t("matching.results.held")}</Tabs.Tab>
          <Tabs.Tab value="commands">{t("matching.results.commands")}</Tabs.Tab>
          <Tabs.Tab value="exceptions">{t("matching.results.exceptions")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="suggestions">
          <Groups
            matchSetId={matchSetId}
            entity={entity}
            statuses={SUGGESTIONS}
            label={t("matching.results.suggestions")}
            empty="matching.results.noSuggestions"
          />
        </Tabs.Panel>
        <Tabs.Panel value="matches">
          <Groups
            matchSetId={matchSetId}
            entity={entity}
            statuses={MATCHES}
            label={t("matching.results.matches")}
            empty="matching.results.noMatches"
          />
        </Tabs.Panel>
        <Tabs.Panel value="open">
          <Items
            matchSetId={matchSetId}
            entity={entity}
            statuses={OPEN}
            label={t("matching.results.open")}
            empty="matching.results.noOpen"
            kinds={["manual_match", "hold"]}
            limits={limits}
          />
        </Tabs.Panel>
        <Tabs.Panel value="held">
          <Items
            matchSetId={matchSetId}
            entity={entity}
            statuses={HELD}
            label={t("matching.results.held")}
            empty="matching.results.noHeld"
            kinds={["manual_match", "release"]}
            limits={limits}
          />
        </Tabs.Panel>
        <Tabs.Panel value="commands">
          <Commands matchSetId={matchSetId} entity={entity} />
        </Tabs.Panel>
        <Tabs.Panel value="exceptions">
          <Exceptions entity={entity} matchSetId={matchSetId} />
        </Tabs.Panel>
      </Tabs>
    </Panel>
  );
}
