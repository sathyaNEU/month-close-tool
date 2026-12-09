// Journal imports (Stage 9b): a CSV file or an Excel workbook of journals, created together or not at all. A file with
// problems creates nothing, and the page lists each problem where the file has it, by line and column. Every import
// is recorded, rejected ones too, and its record has a page of its own.

import {
  Breadcrumb,
  BreadcrumbItem,
  Button,
  FileUploaderButton,
  InlineNotification,
  Select,
  SelectItem,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  Tile,
} from "@carbon/react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { newId } from "../../api/ids";
import { isApiError, type Problem } from "../../api/problem";
import { useImportJournals, useJournalImport, useJournals, usePeriods, useSetup } from "../../api/queries";
import type { ImportIssue, JournalImport } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t, type MessageKey } from "../../i18n/i18n";
import { columnsFor, inFileOrder, MAX_BYTES, OPTIONAL, REQUIRED, sameFile, startingFile } from "./importModel";
import { JournalTable } from "./JournalTable";
import { journalNumber } from "./shared";

interface Chosen {
  file: File;
  key: string; // made when the file is chosen: sending this choice again replays its answer
}

type Rejected = Problem & { import_id?: string; rows?: number };

function rejectedImport(error: unknown): Rejected | undefined {
  return isApiError(error) && error.status === 422 && error.problem.issues !== undefined ? error.problem : undefined;
}

export function ImportPage() {
  const workspace = useWorkspace();
  const periods = usePeriods();
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  if (entity === undefined) return <PageHeader title={t("imports.title")} subtitle={t("context.pickEntity")} />;
  if (!workspace.can("journal.prepare", entity)) {
    return <PageHeader title={t("imports.title")} subtitle={t("imports.notAllowed", { entity })} />;
  }
  return <Importer key={entity} entity={entity} />;
}

function Importer({ entity }: { entity: string }) {
  const importing = useImportJournals(entity);
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [tooBig, setTooBig] = useState(false);
  const [imported, setImported] = useState<File[]>([]);
  const choose = (file: File | undefined) => {
    if (file === undefined) return;
    importing.reset();
    setTooBig(file.size > MAX_BYTES);
    setChosen(file.size > MAX_BYTES ? null : { file, key: newId() });
  };
  const again = chosen !== null && imported.some((file) => sameFile(file, chosen.file));
  const rejected = rejectedImport(importing.error);
  return (
    <>
      <PageHeader
        title={t("imports.title")}
        subtitle={t("imports.intro", { entity })}
        actions={
          <Link to="/journals" className="page-header__link">
            {t("imports.toJournals")}
          </Link>
        }
      />
      <Tile className="import-form">
        <div className="import-form__row">
          <FileUploaderButton
            labelText={t("imports.choose")}
            buttonKind="tertiary"
            size="md"
            accept={[".csv", ".xlsx"]}
            disableLabelChanges
            disabled={importing.isPending}
            onChange={(event: React.ChangeEvent<HTMLInputElement>) => {
              choose(event.target.files?.[0]);
            }}
          />
          <Button
            disabled={chosen === null || importing.isPending}
            onClick={() => {
              if (chosen === null) return;
              importing.mutate(chosen, {
                onSuccess: () => {
                  setImported((files) => [...files, chosen.file]);
                },
              });
            }}
          >
            {importing.isPending ? t("imports.importing") : t("imports.import")}
          </Button>
        </div>
        <p className="helper" aria-live="polite">
          {chosen === null
            ? t("imports.chooseHelp")
            : t("imports.chosen", { name: chosen.file.name, size: Math.max(1, Math.ceil(chosen.file.size / 1024)) })}
        </p>
        {tooBig && <InlineNotification kind="error" title={t("imports.tooBig")} hideCloseButton lowContrast />}
        {again && !importing.isSuccess && (
          <InlineNotification kind="warning" title={t("imports.again")} hideCloseButton lowContrast />
        )}
      </Tile>
      {importing.isSuccess && <Created entity={entity} result={importing.data} />}
      {rejected !== undefined ? (
        <Issues title={t("imports.rejected.title")} detail={t("imports.rejected.detail")} issues={rejected.issues ?? []} importId={rejected.import_id} />
      ) : (
        importing.isError && <ProblemNotice error={importing.error} />
      )}
      <FileHelp entity={entity} />
    </>
  );
}

