// The matching workspace (Stage 15d): a match set's items in the working entity, each side in a grid of its own, side
// by side. A person filters and sorts each side, picks items on both across pages, sees each side's picks and the
// difference a match by hand would leave as they change, and matches by hand, holds or releases them. The workspace
// as it is can be saved as a view, one's own or shared with everyone who reads the match set's results here.

import {
  Anchor,
  Button,
  Checkbox,
  Collapse,
  Group,
  Modal,
  MultiSelect,
  Paper,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { createContext, useContext, useState } from "react";
import { Link, useParams } from "react-router";

import { newId } from "../../api/ids";
import {
  useChangeMatchingView,
  useConfigVersion,
  useConfigVersions,
  useMatchingItems,
  useMatchingViews,
  useRemoveMatchingView,
  useSaveMatchingView,
} from "../../api/queries";
import type { MatchingItem, MatchingTotal, MatchingView, SideView } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { amountInput, currencyExponent, formatDate, parseAmount } from "../../i18n/format";
import { t, type MessageKey } from "../../i18n/i18n";
import { asMatchSet, WORKSPACE_FIELDS, type MatchSetSpec, type Role, type WorkspaceField } from "../../matching/spec";
import { activeFilters, columnsOf, picksBySide, sidesOf, sideQuery, viewOf } from "../../matching/workspace";
import { DataGrid, type GridColumn } from "../../ui/DataGrid";
import { Empty, Panel } from "../../ui/page";
import { SelectionBar, useSelection, type Selection } from "./commands";
import { Amount, ItemStatus, itemName, itemPath } from "./results";
import { HandOff } from "./handoff";
import { MATCHING } from "./shared";

const STATUSES = ["open", "held", "in_transit", "suggested", "matched", "voided"] as const;
const SORTS = ["transaction_date", "amount_minor", "updated_at"] as const;
const DATES = new Set<WorkspaceField>(["transaction_date", "value_date", "date_1", "date_2"]);

/** The picks the grids' check boxes read: AG Grid renders its cells in this page's React tree. */
const Picks = createContext<Selection | null>(null);

function PickCell({ data }: { data?: MatchingItem }) {
  const selection = useContext(Picks);
  if (data === undefined || selection === null) return null;
  return (
    <Checkbox
      aria-label={t("matching.command.select", { item: itemName(data) })}
      checked={selection.picked.has(data.item_id)}
      onChange={() => {
        selection.toggle(data);
      }}
    />
  );
}

function fieldColumn(matchSetId: string, field: WorkspaceField): GridColumn<MatchingItem> {
  const base = { colId: field, headerName: t(`matching.field.${field}` as MessageKey), sortable: false, filter: false };
  if (field === "reference") {
    return {
      ...base,
      minWidth: 160,
      cellRenderer: ({ data }: { data?: MatchingItem }) =>
        data && (
          <Anchor component={Link} to={itemPath(matchSetId, data.item_id)} size="sm" className="column-name">
            {itemName(data)}
          </Anchor>
        ),
    };
  }
  if (field === "amount_minor") {
    return {
      ...base,
      type: "rightAligned",
      minWidth: 140,
      cellRenderer: ({ data }: { data?: MatchingItem }) => data && <Amount minor={data.amount_minor} currency={data.currency} />,
    };
  }
  if (field === "status") {
    return { ...base, width: 130, cellRenderer: ({ data }: { data?: MatchingItem }) => data && <ItemStatus status={data.status} /> };
  }
  if (DATES.has(field)) {
    return { ...base, width: 130, valueGetter: ({ data }) => (data?.[field] ? formatDate(String(data[field])) : "") };
  }
  return { ...base, minWidth: 110, valueGetter: ({ data }) => (data?.[field] ?? "") as string };
}

/** An amount filter, typed in the currency's units and kept in minor units; none when left empty. */
function AmountFilter({ label, minor, currency, onChange }: {
  label: string;
  minor: number | null | undefined;
  currency: string;
  onChange: (minor: number | null) => void;
}) {
  const exponent = currencyExponent(currency || "XXX");
  const shown = minor === undefined || minor === null ? "" : amountInput(BigInt(minor), exponent);
  const [text, setText] = useState(shown);
  const parsed = text.trim() === "" ? null : parseAmount(text, exponent);
  const commit = () => {
    if (text.trim() === "") onChange(null);
    else if (parsed !== null) onChange(Number(parsed));
  };
  return (
    <TextInput
      label={label}
      value={text}
      w={130}
      inputMode="decimal"
      error={text.trim() !== "" && parsed === null ? t("matching.workspace.notAnAmount") : undefined}
      onChange={(event) => {
        setText(event.currentTarget.value);
      }}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") commit();
      }}
    />
  );
}

