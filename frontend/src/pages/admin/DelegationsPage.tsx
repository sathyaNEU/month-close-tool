// Delegations (Stage 9c): the approval authority you have handed to a colleague, and theirs handed to you, each for
// some entities and dates. A delegate approves on behalf of the delegator, never their own journals, and the
// journal's record says so. Either side, or an access administrator, can end one early.

import { Button, FilterableMultiSelect, Modal, Table, TableBody, TableCell, TableHead, TableHeader, TableRow, Tag, TextInput } from "@carbon/react";
import { Add } from "@carbon/icons-react";
import { useState } from "react";

import { useDelegationChanges, useDelegations } from "../../api/queries";
import type { Delegation, Person } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { PeoplePicker } from "../../components/PeoplePicker";
import { formatDate } from "../../i18n/format";
import { t } from "../../i18n/i18n";

type State = "active" | "upcoming" | "ended" | "revoked";

export function stateOf(d: Delegation, today: string): State {
  if (d.revoked_at !== null) return "revoked";
  if (d.starts_on > today) return "upcoming";
  return d.ends_on < today ? "ended" : "active";
}

const TAG: Record<State, "green" | "blue" | "cool-gray" | "red"> = {
  active: "green",
  upcoming: "blue",
  ended: "cool-gray",
  revoked: "red",
};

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
    <section aria-label={label} className="journal-section">
      <h2 className="section-title">{label}</h2>
      {rows.length === 0 ? (
        <p className="muted">{t("delegations.none")}</p>
      ) : (
        <div className="table-scroll" role="region" aria-label={label} tabIndex={0}>
          <Table size="md" aria-label={label}>
            <TableHead>
              <TableRow>
                <TableHeader>{other === "delegate" ? t("delegations.col.to") : t("delegations.col.from")}</TableHeader>
                <TableHeader>{t("delegations.col.entities")}</TableHeader>
                <TableHeader>{t("delegations.col.from_date")}</TableHeader>
                <TableHeader>{t("delegations.col.to_date")}</TableHeader>
                <TableHeader>{t("delegations.col.state")}</TableHeader>
                <TableHeader>{""}</TableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((d) => {
                const state = stateOf(d, today);
                return (
                  <TableRow key={d.delegation_id}>
                    <TableCell>
                      <PersonName id={d[other]} />
                    </TableCell>
                    <TableCell>{d.entity_ids.join(", ")}</TableCell>
                    <TableCell className="cell-date">{formatDate(d.starts_on)}</TableCell>
                    <TableCell className="cell-date">{formatDate(d.ends_on)}</TableCell>
                    <TableCell>
                      <Tag type={TAG[state]} size="sm">
                        {t(`delegations.state.${state}`)}
                      </Tag>
                    </TableCell>
                    <TableCell>
                      {(state === "active" || state === "upcoming") && (
                        <Button
                          kind="ghost"
                          size="sm"
                          disabled={revoke.isPending}
                          onClick={() => {
                            revoke.mutate(d.delegation_id);
                          }}
                        >
                          {t("delegations.end")}
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
  return (
    <>
      <PageHeader
        title={t("delegations.title")}
        subtitle={t("delegations.intro")}
        actions={
          mayDelegate && (
            <Button
              renderIcon={Add}
              onClick={() => {
                setCreating(true);
              }}
            >
              {t("delegations.new")}
            </Button>
          )
        }
      />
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
  const ready = person !== null && chosen.length > 0 && from !== "" && to !== "" && to >= from;
  return (
    <Modal
      open
      modalHeading={t("delegations.new")}
      primaryButtonText={t("delegations.create")}
      secondaryButtonText={t("journal.confirm.back")}
      primaryButtonDisabled={!ready || delegate.isPending}
      onRequestClose={onClose}
      onRequestSubmit={() => {
        if (person === null) return;
        delegate.mutate(
          { delegate: person.user_id, entity_ids: chosen, starts_on: from, ends_on: to },
          { onSuccess: onClose },
        );
      }}
    >
      <div className="modal-form">
        <p>{t("delegations.newHelp")}</p>
        <PeoplePicker
          id="delegate-person"
          label={t("delegations.to")}
          exclude={[workspace.me.user_id]}
          onChange={setPerson}
        />
        <FilterableMultiSelect<string>
          id="delegate-entities"
          titleText={t("delegations.col.entities")}
          items={entities}
          itemToString={(e) => e ?? ""}
          initialSelectedItems={chosen}
          onChange={({ selectedItems }) => {
            setChosen(selectedItems);
          }}
        />
        <TextInput
          id="delegate-from"
          type="date"
          labelText={t("delegations.col.from_date")}
          value={from}
          onChange={(e) => {
            setFrom(e.target.value);
          }}
        />
        <TextInput
          id="delegate-to"
          type="date"
          labelText={t("delegations.col.to_date")}
          value={to}
          invalid={to !== "" && from !== "" && to < from}
          invalidText={t("delegations.datesBackwards")}
          onChange={(e) => {
            setTo(e.target.value);
          }}
        />
        {delegate.isError && <ProblemNotice error={delegate.error} lowContrast />}
      </div>
    </Modal>
  );
}