function Created({ entity, result }: { entity: string; result: JournalImport }) {
  return (
    <section aria-labelledby="import-created" className="import-result">
      <InlineNotification
        kind="success"
        title={t("imports.created.title", { count: result.journals.length })}
        subtitle={t("imports.created.detail")}
        hideCloseButton
        lowContrast
      />
      <h2 id="import-created" className="section-title">
        {t("imports.created.list")}
      </h2>
      <ul className="import-result__journals">
        {result.journals.map((j) => (
          <li key={j.journal_id}>
            <Link to={`/journals/${j.journal_id}`}>{journalNumber({ entity_id: entity, number: j.number })}</Link>
          </li>
        ))}
      </ul>
      <p className="muted">
        <Link to={`/journals/imports/${result.import_id}`}>{t("imports.record.link")}</Link>
      </p>
    </section>
  );
}

/** The problems in a file, where the file has them. */
function Issues({ title, detail, issues, importId }: {
  title: string;
  detail: string;
  issues: ImportIssue[];
  importId?: string | undefined;
}) {
  const ordered = inFileOrder(issues);
  return (
    <section aria-labelledby="import-issues" className="import-result">
      <InlineNotification kind="error" title={title} subtitle={detail} hideCloseButton lowContrast />
      <h2 id="import-issues" className="section-title">
        {t("imports.issues", { count: ordered.length })}
      </h2>
      <TableContainer>
        <div className="table-scroll" role="region" aria-labelledby="import-issues" tabIndex={0}>
          <Table size="sm" aria-labelledby="import-issues">
            <TableHead>
              <TableRow>
                <TableHeader className="cell-number">{t("imports.col.line")}</TableHeader>
                <TableHeader>{t("imports.col.column")}</TableHeader>
                <TableHeader>{t("imports.col.problem")}</TableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {ordered.map((issue, i) => (
                <TableRow key={`${issue.path}-${issue.code}-${String(i)}`}>
                  <TableCell className="cell-number">{issue.line ?? t("imports.wholeFile")}</TableCell>
                  <TableCell>
                    {issue.column === null ? "" : <code className="column-name">{issue.column}</code>}
                  </TableCell>
                  <TableCell className="prewrap">{issue.message}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </TableContainer>
      {importId !== undefined && (
        <p className="muted">
          <Link to={`/journals/imports/${importId}`}>{t("imports.record.link")}</Link>
        </p>
      )}
    </section>
  );
}

/** What goes in the file, and a file to start from for one of the entity's templates. */
function FileHelp({ entity }: { entity: string }) {
  const setup = useSetup(entity);
  const templates = setup.data?.templates.map((tv) => tv.template) ?? [];
  const [templateId, setTemplateId] = useState<string>("");
  const template = templates.find((tp) => tp.template_id === templateId) ?? templates[0];
  const described: [string, boolean][] = [...REQUIRED.map((c) => [c, true] as [string, boolean]), ...OPTIONAL.map((c) => [c, false] as [string, boolean])];
  return (
    <section aria-labelledby="import-help" className="import-help">
      <h2 id="import-help" className="section-title">
        {t("imports.help.title")}
      </h2>
      <p>{t("imports.help.intro")}</p>
      <TableContainer>
        <Table size="sm" aria-labelledby="import-help">
          <TableHead>
            <TableRow>
              <TableHeader>{t("imports.help.column")}</TableHeader>
              <TableHeader>{t("imports.help.needed")}</TableHeader>
              <TableHeader>{t("imports.help.holds")}</TableHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {described.map(([column, required]) => (
              <TableRow key={column}>
                <TableCell>
                  <code className="column-name">{column}</code>
                </TableCell>
                <TableCell>{required ? t("imports.help.required") : t("imports.help.optional")}</TableCell>
                <TableCell>{t(`imports.column.${column}` as MessageKey)}</TableCell>
              </TableRow>
            ))}
            <TableRow>
              <TableCell>
                <code className="column-name">header:…, dim:…, value:…</code>
              </TableCell>
              <TableCell>{t("imports.help.byTemplate")}</TableCell>
              <TableCell>{t("imports.column.prefixed")}</TableCell>
            </TableRow>
          </TableBody>
        </Table>
      </TableContainer>
      {templates.length > 0 && template !== undefined && (
        <div className="import-help__start">
          <Select
            id="import-template"
            labelText={t("imports.template")}
            size="md"
            value={template.template_id}
            onChange={(e) => {
              setTemplateId(e.target.value);
            }}
          >
            {templates.map((tp) => (
              <SelectItem key={tp.template_id} value={tp.template_id} text={tp.name} />
            ))}
          </Select>
          <Button
            kind="tertiary"
            size="md"
            onClick={() => {
              download(`${entity}-${template.template_id}.csv`, startingFile(columnsFor(template, setup.data)));
            }}
          >
            {t("imports.template.download")}
          </Button>
        </div>
      )}
    </section>
  );
}

function download(fileName: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 0);
}

/** An import's record: who imported what and when, what it created, or why it created nothing. */
export function ImportRecordPage() {
  const { importId = "" } = useParams();
  const record = useJournalImport(importId);
  if (record.isPending) return <Loading />;
  if (record.isError) return <ProblemNotice error={record.error} onRetry={() => void record.refetch()} />;
  const r = record.data;
  const created = r.status === "created";
  return (
    <>
      <PageHeader
        title={t("imports.record.title")}
        subtitle={t("imports.record.intro", { entity: r.entity_id, rows: r.row_count, journals: r.journal_count })}
      >
        <Breadcrumb noTrailingSlash>
          <BreadcrumbItem>
            <Link to="/journals">{t("journals.title")}</Link>
          </BreadcrumbItem>
          <BreadcrumbItem>
            <Link to="/journals/import">{t("imports.title")}</Link>
          </BreadcrumbItem>
        </Breadcrumb>
      </PageHeader>
      <Tile className="journal-section">
        <dl className="facts">
          <div className="facts__row">
            <dt>{t("imports.record.status")}</dt>
            <dd>
              <Tag type={created ? "green" : "red"} size="sm">
                {created ? t("imports.status.created") : t("imports.status.rejected")}
              </Tag>
            </dd>
          </div>
          <div className="facts__row">
            <dt>{t("imports.record.by")}</dt>
            <dd>
              <PersonName id={r.imported_by} />
            </dd>
          </div>
          <div className="facts__row">
            <dt>{t("imports.record.at")}</dt>
            <dd>{formatDateTime(r.imported_at)}</dd>
          </div>
          <div className="facts__row">
            <dt>{t("imports.record.sha256")}</dt>
            <dd>
              <code className="digest">{r.sha256}</code>
            </dd>
          </div>
        </dl>
      </Tile>
      {created ? (
        <ImportedJournals entity={r.entity_id} importId={r.import_id} />
      ) : (
        <Issues title={t("imports.rejected.title")} detail={t("imports.record.rejected")} issues={r.issues} />
      )}
    </>
  );
}

function ImportedJournals({ entity, importId }: { entity: string; importId: string }) {
  const journals = useJournals({ entity_id: entity, import_id: importId });
  if (journals.isPending) return <Loading />;
  if (journals.isError) return <ProblemNotice error={journals.error} onRetry={() => void journals.refetch()} />;
  return (
    <section aria-labelledby="import-journals">
      <h2 id="import-journals" className="section-title">
        {t("imports.created.list")}
      </h2>
      <JournalTable
        journals={journals.data.items}
        columns={["number", "date", "description", "status", "amount"]}
        label={t("imports.created.list")}
      />
    </section>
  );
}
