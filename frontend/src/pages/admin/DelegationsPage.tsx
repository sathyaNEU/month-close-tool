// Delegations (Stage 9c; Closewise's design since Stage 14): the approval authority you have handed to a colleague, and
// theirs handed to you, each for some entities and dates. A delegate approves on behalf of the delegator, never their
// own journals, and the journal's record says so. Either side, or an access administrator, can end one early.

import { Add } from "@carbon/icons-react";
import { Badge, Button, Group, Modal, MultiSelect, Stack, Text, TextInput } from "@mantine/core";
import { useState } from "react";

import { useDelegationChanges, useDelegations } from "../../api/queries";
import type { Delegation, Person } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { PeoplePicker } from "../../components/PeoplePicker";
import { formatDate } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Panel, RecordTable, type Crumb } from "../../ui/page";

const CRUMBS: Crumb[] = [{ label: t("nav.module.journals") }, { label: t("delegations.title") }];

type State = "active" | "upcoming" | "ended" | "revoked";

export function stateOf(d: Delegation, today: string): State {
  if (d.revoked_at !== null) return "revoked";
  if (d.starts_on > today) return "upcoming";
  return d.ends_on < today ? "ended" : "active";
}

const COLOUR: Record<State, string> = { active: "teal", upcoming: "blue", ended: "gray", revoked: "red" };

export function DelegationsPage() {
  const workspace = useWorkspace();
  const pager = usePager({}); // Stage 12a: newest first, a page at a time
  const delegations = useDelegations(pager.cursor);
  const { revoke } = useDelegationChanges();
  const [creating, setCreating] = useState(false);
  const me = workspace.me.user_id;
  const mayDelegate = workspace.can("journal.delegate");
  const today = new Date().toISOString().slice(0, 10);
  const items = delegations.data?.items ?? [];
  const table = (rows: Delegation[], label: string, other: "delegate" | "delegator") => (
    <Panel title={label}>
      {rows.length === 0 ? (
        <Empty>{t("delegations.none")}</Empty>
      ) : (
        <RecordTable
          label={label}
          rows={rows}
          rowKey={(d) => d.delegation_id}
          columns={[
            {
              key: "who",
              header: other === "delegate" ? t("delegations.col.to") : t("delegations.col.from"),
              cell: (d) => <PersonName id={d[other]} />,
            },
            { key: "entities", header: t("delegations.col.entities"), cell: (d) => d.entity_ids.join(", ") },
            { key: "from", header: t("delegations.col.from_date"), cell: (d) => formatDate(d.starts_on) },
            { key: "to", header: t("delegations.col.to_date"), cell: (d) => formatDate(d.ends_on) },
            {
              key: "state",
              header: t("delegations.col.state"),
              cell: (d) => {
                const state = stateOf(d, today);
                return (
                  <Badge color={COLOUR[state]} variant="light" radius="sm" tt="none">
                    {t(`delegations.state.${state}`)}
                  </Badge>
                );
              },
            },
            {
              key: "end",
              header: "",
              cell: (d) => {
                const state = stateOf(d, today);
                return (
                  (state === "active" || state === "upcoming") && (
                    <Button
                      variant="subtle"
                      color="red"
                      size="compact-sm"
                      disabled={revoke.isPending}
                      onClick={() => {
                        revoke.mutate(d.delegation_id);
                      }}
                    >
                      {t("delegations.end")}
                    </Button>
                  )
                );
              },
            },
          ]}
        />
      )}
    </Panel>
  );
  return (
    <>
      <PageHeader
        title={t("delegations.title")}
        subtitle={t("delegations.intro")}
        crumbs={CRUMBS}
        actions={
          mayDelegate && (
            <Button
              leftSection={<Add size={16} />}
              onClick={() => {
                setCreating(true);
              }}
            >
              {t("delegations.new")}
            </Button>
          )
        }
      />
      <Stack gap="lg">
        {revoke.isError && <ProblemNotice error={revoke.error} />}
        {delegations.isPending ? (
          <Loading />
        ) : delegations.isError ? (
          <ProblemNotice error={delegations.error} onRetry={() => void delegations.refetch()} />
        ) : (
          <>
            {table(items.filter((d) => d.delegator === me), t("delegations.given"), "delegate")}
            {table(items.filter((d) => d.delegate === me), t("delegations.received"), "delegator")}
            <Pager pager={pager} nextCursor={delegations.data.next_cursor} busy={delegations.isPlaceholderData} />
          </>
        )}
      </Stack>
      {creating && (
        <Delegate
          onClose={() => {
            setCreating(false);
          }}
        />
      )}
    </>
  );
}

function Delegate({ onClose }: { onClose: () => void }) {
  const workspace = useWorkspace();
  const { delegate } = useDelegationChanges();
  const entities = workspace.entitiesWhere("journal.delegate");
  const [person, setPerson] = useState<Person | null>(null);
  const [chosen, setChosen] = useState<string[]>(entities.length === 1 ? entities : []);
  const today = new Date().toISOString().slice(0, 10);
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const backwards = to !== "" && from !== "" && to < from;
  const ready = person !== null && chosen.length > 0 && from !== "" && to !== "" && !backwards;
  return (
    <Modal opened onClose={onClose} title={t("delegations.new")} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      <Stack gap="md">
        <Text size="sm">{t("delegations.newHelp")}</Text>
        <PeoplePicker
          id="delegate-person"
          label={t("delegations.to")}
          exclude={[workspace.me.user_id]}
          onChange={setPerson}
        />
        <MultiSelect
          id="delegate-entities"
          label={t("delegations.col.entities")}
          data={entities}
          value={chosen}
          searchable
          comboboxProps={{ withinPortal: true }}
          onChange={setChosen}
        />
        <Group grow gap="md">
          <TextInput
            id="delegate-from"
            type="date"
            label={t("delegations.col.from_date")}
            value={from}
            onChange={(event) => {
              setFrom(event.currentTarget.value);
            }}
          />
          <TextInput
            id="delegate-to"
            type="date"
            label={t("delegations.col.to_date")}
            value={to}
            error={backwards ? t("delegations.datesBackwards") : undefined}
            onChange={(event) => {
              setTo(event.currentTarget.value);
            }}
          />
        </Group>
        {delegate.isError && <ProblemNotice error={delegate.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            disabled={!ready}
            loading={delegate.isPending}
            onClick={() => {
              if (person === null) return;
              delegate.mutate(
                { delegate: person.user_id, entity_ids: chosen, starts_on: from, ends_on: to },
                { onSuccess: onClose },
              );
            }}
          >
            {t("delegations.create")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
