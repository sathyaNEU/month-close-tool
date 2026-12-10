// A group and an item of a match set's results (Stage 15b), in the working entity. A group shows its members as it
// holds them (the version matched, the side, the amount) and each item as it is now; an item shows its fields and
// every move the runs made it, in order.

import { Anchor, Paper, Stack, Text } from "@mantine/core";
import { Link, useParams } from "react-router";

import { useMatchingGroup, useMatchingItemHistory, useMatchingItemLinks } from "../../api/queries";
import type { MatchingItem, MatchingMember, MatchingMove } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { formatDate, formatDateTime, formatPeriod } from "../../i18n/format";
import { type MessageKey, t } from "../../i18n/i18n";
import { Facts, Panel, RecordTable, type Fact } from "../../ui/page";
import { GroupCommands } from "./commands";
import { Comments } from "./review";
import { Amount, GroupStatus, groupPath, ItemStatus, itemName, itemPath } from "./results";
import { MATCHING } from "./shared";

function crumbs(matchSetId: string, label: string) {
  return [
    MATCHING,
    { label: t("nav.matchSets"), to: "/matching/sets" },
    { label: matchSetId, to: `/matching/sets/${encodeURIComponent(matchSetId)}` },
    { label },
  ];
}

export function MatchGroupPage() {
  const { configId = "", groupId = "" } = useParams();
  const workspace = useWorkspace();
  const entity = workspace.entity;
  const found = useMatchingGroup(configId, groupId, entity);
  const title = t("matching.groupPage.title");
  if (entity === undefined) return <PageHeader title={title} subtitle={t("context.pickEntity")} crumbs={crumbs(configId, title)} />;
  if (found.isPending) return <Loading />;
  if (found.isError) return <ProblemNotice error={found.error} />;
  const { group, members } = found.data;
  const facts: Fact[] = [
    { label: t("matching.col.status"), value: <GroupStatus status={group.status} /> },
    {
      label: t("matching.groupPage.how"),
      value: group.rule_id === null ? t(`matching.type.${group.match_type}` as MessageKey) : t("matching.group.byRule", { rule: group.rule_id }),
    },
    { label: t("matching.col.items"), value: String(group.item_count) },
    {
      label: t("matching.col.difference"),
      value: group.currency === "XXX" ? t("matching.groupPage.acrossCurrencies") : <Amount minor={group.difference_minor} currency={group.currency} />,
    },
    { label: t("matching.groupPage.made"), value: formatDateTime(group.created_at) },
    { label: t("matching.col.changed"), value: formatDateTime(group.updated_at) },
    ...(group.reason_code === null ? [] : [{ label: t("matching.groupPage.reason"), value: group.reason_code }]),
  ];
  return (
    <>
      <PageHeader
        title={title}
        subtitle={t("matching.groupPage.subtitle", { group: group.group_id, entity })}
        crumbs={crumbs(configId, title)}
        status={<GroupStatus status={group.status} />}
        actions={<GroupCommands matchSetId={configId} entity={entity} group={group} />}
      />
      <Stack gap="lg">
        <Panel title={t("matching.groupPage.summary")}>
          <Facts items={facts} />
        </Panel>
        <Panel title={t("matching.groupPage.members")}>
          <RecordTable<MatchingMember>
            label={t("matching.groupPage.members")}
            rows={members}
            rowKey={(m) => m.item_id}
            columns={[
              { key: "side", header: t("matching.col.side"), cell: (m) => t("matching.set.role", { role: m.role }), width: 90 },
              {
                key: "item",
                header: t("matching.col.item"),
                cell: (m) => (
                  <Anchor component={Link} to={itemPath(configId, m.item_id)} className="column-name" size="sm">
                    {m.item === null ? m.item_id : itemName(m.item)}
                  </Anchor>
                ),
              },
              { key: "date", header: t("matching.col.date"), cell: (m) => (m.item === null ? "–" : formatDate(m.item.transaction_date)) },
              {
                key: "amount",
                header: t("matching.col.amount"),
                cell: (m) => <Amount minor={m.amount_minor} currency={m.item?.currency ?? group.currency} />,
                numeric: true,
              },
              { key: "version", header: t("matching.col.itemVersion"), cell: (m) => String(m.item_version), numeric: true },
              { key: "now", header: t("matching.groupPage.now"), cell: (m) => (m.item === null ? "–" : <ItemStatus status={m.item.status} />) },
            ]}
          />
        </Panel>
        <Comments matchSetId={configId} entity={entity} on={{ group_id: group.group_id }} />
      </Stack>
    </>
  );
}

const FIELDS = [
  "value_date",
  "reference_2",
  "reference_3",
  "description",
  "counterparty",
  "text_1",
  "text_2",
  "text_3",
  "text_4",
  "text_5",
  "text_6",
  "number_1",
  "number_2",
  "number_3",
  "number_4",
  "date_1",
  "date_2",
] as const;

