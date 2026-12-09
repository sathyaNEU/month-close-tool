// Journals (Stage 9a): every journal in the caller's entities, filtered, a page at a time.

import { Button, Checkbox, Select, SelectItem, TableContainer, TableToolbar, TableToolbarContent } from "@carbon/react";
import { Add, DocumentImport } from "@carbon/icons-react";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { useJournals } from "../../api/queries";
import type { JournalStatus } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import { JournalTable } from "./JournalTable";

const STATUSES: JournalStatus[] = ["draft", "pending_approval", "approved", "posting", "posted", "erp_confirmed", "cancelled"];
const PAGE = 50;

export function JournalList() {
  const workspace = useWorkspace();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const mine = params.get("mine") === "true";
  const filters = { entity: workspace.entity, period: workspace.period, status, mine };
  const [paging, setPaging] = useState<{ filters: string; cursors: string[] }>({ filters: "", cursors: [] });
  const key = JSON.stringify(filters);
  const cursors = paging.filters === key ? paging.cursors : []; // a change of filters starts again at page one
  const journals = useJournals({
    entity_id: workspace.entity,
    period: workspace.period,
    status: status === "" ? undefined : status,
    mine: mine || undefined,
    limit: PAGE,
    cursor: cursors.at(-1),
  });
  const setFilter = (name: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value === null || value === "") next.delete(name);
    else next.set(name, value);
    setParams(next, { replace: true });
  };
  const canPrepare = workspace.entitiesWhere("journal.prepare").length > 0;
  return (
    <>
      <PageHeader
        title={t("journals.title")}
        actions={
          canPrepare && (
            <>
              <Button
                kind="tertiary"
                renderIcon={DocumentImport}
                onClick={() => {
                  void navigate("/journals/import");
                }}
              >
                {t("journals.import")}
              </Button>
              <Button
                renderIcon={Add}
                onClick={() => {
                  void navigate("/journals/new");
                }}
              >
                {t("nav.newJournal")}
              </Button>
            </>
          )
        }
      />
      <TableContainer aria-busy={journals.isFetching}>
        <TableToolbar aria-label={t("journals.title")}>
          <TableToolbarContent className="journal-filters">
            <Select
              id="journal-status"
              labelText={t("journals.filter.status")}
              inline
              size="sm"
              value={status}
              onChange={(e) => {
                setFilter("status", e.target.value);
              }}
            >
              <SelectItem value="" text={t("journals.filter.anyStatus")} />
              {STATUSES.map((s) => (
                <SelectItem key={s} value={s} text={t(`status.${s}`)} />
              ))}
            </Select>
            <Checkbox
              id="journal-mine"
              labelText={t("journals.filter.mine")}
              checked={mine}
              onChange={(_event, { checked }) => {
                setFilter("mine", checked ? "true" : null);
              }}
            />
          </TableToolbarContent>
        </TableToolbar>
        {journals.isPending ? (
          <Loading />
        ) : journals.isError ? (
          <ProblemNotice error={journals.error} onRetry={() => void journals.refetch()} />
        ) : journals.data.items.length === 0 ? (
          <p className="empty-state">{t("journals.empty")}</p>
        ) : (
          <JournalTable
            journals={journals.data.items}
            label={t("journals.title")}
            columns={["number", "date", "description", "status", "amount", "preparedBy", "level"]}
          />
        )}
      </TableContainer>
      <nav className="pager" aria-label={t("journals.page", { page: cursors.length + 1 })}>
        <Button
          kind="ghost"
          size="sm"
          disabled={cursors.length === 0}
          onClick={() => {
            setPaging({ filters: key, cursors: cursors.slice(0, -1) });
          }}
        >
          {t("journals.previous")}
        </Button>
        <span className="pager__page">{t("journals.page", { page: cursors.length + 1 })}</span>
        <Button
          kind="ghost"
          size="sm"
          disabled={!journals.data?.next_cursor || journals.isPlaceholderData}
          onClick={() => {
            const next = journals.data?.next_cursor;
            if (next) setPaging({ filters: key, cursors: [...cursors, next] });
          }}
        >
          {t("journals.next")}
        </Button>
      </nav>
    </>
  );
}
