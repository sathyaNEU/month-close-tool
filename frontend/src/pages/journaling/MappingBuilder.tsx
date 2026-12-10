// The account mapping builder (Stage 16e-2, ADR-0044): which account a definition's line posts to, by key values such
// as a payment provider or a program, built on screen.
//
// - **General:** its id and what it maps.
// - **Its keys,** 1 to 6: what each key value means, in the order a definition's line gives them.
// - **Its rows,** up to 5,000: a value for each key and the account they map to, in a grid of inputs, 50 a page, with a
//   filter. Rows are added and removed, imported from a CSV file (added to the rows or replacing them), and
//   downloaded as one. A combination of key values maps to one account.
// - **Its default account,** for key values no row names, if any.
//
// Accounts are offered from the chart's active, postable accounts; one that isn't is shown as a problem as it is typed.

import {
  ActionIcon,
  Alert,
  Autocomplete,
  Button,
  Group,
  Pagination,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Textarea,
  TextInput,
  VisuallyHidden,
} from "@mantine/core";
import { useMemo, useState } from "react";

import { newId } from "../../api/ids";
import { useJournalingSetup } from "../../api/queries";
import type { ChartOfAccounts } from "../../api/types";
import { Loading, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import { asMapping, mappingProblems, type AccountMappingSpec, type MappingRowSpec, type Problem } from "../../journals/journalingSpecs";
import { CsvError, MAX_ROWS, rowsFromCsv, rowsToCsv } from "../../journals/mappingCsv";
import { Add, Download, TrashCan } from "../../ui/icons";
import { FilePicker, Panel } from "../../ui/page";
import { BuilderFrame } from "../matching/BuilderFrame";
import { builderTitle, MONO, said, useSaveDraft, type BuilderProps } from "./shared";

export const PAGE_SIZE = 50;
const MAX_KEYS = 6;

/** The mapping with one more key: every row gets an empty value for it. */
export function withKeyAdded(spec: AccountMappingSpec): AccountMappingSpec {
  return { ...spec, keys: [...spec.keys, ""], rows: spec.rows.map((r) => ({ ...r, match: [...r.match, ""] })) };
}

/** The mapping without its key ``k``: every row loses that key's value. */
export function withKeyRemoved(spec: AccountMappingSpec, k: number): AccountMappingSpec {
  return {
    ...spec,
    keys: spec.keys.filter((_, i) => i !== k),
    rows: spec.rows.map((r) => ({ ...r, match: r.match.filter((_, i) => i !== k) })),
  };
}

/** The indexes of the rows whose values or account contain ``filter``, ignoring case. */
export function rowsShown(rows: readonly MappingRowSpec[], filter: string): number[] {
  const wanted = filter.trim().toLowerCase();
  return rows.flatMap((row, i) =>
    wanted === "" || [...row.match, row.account].some((cell) => cell.toLowerCase().includes(wanted)) ? [i] : [],
  );
}

/** The chart's accounts a mapping may name: the active, postable ones, as "code" with the name beside it. */
function accountChoices(chart: ChartOfAccounts | null | undefined): { value: string; label: string }[] {
  return (chart?.accounts ?? [])
    .filter((a) => a.postable && a.status !== "inactive")
    .map((a) => ({ value: a.code, label: `${a.code} ${a.name}` }));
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

export function MappingBuilder(props: BuilderProps) {
  const setup = useJournalingSetup();
  const [spec, setSpec] = useState<AccountMappingSpec>(() => {
    const read = asMapping(props.start);
    return read.keys.length === 0 ? { ...read, keys: [""] } : read;
  });
  const [effective, setEffective] = useState(props.effective);
  const [key] = useState(newId); // one key for this draft: saving again can't make a second one
  const { save, run } = useSaveDraft("account-mappings", props, key);
  const chart = setup.data?.chart;
  const choices = useMemo(() => accountChoices(chart), [chart]);
  if (setup.isPending) return <Loading />;
  if (setup.isError) return <ProblemNotice error={setup.error} onRetry={() => void setup.refetch()} />;
  const title = builderTitle(props, "mappingBuilder.newTitle");
  const problems = mappingProblems(spec, chart);
  const set = (change: Partial<AccountMappingSpec>) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  return (
    <BuilderFrame
      id="account-mapping"
      title={title}
      crumbs={[...props.crumbs, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asMapping(read));
      }}
      unreadable={0}
      saving={save.isPending}
      error={save.error}
      saveLabel={t(props.editing !== undefined ? "matching.builder.saveDraft" : "matching.builder.save")}
      onSave={(body) => {
        run(effective, body);
      }}
    >
      <Panel title={t("mappingBuilder.general")}>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
          <TextInput
            id="mapping-id"
            label={t("mappingBuilder.id")}
            description={t("matching.builder.idHelp")}
            value={spec.mapping_id}
            disabled={props.configId !== undefined}
            required
            styles={MONO}
            error={spec.mapping_id === "" ? undefined : said(problems, "/mapping_id")}
            onChange={(event) => {
              set({ mapping_id: event.currentTarget.value.trim().toLowerCase() });
            }}
          />
          <TextInput
            id="mapping-effective"
            type="date"
            label={t("editor.config.effective")}
            description={t("editor.config.effectiveHelp")}
            value={effective}
            onChange={(event) => {
              setEffective(event.currentTarget.value);
            }}
          />
          <Textarea
            id="mapping-description"
            label={t("mappingBuilder.description")}
            value={spec.description}
            required
            autosize
            minRows={1}
            maxRows={4}
            maxLength={500}
            onChange={(event) => {
              set({ description: event.currentTarget.value });
            }}
          />
          <Select
            id="mapping-default"
            label={t("mappingBuilder.default")}
            description={t("mappingBuilder.defaultHelp")}
            data={choices}
            value={spec.default_account}
            searchable
            clearable
            limit={50}
            nothingFoundMessage={t("mappingBuilder.noAccount")}
            error={said(problems, "/default_account")}
            onChange={(code) => {
              set({ default_account: code });
            }}
          />
        </SimpleGrid>
      </Panel>
      <Keys spec={spec} setSpec={setSpec} problems={problems} />
      <Rows spec={spec} setSpec={setSpec} problems={problems} choices={choices} />
    </BuilderFrame>
  );
}

function Keys({ spec, setSpec, problems }: {
  spec: AccountMappingSpec;
  setSpec: (update: (was: AccountMappingSpec) => AccountMappingSpec) => void;
  problems: readonly Problem[];
}) {
  return (
    <Panel title={t("mappingBuilder.keys")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("mappingBuilder.keysHelp")}
        </Text>
        {spec.keys.map((name, k) => (
          <Group key={k} align="flex-start" gap="sm" wrap="nowrap">
            <TextInput
              id={`mapping-key-${String(k)}`}
              label={t("mappingBuilder.key", { n: k + 1 })}
              value={name}
              required
              style={{ flex: 1 }}
              maxLength={200}
              error={said(problems, `/keys/${String(k)}`)}
              onChange={(event) => {
                const value = event.currentTarget.value;
                setSpec((was) => ({ ...was, keys: was.keys.map((x, i) => (i === k ? value : x)) }));
              }}
            />
            <ActionIcon
              variant="subtle"
              color="red"
              mt={28}
              disabled={spec.keys.length <= 1}
              aria-label={t("mappingBuilder.removeKey", { n: k + 1 })}
              onClick={() => {
                setSpec((was) => withKeyRemoved(was, k));
              }}
            >
              <TrashCan size={16} />
            </ActionIcon>
          </Group>
        ))}
        <Group>
          <Button
            variant="subtle"
            size="compact-sm"
            leftSection={<Add size={14} />}
            disabled={spec.keys.length >= MAX_KEYS}
            onClick={() => {
              setSpec(withKeyAdded);
            }}
          >
            {t("mappingBuilder.addKey")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

function Rows({ spec, setSpec, problems, choices }: {
  spec: AccountMappingSpec;
  setSpec: (update: (was: AccountMappingSpec) => AccountMappingSpec) => void;
  problems: readonly Problem[];
  choices: { value: string; label: string }[];
}) {
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(1);
  const [mode, setMode] = useState<"add" | "replace">("add");
  const [csvProblem, setCsvProblem] = useState<string | null>(null);
  const [imported, setImported] = useState<number | null>(null);
  const shown = rowsShown(spec.rows, filter);
  const pages = Math.max(1, Math.ceil(shown.length / PAGE_SIZE));
  const current = Math.min(page, pages);
  const onPage = shown.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE);
  const codes = useMemo(() => choices.map((c) => c.value), [choices]);
  const putRow = (i: number, row: MappingRowSpec) => {
    setSpec((was) => ({ ...was, rows: was.rows.map((r, j) => (j === i ? row : r)) }));
  };
  const take = (file: File | undefined) => {
    if (file === undefined) return;
    void file.text().then((text) => {
      try {
        const read = rowsFromCsv(text, spec.keys);
        setSpec((was) => ({ ...was, rows: mode === "replace" ? read : [...was.rows, ...read] }));
        setCsvProblem(null);
        setImported(read.length);
      } catch (thrown) {
        setImported(null);
        if (!(thrown instanceof CsvError)) throw thrown;
        setCsvProblem(
          thrown.problem === "header"
            ? t("journaling.csv.header", { line: thrown.line, header: [...spec.keys, "account"].join(", ") })
            : t(`journaling.csv.${thrown.problem}`, { line: thrown.line }),
        );
      }
    });
  };
  return (
    <Panel title={t("mappingBuilder.rows", { count: spec.rows.length })}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("mappingBuilder.rowsHelp", { max: MAX_ROWS.toLocaleString() })}
        </Text>
        <Group gap="sm" align="flex-end">
          <TextInput
            id="mapping-filter"
            label={t("mappingBuilder.filter")}
            value={filter}
            w={260}
            onChange={(event) => {
              setFilter(event.currentTarget.value);
              setPage(1);
            }}
          />
          <Stack gap={4}>
            <Text size="sm" fw={500} id="mapping-import-mode-label">
              {t("mappingBuilder.importMode")}
            </Text>
            <SegmentedControl
              aria-labelledby="mapping-import-mode-label"
              value={mode}
              data={[
                { value: "add", label: t("mappingBuilder.importAdd") },
                { value: "replace", label: t("mappingBuilder.importReplace") },
              ]}
              onChange={(value) => {
                setMode(value === "replace" ? "replace" : "add");
              }}
            />
          </Stack>
          <FilePicker id="mapping-import" label={t("mappingBuilder.import")} accept=".csv,text/csv" onFile={take} />
          <Button
            variant="default"
            leftSection={<Download size={16} />}
            onClick={() => {
              download(`${spec.mapping_id === "" ? "mapping" : spec.mapping_id}.csv`, rowsToCsv(spec.keys, spec.rows));
            }}
          >
            {t("mappingBuilder.export")}
          </Button>
        </Group>
        {csvProblem !== null && (
          <Alert color="red" variant="light" title={t("mappingBuilder.importFailed")}>
            {csvProblem}
          </Alert>
        )}
        {imported !== null && (
          <Text size="sm" role="status">
            {t("mappingBuilder.imported", { count: imported })}
          </Text>
        )}
        <Table verticalSpacing={4} aria-label={t("mappingBuilder.rowsLabel")}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th scope="col" w={60}>
                {t("mappingBuilder.row")}
              </Table.Th>
              {spec.keys.map((name, k) => (
                <Table.Th key={k} scope="col">
                  {name === "" ? t("mappingBuilder.key", { n: k + 1 }) : name}
                </Table.Th>
              ))}
              <Table.Th scope="col">{t("mappingBuilder.account")}</Table.Th>
              <Table.Th scope="col" w={48}>
                <VisuallyHidden>{t("mappingBuilder.remove")}</VisuallyHidden>
              </Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {onPage.map((i) => {
              const row = spec.rows[i];
              if (row === undefined) return null;
              const where = `/rows/${String(i)}`;
              const n = i + 1;
              return (
                <Table.Tr key={i}>
                  <Table.Td>
                    <Text size="sm" c="dimmed">
                      {n}
                    </Text>
                  </Table.Td>
                  {spec.keys.map((name, k) => (
                    <Table.Td key={k}>
                      <TextInput
                        size="xs"
                        aria-label={t("mappingBuilder.cell", { n, key: name === "" ? String(k + 1) : name })}
                        value={row.match[k] ?? ""}
                        styles={MONO}
                        error={k === 0 ? said(problems, `${where}/match`) : undefined}
                        onChange={(event) => {
                          const value = event.currentTarget.value;
                          putRow(i, { ...row, match: spec.keys.map((_, j) => (j === k ? value : (row.match[j] ?? ""))) });
                        }}
                      />
                    </Table.Td>
                  ))}
                  <Table.Td>
                    <Autocomplete
                      size="xs"
                      aria-label={t("mappingBuilder.accountOf", { n })}
                      data={codes}
                      limit={20}
                      value={row.account}
                      styles={MONO}
                      error={said(problems, `${where}/account`)}
                      onChange={(value) => {
                        putRow(i, { ...row, account: value.trim() });
                      }}
                    />
                  </Table.Td>
                  <Table.Td>
                    <ActionIcon
                      variant="subtle"
                      color="red"
                      aria-label={t("mappingBuilder.removeRow", { n })}
                      onClick={() => {
                        setSpec((was) => ({ ...was, rows: was.rows.filter((_, j) => j !== i) }));
                      }}
                    >
                      <TrashCan size={16} />
                    </ActionIcon>
                  </Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
        {shown.length === 0 && (
          <Text size="sm" c="dimmed">
            {spec.rows.length === 0 ? t("mappingBuilder.noRows") : t("mappingBuilder.noneShown")}
          </Text>
        )}
        <Group justify="space-between">
          <Button
            variant="subtle"
            size="compact-sm"
            leftSection={<Add size={14} />}
            disabled={spec.rows.length >= MAX_ROWS}
            onClick={() => {
              setSpec((was) => ({ ...was, rows: [...was.rows, { match: was.keys.map(() => ""), account: "" }] }));
              setFilter("");
              setPage(Math.ceil((spec.rows.length + 1) / PAGE_SIZE));
            }}
          >
            {t("mappingBuilder.addRow")}
          </Button>
          {pages > 1 && (
            <Pagination
              total={pages}
              value={current}
              onChange={setPage}
              size="sm"
              getControlProps={(control) => ({ "aria-label": t(`mappingBuilder.page.${control}`) })}
              getItemProps={(n) => ({ "aria-label": t("mappingBuilder.pageN", { n }) })}
            />
          )}
        </Group>
      </Stack>
    </Panel>
  );
}