/** A text filter, applied when it is left or Enter is pressed (not at each key). */
function TextFilter({ label, value, onChange, width = 150, maxLength, type = "text" }: {
  label: string;
  value: string | null | undefined;
  onChange: (value: string | null) => void;
  width?: number;
  maxLength?: number;
  type?: "text" | "date";
}) {
  const [text, setText] = useState(value ?? "");
  const commit = () => {
    onChange(text.trim() === "" ? null : text.trim());
  };
  return (
    <TextInput
      label={label}
      type={type}
      value={text}
      w={width}
      {...(maxLength === undefined ? {} : { maxLength })}
      onChange={(event) => {
        setText(event.currentTarget.value);
        if (type === "date") onChange(event.currentTarget.value === "" ? null : event.currentTarget.value);
      }}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") commit();
      }}
    />
  );
}

/** One side: its filters, its items a page at a time with the totals of what the filters find, and its picks. */
function SidePanel({ matchSetId, entity, spec, side, onChange, picks }: {
  matchSetId: string;
  entity: string;
  spec: MatchSetSpec;
  side: SideView;
  onChange: (side: SideView) => void;
  picks: boolean;
}) {
  const role = side.role;
  const source = spec.sources.find((s) => s.role === role)?.source_id ?? "";
  const pager = usePager({ matchSetId, entity, side });
  const found = useMatchingItems(matchSetId, sideQuery(side, entity, pager.cursor));
  const [totals, setTotals] = useState<MatchingTotal[] | null>(null);
  const first = found.data?.totals ?? null;
  if (first !== null && first !== totals) setTotals(first); // the first page's, kept while paging on
  const columns = columnsOf(side, spec);
  const label = t("matching.workspace.side", { role });
  const [showFilters, { toggle: toggleFilters }] = useDisclosure(false);
  const [showColumns, { toggle: toggleColumns }] = useDisclosure(false);
  const active = activeFilters(side);
  const filtering = active > 0;
  const set = (change: Partial<SideView>) => {
    onChange({ ...side, ...change });
  };
  const grid: GridColumn<MatchingItem>[] = [
    ...(picks
      ? [{ colId: "pick", headerName: "", width: 56, sortable: false, filter: false, resizable: false, cellRenderer: PickCell }]
      : []),
    ...columns.map((field) => fieldColumn(matchSetId, field)),
  ];
  return (
    <Panel title={label} action={<Text size="sm" c="dimmed" className="column-name">{source}</Text>}>
      <Stack gap="sm">
        <Group gap="sm" align="flex-end">
          <Select
            label={t("matching.workspace.sort")}
            data={SORTS.map((s) => ({ value: s, label: t(`matching.workspace.sortBy.${s}`) }))}
            value={side.sort}
            allowDeselect={false}
            w={170}
            onChange={(value) => {
              if (value !== null) set({ sort: value });
            }}
          />
          <Switch
            label={t("matching.workspace.descending")}
            checked={side.descending}
            mb={8}
            onChange={(event) => {
              set({ descending: event.currentTarget.checked });
            }}
          />
          <Button variant={filtering ? "light" : "default"} aria-expanded={showFilters} onClick={toggleFilters}>
            {active === 0 ? t("matching.workspace.filters") : t("matching.workspace.filtersOn", { count: active })}
          </Button>
          <Button variant="default" aria-expanded={showColumns} onClick={toggleColumns}>
            {t("matching.workspace.columns")}
          </Button>
        </Group>
        <Collapse expanded={showFilters}>
          <Group gap="sm" align="flex-end">
            <MultiSelect
              label={t("matching.workspace.statuses")}
              data={STATUSES.map((s) => ({ value: s, label: t(`matching.item.${s}`) }))}
              value={side.statuses ?? []}
              w={220}
              onChange={(value) => {
                set({ statuses: value });
              }}
            />
            <TextFilter
              label={t("matching.workspace.currency")}
              value={side.currency}
              width={90}
              maxLength={3}
              onChange={(value) => {
                set({ currency: value === null ? null : value.toUpperCase() });
              }}
            />
            <TextFilter label={t("matching.workspace.from")} type="date" value={side.from_date} width={150} onChange={(value) => {
              set({ from_date: value });
            }} />
            <TextFilter label={t("matching.workspace.to")} type="date" value={side.to_date} width={150} onChange={(value) => {
              set({ to_date: value });
            }} />
            <AmountFilter label={t("matching.workspace.minAmount")} minor={side.min_amount} currency={side.currency ?? ""} onChange={(value) => {
              set({ min_amount: value });
            }} />
            <AmountFilter label={t("matching.workspace.maxAmount")} minor={side.max_amount} currency={side.currency ?? ""} onChange={(value) => {
              set({ max_amount: value });
            }} />
            <TextFilter label={t("matching.workspace.reference")} value={side.reference} onChange={(value) => {
              set({ reference: value });
            }} />
          </Group>
        </Collapse>
        <Collapse expanded={showColumns}>
          <MultiSelect
            label={t("matching.workspace.shownColumns")}
            data={WORKSPACE_FIELDS.map((f) => ({ value: f, label: t(`matching.field.${f}` as MessageKey) }))}
            value={columns}
            onChange={(value) => {
              set({ columns: value });
            }}
          />
        </Collapse>
        {found.isPending ? (
          <Loading />
        ) : found.isError ? (
          <ProblemNotice error={found.error} />
        ) : found.data.items.length === 0 && pager.page === 1 ? (
          <Empty>{t("matching.workspace.none")}</Empty>
        ) : (
          <>
            {totals !== null && totals.length > 0 && (
              <Group gap="lg">
                {totals.map((total) => (
                  <Text key={total.currency} size="sm">
                    {t(total.items === 1 ? "matching.results.totalOne" : "matching.results.total", { count: total.items })}{" "}
                    <Text span fw={600}>
                      <Amount minor={total.amount_minor} currency={total.currency} />
                    </Text>
                  </Text>
                ))}
              </Group>
            )}
            <DataGrid<MatchingItem>
              rows={found.data.items}
              columns={grid}
              label={t("matching.workspace.items", { role })}
              rowId={(item) => item.item_id}
              height={460}
            />
            <Pager pager={pager} nextCursor={found.data.next_cursor ?? null} busy={found.isPlaceholderData} label={label} />
          </>
        )}
      </Stack>
    </Panel>
  );
}

