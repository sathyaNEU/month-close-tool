// Journal imports (Stage 9b; Closewise's design since Stage 14): a CSV file or an Excel workbook of journals, created
// together or not at all. A file with problems creates nothing, and the page lists each problem where the file has
// it, by line and column. Every import is recorded, rejected ones too, and its record has a page of its own.

import { Download } from "../../ui/icons";
import { Alert, Anchor, Badge, Button, Checkbox, Group, Select, Stack, Text } from "@mantine/core";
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
import { Facts, FilePicker, Panel, RecordTable, type Crumb } from "../../ui/page";
import { columnsFor, inFileOrder, MAX_BYTES, OPTIONAL, REQUIRED, sameFile, startingFile } from "./importModel";
import { JournalTable } from "./JournalTable";
import { journalNumber } from "./shared";

const CRUMBS: Crumb[] = [{ label: t("nav.module.journals") }, { label: t("journals.title"), to: "/journals" }];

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
  if (entity === undefined) {
    return <PageHeader title={t("imports.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  }
  if (!workspace.can("journal.prepare", entity)) {
    return <PageHeader title={t("imports.title")} subtitle={t("imports.notAllowed", { entity })} crumbs={CRUMBS} />;
  }
  return <Importer key={entity} entity={entity} />;
}

function Importer({ entity }: { entity: string }) {
  const importing = useImportJournals(entity);
  const [chosen, setChosen] = useState<Chosen | null>(null);
  const [tooBig, setTooBig] = useState(false);
  const [imported, setImported] = useState<File[]>([]);
  const [submit, setSubmit] = useState(false); // Stage 16c-3: submit what it creates too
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
      <PageHeader title={t("imports.title")} subtitle={t("imports.intro", { entity })} crumbs={CRUMBS} />
      <Stack gap="lg">
        <Panel>
          <Stack gap="sm">
            <Group gap="sm">
              <FilePicker
                id="import-file"
                label={t("imports.choose")}
                accept=".csv,.xlsx"
                disabled={importing.isPending}
                onFile={choose}
              />
              <Button
                disabled={chosen === null || importing.isPending}
                loading={importing.isPending}
                onClick={() => {
                  if (chosen === null) return;
                  importing.mutate({ ...chosen, submit }, {
                    onSuccess: () => {
                      setImported((files) => [...files, chosen.file]);
                    },
                  });
                }}
              >
                {t("imports.import")}
              </Button>
            </Group>
            <Checkbox
              label={t("imports.submit")}
              description={t("imports.submitHelp")}
              checked={submit}
              disabled={importing.isPending}
              onChange={(event) => {
                importing.reset();
                setSubmit(event.currentTarget.checked);
              }}
            />
            <Text size="sm" c="dimmed" aria-live="polite">
              {chosen === null
                ? t("imports.chooseHelp")
                : t("imports.chosen", { name: chosen.file.name, size: Math.max(1, Math.ceil(chosen.file.size / 1024)) })}
            </Text>
            {tooBig && (
              <Alert color="red" variant="light">
                {t("imports.tooBig")}
              </Alert>
            )}
            {again && !importing.isSuccess && (
              <Alert color="yellow" variant="light">
                {t("imports.again")}
              </Alert>
            )}
          </Stack>
        </Panel>
        {importing.isSuccess && <Created entity={entity} result={importing.data} />}
        {rejected !== undefined ? (
          <Issues
            title={t("imports.rejected.title")}
            detail={t("imports.rejected.detail")}
            issues={rejected.issues ?? []}
            importId={rejected.import_id}
          />
        ) : (
          importing.isError && <ProblemNotice error={importing.error} />
        )}
        <FileHelp entity={entity} />
      </Stack>
    </>
  );
}

function Created({ entity, result }: { entity: string; result: JournalImport }) {
  return (
    <Alert color="teal" variant="light" title={t("imports.created.title", { count: result.journals.length })}>
      <Stack gap="xs">
        <Text size="sm">
          {result.journals.every((j) => j.status === "draft") ? t("imports.created.detail") : t("imports.created.submitted")}
        </Text>
        <Text size="sm" fw={600} component="h2" m={0}>
          {t("imports.created.list")}
        </Text>
        <Group gap="sm" component="ul" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          {result.journals.map((j) => (
            <li key={j.journal_id}>
              <Anchor component={Link} to={`/journals/${j.journal_id}`} size="sm" fw={600}>
                {journalNumber({ entity_id: entity, number: j.number })}
              </Anchor>
            </li>
          ))}
        </Group>
        <Anchor component={Link} to={`/journals/imports/${result.import_id}`} size="sm">
          {t("imports.record.link")}
        </Anchor>
      </Stack>
    </Alert>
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
  const label = t("imports.issues", { count: ordered.length });
  return (
    <Stack gap="sm">
      <Alert color="red" variant="light" title={title}>
        <Text size="sm">{detail}</Text>
      </Alert>
      <Panel title={label}>
        <Stack gap="sm">
          <RecordTable
            label={label}
            rows={ordered.map((issue, i) => ({ issue, key: `${issue.path}-${issue.code}-${String(i)}` }))}
            rowKey={(row) => row.key}
            columns={[
              {
                key: "line",
                header: t("imports.col.line"),
                numeric: true,
                width: 80,
                cell: ({ issue }) => issue.line ?? t("imports.wholeFile"),
              },
              {
                key: "column",
                header: t("imports.col.column"),
                width: 200,
                cell: ({ issue }) => (issue.column === null ? "" : <code className="column-name">{issue.column}</code>),
              },
              {
                key: "problem",
                header: t("imports.col.problem"),
                cell: ({ issue }) => <span className="prewrap">{issue.message}</span>,
              },
            ]}
          />
          {importId !== undefined && (
            <Anchor component={Link} to={`/journals/imports/${importId}`} size="sm">
              {t("imports.record.link")}
            </Anchor>
          )}
        </Stack>
      </Panel>
    </Stack>
  );
}

/** What goes in the file, and a file to start from for one of the entity's templates. */
function FileHelp({ entity }: { entity: string }) {
  const setup = useSetup(entity);
  const templates = setup.data?.templates.map((tv) => tv.template) ?? [];
  const [templateId, setTemplateId] = useState<string>("");
  const template = templates.find((tp) => tp.template_id === templateId) ?? templates[0];
  const described: { column: string; required: boolean }[] = [
    ...REQUIRED.map((column) => ({ column, required: true })),
    ...OPTIONAL.map((column) => ({ column, required: false })),
  ];
  const title = t("imports.help.title");
  return (
    <Panel title={title}>
      <Stack gap="md">
        <Text size="sm">{t("imports.help.intro")}</Text>
        <RecordTable
          label={title}
          rows={[...described, { column: "header:…, dim:…, value:…", required: false }]}
          rowKey={(row) => row.column}
          columns={[
            {
              key: "column",
              header: t("imports.help.column"),
              width: 260,
              cell: (row) => <code className="column-name">{row.column}</code>,
            },
            {
              key: "needed",
              header: t("imports.help.needed"),
              width: 160,
              cell: (row) =>
                row.column.startsWith("header:")
                  ? t("imports.help.byTemplate")
                  : row.required
                    ? t("imports.help.required")
                    : t("imports.help.optional"),
            },
            {
              key: "holds",
              header: t("imports.help.holds"),
              cell: (row) =>
                row.column.startsWith("header:")
                  ? t("imports.column.prefixed")
                  : t(`imports.column.${row.column}` as MessageKey),
            },
          ]}
        />
        {templates.length > 0 && template !== undefined && (
          <Group gap="sm" align="flex-end">
            <Select
              id="import-template"
              label={t("imports.template")}
              w={300}
              allowDeselect={false}
              data={templates.map((tp) => ({ value: tp.template_id, label: tp.name }))}
              value={template.template_id}
              onChange={(value) => {
                setTemplateId(value ?? "");
              }}
            />
            <Button
              variant="default"
              leftSection={<Download size={16} />}
              onClick={() => {
                download(`${entity}-${template.template_id}.csv`, startingFile(columnsFor(template, setup.data)));
              }}
            >
              {t("imports.template.download")}
            </Button>
          </Group>
        )}
      </Stack>
    </Panel>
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
        crumbs={[...CRUMBS, { label: t("imports.title"), to: "/journals/import" }]}
        status={
          <Badge color={created ? "teal" : "red"} variant="light" radius="sm" tt="none" fw={600}>
            {created ? t("imports.status.created") : t("imports.status.rejected")}
          </Badge>
        }
      />
      <Stack gap="lg">
        <Panel>
          <Facts
            items={[
              { label: t("imports.record.by"), value: <PersonName id={r.imported_by} /> },
              { label: t("imports.record.at"), value: formatDateTime(r.imported_at) },
              { label: t("imports.record.sha256"), value: <code className="digest">{r.sha256}</code> },
            ]}
          />
        </Panel>
        {created ? (
          <ImportedJournals entity={r.entity_id} importId={r.import_id} />
        ) : (
          <Issues title={t("imports.rejected.title")} detail={t("imports.record.rejected")} issues={r.issues} />
        )}
      </Stack>
    </>
  );
}

function ImportedJournals({ entity, importId }: { entity: string; importId: string }) {
  const journals = useJournals({ entity_id: entity, import_id: importId });
  if (journals.isPending) return <Loading />;
  if (journals.isError) return <ProblemNotice error={journals.error} onRetry={() => void journals.refetch()} />;
  return (
    <Stack gap="sm">
      <Text component="h2" fw={650} fz={16} m={0}>
        {t("imports.created.list")}
      </Text>
      <JournalTable
        journals={journals.data.items}
        columns={["number", "date", "description", "status", "amount"]}
        label={t("imports.created.list")}
      />
    </Stack>
  );
}
