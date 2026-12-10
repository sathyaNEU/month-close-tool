// A page of journals as a grid (Stage 14): the list, the approvals inbox and an import's journals use it. Sorting and
// filtering work on the page shown; the server's filters (status, preparer, entity, period) choose the page.

import { Anchor } from "@mantine/core";
import { Link } from "react-router";

import type { JournalSummary } from "../../api/types";
import { PersonName } from "../../components/common";
import { formatAgo, formatDate } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { DataGrid, type GridColumn } from "../../ui/DataGrid";
import { StatusBadge } from "../../ui/page";
import { JournalAmount, journalNumber, levelText, useExponents } from "./shared";

export type JournalColumn = "number" | "date" | "description" | "status" | "amount" | "preparedBy" | "level" | "waiting";

export function JournalTable({ journals, columns, label }: {
  journals: JournalSummary[];
  columns: JournalColumn[];
  label: string;
}) {
  const exponent = useExponents();
  const all: Record<JournalColumn, GridColumn<JournalSummary>> = {
    number: {
      colId: "number",
      headerName: t("journals.col.number"),
      valueGetter: (p) => (p.data === undefined ? "" : journalNumber(p.data)),
      cellRenderer: ({ data }: { data?: JournalSummary }) =>
        data === undefined ? null : (
          <Anchor component={Link} to={`/journals/${data.journal_id}`} fw={600} size="sm">
            {journalNumber(data)}
          </Anchor>
        ),
      width: 130,
      pinned: "left",
    },
    date: {
      colId: "date",
      headerName: t("journals.col.date"),
      field: "accounting_date",
      valueFormatter: (p) => (typeof p.value === "string" ? formatDate(p.value) : ""),
      width: 130,
    },
    description: { colId: "description", headerName: t("journals.col.description"), field: "description", flex: 2, minWidth: 240 },
    status: {
      colId: "status",
      headerName: t("journals.col.status"),
      field: "status",
      cellRenderer: ({ data }: { data?: JournalSummary }) =>
        data === undefined ? null : <StatusBadge status={data.status} label={t(`status.${data.status}`)} />,
      width: 175,
    },
    amount: {
      colId: "amount",
      headerName: t("journals.col.amount"),
      field: "total_debit_minor",
      type: "rightAligned",
      cellRenderer: ({ data }: { data?: JournalSummary }) =>
        data === undefined ? null : (
          <span style={{ fontVariantNumeric: "tabular-nums" }}>
            <JournalAmount journal={data} exponent={exponent} />
          </span>
        ),
      width: 150,
    },
    preparedBy: {
      colId: "preparedBy",
      headerName: t("journals.col.preparedBy"),
      field: "created_by",
      cellRenderer: ({ data }: { data?: JournalSummary }) => (data === undefined ? null : <PersonName id={data.created_by} />),
      width: 150,
    },
    level: {
      colId: "level",
      headerName: t("journals.col.level"),
      valueGetter: (p) => (p.data === undefined ? "" : levelText(p.data)),
      width: 130,
    },
    waiting: {
      colId: "waiting",
      headerName: t("journals.col.waitingSince"),
      field: "level_since",
      valueFormatter: (p) => (typeof p.value === "string" ? formatAgo(p.value) : ""),
      width: 150,
    },
  };
  return (
    <DataGrid<JournalSummary>
      rows={journals}
      columns={columns.map((c) => all[c])}
      label={label}
      rowId={(j) => j.journal_id}
    />
  );
}