/** Each side's picks, and the commands on them. */
function PicksBar({ matchSetId, entity, spec, selection }: {
  matchSetId: string;
  entity: string;
  spec: MatchSetSpec;
  selection: Selection;
}) {
  const picked = [...selection.picked.values()];
  if (picked.length === 0) return null;
  const sides = picksBySide(picked, spec.sources.map((s) => s.role));
  return (
    <Paper withBorder radius="md" p="sm" shadow="sm" style={{ position: "sticky", bottom: 8, zIndex: 3 }}>
      <Stack gap="xs">
        <Group gap="xl" aria-label={t("matching.workspace.picked")} role="group">
          {sides.map((side) => (
            <Text key={side.role} size="sm">
              {t("matching.workspace.sidePicks", { role: side.role, count: side.count })}
              {side.totals.map((total) => (
                <Text span fw={600} key={total.currency} ml="xs">
                  <Amount minor={total.amount} currency={total.currency} />
                </Text>
              ))}
            </Text>
          ))}
        </Group>
        <SelectionBar
          matchSetId={matchSetId}
          entity={entity}
          selection={selection}
          kinds={["manual_match", "hold", "release"]}
          limits={spec.manual_match}
        />
        <HandOff matchSetId={matchSetId} entity={entity} picked={picked} onDone={selection.clear} />
      </Stack>
    </Paper>
  );
}

/** The saved views: pick one to apply it; save the workspace as it is; change or remove one's own. */
function Views({ matchSetId, entity, sides, applied, onApply }: {
  matchSetId: string;
  entity: string;
  sides: SideView[];
  applied: MatchingView | null;
  onApply: (view: MatchingView | null) => void;
}) {
  const workspace = useWorkspace();
  const views = useMatchingViews(matchSetId, entity);
  const save = useSaveMatchingView(matchSetId);
  const change = useChangeMatchingView(matchSetId);
  const remove = useRemoveMatchingView(matchSetId);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [shared, setShared] = useState(false);
  const [key, setKey] = useState(newId);
  const mayShare = workspace.can("matching.command", entity) || workspace.can("matching.approve", entity);
  const mine = applied !== null && applied.owner === workspace.me.user_id;
  const items = views.data?.items ?? [];
  const close = () => {
    setOpen(false);
    setName("");
    setShared(false);
    setKey(newId());
    save.reset();
  };
  return (
    <Group gap="xs" align="flex-end">
      <Select
        label={t("matching.workspace.view")}
        placeholder={t("matching.workspace.noView")}
        data={items.map((v) => ({
          value: v.view_id,
          label: v.owner === workspace.me.user_id ? v.name : t("matching.workspace.theirView", { name: v.name, owner: v.owner }),
        }))}
        value={applied?.view_id ?? null}
        clearable
        w={260}
        onChange={(value) => {
          onApply(items.find((v) => v.view_id === value) ?? null);
        }}
      />
      <Button variant="default" onClick={() => {
        setOpen(true);
      }}>
        {t("matching.workspace.saveView")}
      </Button>
      {mine && (
        <>
          <Button
            variant="default"
            loading={change.isPending}
            onClick={() => {
              change.mutate(
                { view: applied, change: { name: applied.name, shared: applied.shared, spec: viewOf(sides) } },
                { onSuccess: onApply },
              );
            }}
          >
            {t("matching.workspace.updateView")}
          </Button>
          <Button
            variant="subtle"
            color="red"
            loading={remove.isPending}
            onClick={() => {
              remove.mutate(applied, {
                onSuccess: () => {
                  onApply(null);
                },
              });
            }}
          >
            {t("matching.workspace.removeView")}
          </Button>
        </>
      )}
      {(change.isError || remove.isError) && <ProblemNotice error={change.error ?? remove.error} />}
      <Modal opened={open} onClose={close} title={t("matching.workspace.saveTitle")} closeButtonProps={{ "aria-label": t("app.close") }}>
        <Stack gap="md">
          <Text size="sm">{t("matching.workspace.saveWhat")}</Text>
          <TextInput
            label={t("matching.workspace.viewName")}
            value={name}
            maxLength={100}
            data-autofocus
            onChange={(event) => {
              setName(event.currentTarget.value);
            }}
          />
          {mayShare && (
            <Checkbox
              label={t("matching.workspace.share")}
              checked={shared}
              onChange={(event) => {
                setShared(event.currentTarget.checked);
              }}
            />
          )}
          {save.isError && <ProblemNotice error={save.error} />}
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={close}>
              {t("matching.command.back")}
            </Button>
            <Button
              loading={save.isPending}
              disabled={name.trim() === ""}
              onClick={() => {
                save.mutate(
                  { view: { entity_id: entity, name: name.trim(), shared, spec: viewOf(sides) }, key },
                  {
                    onSuccess: (view) => {
                      onApply(view);
                      close();
                    },
                  },
                );
              }}
            >
              {t("matching.workspace.save")}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Group>
  );
}

