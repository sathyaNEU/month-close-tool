// A page of journals as a table (Stage 9a): the list and the approvals inbox both use it.

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@carbon/react";
import { Link } from "react-router";

import type { JournalSummary } from "../../api/types";
import { PersonName, StatusTag } from "../../components/common";
import { formatAgo, formatDate } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { JournalAmount, journalNumber, levelText, useExponents } from "./shared";

export type JournalColumn = "number" | "date" | "description" | "status" | "amount" | "preparedBy" | "level" | "waiting";

export function JournalTable({ journals, columns, label }: {
  journals: JournalSummary[];
  columns: JournalColumn[];
  label: string;
}) {
  const exponent = useExponents();
  const header: Record<JournalColumn, string> = {
    number: t("journals.col.number"),
    date: t("journals.col.date"),
    description: t("journals.col.description"),
    status: t("journals.col.status"),
    amount: t("journals.col.amount"),
    preparedBy: t("journals.col.preparedBy"),
    level: t("journals.col.level"),
    waiting: t("journals.col.waitingSince"),
  };
  const cell = (j: JournalSummary, column: JournalColumn) => {
    switch (column) {
      case "number":
        return <Link to={`/journals/${j.journal_id}`}>{journalNumber(j)}</Link>;
      case "date":
        return formatDate(j.accounting_date);
      case "description":
        return <span className="cell-description">{j.description}</span>;
      case "status":
        return <StatusTag status={j.status} />;
      case "amount":
        return <JournalAmount journal={j} exponent={exponent} />;
      case "preparedBy":
        return <PersonName id={j.created_by} />;
      case "level":
        return levelText(j);
      case "waiting":
        return j.level_since === null ? "" : formatAgo(j.level_since);
    }
  };
  return (
    <Table size="md" useZebraStyles={false} aria-label={label}>
      <TableHead>
        <TableRow>
          {columns.map((c) => (
            <TableHeader key={c} className={c === "amount" ? "cell-number" : undefined}>
              {header[c]}
            </TableHeader>
          ))}
        </TableRow>
      </TableHead>
      <TableBody>
        {journals.map((j) => (
          <TableRow key={j.journal_id}>
            {columns.map((c) => (
              <TableCell key={c} className={c === "amount" ? "cell-number" : c === "date" ? "cell-date" : undefined}>
                {cell(j, c)}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