function itemFacts(item: MatchingItem): Fact[] {
  const shown: Fact[] = [
    { label: t("matching.col.status"), value: <ItemStatus status={item.status} /> },
    { label: t("matching.col.side"), value: t("matching.set.role", { role: item.role }) },
    { label: t("matching.col.source"), value: <span className="column-name">{item.data_source_id}</span> },
    { label: t("matching.col.date"), value: formatDate(item.transaction_date) },
    { label: t("matching.col.amount"), value: <Amount minor={item.amount_minor} currency={item.currency} /> },
    { label: t("matching.itemPage.reference"), value: item.reference ?? "–" },
  ];
  for (const name of FIELDS) {
    const value = item[name];
    if (value === null) continue;
    shown.push({ label: name, value: String(value) });
  }
  shown.push({ label: t("matching.itemPage.identity"), value: <code className="digest">{item.source_key ?? "–"}</code> });
  shown.push({ label: t("matching.col.version"), value: String(item.item_version) });
  return shown;
}

export function MatchItemPage() {
  const { configId = "", itemId = "" } = useParams();
  const workspace = useWorkspace();
  const entity = workspace.entity;
  const found = useMatchingItemHistory(configId, itemId, entity);
  const title = t("matching.itemPage.title");
  if (entity === undefined) return <PageHeader title={title} subtitle={t("context.pickEntity")} crumbs={crumbs(configId, title)} />;
  if (found.isPending) return <Loading />;
  if (found.isError) return <ProblemNotice error={found.error} />;
  const { item, moves } = found.data;
  const held = item.group_id ?? item.suggestion_group_id;
  return (
    <>
      <PageHeader
        title={itemName(item)}
        subtitle={t("matching.itemPage.subtitle", { entity })}
        crumbs={crumbs(configId, itemName(item))}
        status={<ItemStatus status={item.status} />}
      />
      <Stack gap="lg">
        <Panel title={t("matching.itemPage.fields")}>
          <Facts items={itemFacts(item)} />
          {held !== null && (
            <Text size="sm" mt="sm">
              <Anchor component={Link} to={groupPath(configId, held)}>
                {t(item.group_id === null ? "matching.itemPage.suggestion" : "matching.itemPage.group")}
              </Anchor>
            </Text>
          )}
        </Panel>
        <Panel title={t("matching.itemPage.moves")}>
          <Paper withBorder radius="md">
            <RecordTable<MatchingMove>
              label={t("matching.itemPage.moves")}
              rows={moves}
              rowKey={(m) => `${m.run_id}-${String(m.seq)}`}
              columns={[
                { key: "when", header: t("matching.itemPage.when"), cell: (m) => formatDateTime(m.at) },
                {
                  key: "move",
                  header: t("matching.itemPage.move"),
                  cell: (m) =>
                    t("matching.itemPage.fromTo", {
                      from: m.from_status === null ? t("matching.itemPage.new") : t(`matching.item.${m.from_status}` as MessageKey),
                      to: t(`matching.item.${m.to_status}` as MessageKey),
                    }),
                },
                { key: "why", header: t("matching.itemPage.why"), cell: (m) => t(`matching.reason.${m.reason}` as MessageKey) },
                {
                  key: "group",
                  header: t("matching.col.group"),
                  cell: (m) =>
                    m.group_id === null ? (
                      "–"
                    ) : (
                      <Anchor component={Link} to={groupPath(configId, m.group_id)} size="sm">
                        {t("matching.itemPage.open")}
                      </Anchor>
                    ),
                },
              ]}
            />
          </Paper>
        </Panel>
        <HandedOn matchSetId={configId} itemId={item.item_id} entity={entity} />
        <Comments matchSetId={configId} entity={entity} on={{ item_id: item.item_id }} />
      </Stack>
    </>
  );
}

/** What the item was handed on to (Stage 15e-3): reconciling items and journals, and whether each still holds it. */
function HandedOn({ matchSetId, itemId, entity }: { matchSetId: string; itemId: string; entity: string }) {
  const links = useMatchingItemLinks(matchSetId, itemId, entity);
  const title = t("matching.links.title");
  return (
    <Panel title={title}>
      {links.isPending ? (
        <Loading />
      ) : links.isError ? (
        <ProblemNotice error={links.error} />
      ) : links.data.items.length === 0 ? (
        <Text size="sm">{t("matching.links.none")}</Text>
      ) : (
        <Stack gap="xs" component="ul" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {links.data.items.map((link) => (
            <li key={`${link.kind}-${link.ref}`}>
              <Text size="sm" c={link.live ? undefined : "dimmed"}>
                {/* underlined: in a sentence, and dimmed once let go, a link's colour alone doesn't set it apart */}
                {link.kind === "journal" ? (
                  <Anchor component={Link} to={`/journals/${link.ref}`} underline="always">
                    {t("matching.links.journal", { status: t(`status.${link.detail}` as MessageKey) })}
                  </Anchor>
                ) : (
                  <Anchor
                    component={Link}
                    to={`/reconciliations/${link.entity_id}/${link.period ?? ""}/${link.profile_id ?? ""}`}
                    underline="always"
                  >
                    {t("matching.links.reconciliation", {
                      profile: link.profile_id ?? "",
                      period: formatPeriod(link.period ?? ""),
                    })}
                  </Anchor>
                )}
                {" · "}
                {formatDateTime(link.created_at)}
                {!link.live && ` · ${t("matching.links.letGo")}`}
              </Text>
            </li>
          ))}
        </Stack>
      )}
    </Panel>
  );
}