function Workspace({ matchSetId, entity, spec }: { matchSetId: string; entity: string; spec: MatchSetSpec }) {
  const workspace = useWorkspace();
  const roles: Role[] = spec.sources.map((s) => s.role);
  const [sides, setSides] = useState<SideView[]>(() => sidesOf(undefined, roles));
  const [applied, setApplied] = useState<MatchingView | null>(null);
  const [opened, setOpened] = useState(0); // a view applied opens each side's filters afresh
  const selection = useSelection();
  const picks = workspace.can("matching.command", entity);
  return (
    <Picks.Provider value={selection}>
      <Stack gap="lg">
        <Views
          matchSetId={matchSetId}
          entity={entity}
          sides={sides}
          applied={applied}
          onApply={(view) => {
            setApplied(view);
            setSides(sidesOf(view?.spec, roles));
            setOpened((n) => n + 1);
          }}
        />
        <SimpleGrid cols={{ base: 1, xl: Math.min(roles.length, 2) }} spacing="lg">
          {sides.map((side) => (
            <SidePanel
              key={`${side.role}-${String(opened)}`}
              matchSetId={matchSetId}
              entity={entity}
              spec={spec}
              side={side}
              picks={picks}
              onChange={(next) => {
                setSides(sides.map((s) => (s.role === next.role ? next : s)));
              }}
            />
          ))}
        </SimpleGrid>
        {picks && <PicksBar matchSetId={matchSetId} entity={entity} spec={spec} selection={selection} />}
      </Stack>
    </Picks.Provider>
  );
}

export function WorkspacePage() {
  const { configId = "" } = useParams();
  const workspace = useWorkspace();
  const versions = useConfigVersions("match-sets", configId);
  const active = versions.data?.items.find((v) => v.status === "active");
  const version = useConfigVersion("match-sets", configId, active?.version);
  const entity = workspace.entity;
  const crumbs = [MATCHING, { label: t("nav.matchSets"), to: "/matching/sets" }, { label: configId, to: `/matching/sets/${configId}` }];
  const title = t("matching.workspace.title");
  if (entity === undefined) return <PageHeader title={title} subtitle={t("context.pickEntity")} crumbs={crumbs} />;
  if (!workspace.can("matching.read", entity)) {
    return <PageHeader title={title} subtitle={t("matching.runs.notAllowed")} crumbs={crumbs} />;
  }
  if (versions.isPending || (active !== undefined && version.isPending)) return <Loading />;
  if (versions.isError) return <ProblemNotice error={versions.error} />;
  if (version.isError) return <ProblemNotice error={version.error} />;
  if (version.data === undefined) return <PageHeader title={title} subtitle={t("matching.set.notActive")} crumbs={crumbs} />;
  const spec = asMatchSet(version.data.spec);
  return (
    <>
      <PageHeader
        title={title}
        subtitle={t("matching.workspace.intro", { name: spec.name, entity })}
        crumbs={crumbs}
        actions={
          <Button variant="default" component={Link} to={`/matching/sets/${configId}`}>
            {t("matching.workspace.back")}
          </Button>
        }
      />
      <Workspace matchSetId={configId} entity={entity} spec={spec} />
    </>
  );
}
