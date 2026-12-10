// A journal's editor (Stage 9a; Closewise's design since Stage 14): the template decides its header fields, the
// accounts it may use and the columns of its lines. Debits and credits are typed in their own columns; the totals
// show whether it balances.

import { Add, TrashCan } from "@carbon/icons-react";
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Grid,
  Group,
  Modal,
  Select,
  Stack,
  Table,
  Text,
  Textarea,
  TextInput,
  VisuallyHidden,
} from "@mantine/core";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { useBlocker, useNavigate, useParams } from "react-router";

import { api } from "../../api/endpoints";
import { newId } from "../../api/ids";
import { isApiError, type Issue } from "../../api/problem";
import { useJournal, useSaveDraft, useSetup } from "../../api/queries";
import type { Account, Column, Journal, JournalSetup } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { formatAmount, formatMoney } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Panel, type Crumb } from "../../ui/page";
import {
  allowedAccounts,
  blankForm,
  blankLine,
  fromJournal,
  issuesToErrors,
  requiredDimensions,
  templateOf,
  toDraft,
  totals,
  validate,
  type FieldErrors,
  type FormState,
  type LineState,
} from "./editorModel";
import { journalNumber } from "./shared";

const MATCHES = 100; // accounts listed at once; typing narrows the rest

/** A server issue in people's words where the code is known (its own message counts in minor units). */
function worded(issue: Issue): Issue {
  return issue.code === "unbalanced" ? { ...issue, message: t("editor.issue.unbalanced") } : issue;
}

function today(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

const crumbs = (existing?: Journal): Crumb[] => [
  { label: t("nav.module.journals") },
  { label: t("journals.title"), to: "/journals" },
  ...(existing === undefined ? [] : [{ label: journalNumber(existing), to: `/journals/${existing.journal_id}` }]),
];

export function NewJournal() {
  const workspace = useWorkspace();
  const preparable = workspace.entitiesWhere("journal.prepare");
  const entity = workspace.entity !== undefined && preparable.includes(workspace.entity) ? workspace.entity : preparable[0];
  const setup = useSetup(entity);
  if (entity === undefined) {
    return <PageHeader title={t("editor.newTitle")} subtitle={t("problem.forbidden.detail")} crumbs={crumbs()} />;
  }
  if (setup.isPending) return <Loading />;
  if (setup.isError) return <ProblemNotice error={setup.error} onRetry={() => void setup.refetch()} />;
  const first = setup.data.templates[0]?.template.template_id ?? "";
  return <Editor setup={setup.data} initial={blankForm(entity, first, today())} entities={preparable} />;
}

export function EditJournal() {
  const { id = "" } = useParams();
  const journal = useJournal(id);
  const setup = useSetup(journal.data?.entity_id);
  if (journal.isPending || (journal.isSuccess && setup.isPending)) return <Loading />;
  if (journal.isError) return <ProblemNotice error={journal.error} onRetry={() => void journal.refetch()} />;
  if (setup.isError) return <ProblemNotice error={setup.error} onRetry={() => void setup.refetch()} />;
  if (!setup.data) return <Loading />;
  if (!journal.data.allowed_actions.includes("edit")) {
    return (
      <>
        <PageHeader
          title={t("editor.editTitle", { entity: journal.data.entity_id, number: journal.data.number })}
          crumbs={crumbs(journal.data)}
        />
        <Alert color="blue" variant="light" title={t("problem.forbidden.title")} />
      </>
    );
  }
  const exponent = setup.data.currency_exponents[journal.data.currency] ?? 2;
  return (
    <Editor
      setup={setup.data}
      initial={fromJournal(journal.data, exponent)}
      entities={[journal.data.entity_id]}
      existing={journal.data}
    />
  );
}

function Editor({ setup, initial, entities, existing }: {
  setup: JournalSetup;
  initial: FormState;
  entities: string[];
  existing?: Journal;
}) {
  const navigate = useNavigate();
  const [form, setForm] = useState(initial);
  const [shown, setShown] = useState<FieldErrors>({});
  const [other, setOther] = useState<string[]>([]);
  const dirty = useRef(false); // read by the guard below as it is now, not as the last render saw it
  const createKey = useRef(newId()); // kept until a create succeeds, so a retry never makes two
  const save = useSaveDraft();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const template = templateOf(setup, form.template);
  const functional = setup.entity.functional_currency;
  const currency = form.currency === "" ? functional : form.currency;
  const exponent = setup.currency_exponents[currency] ?? 2;
  const accounts = useMemo(() => allowedAccounts(setup, template, form.entity), [setup, template, form.entity]);
  const byCode = useMemo(() => new Map(setup.chart.accounts.map((a) => [a.code, a])), [setup]);
  const sums = totals(form.lines, exponent);
  const balanced = sums.debits === sums.credits && sums.debits > 0n;

  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) => dirty.current && currentLocation.pathname !== nextLocation.pathname,
  );

  const update = (change: (f: FormState) => FormState) => {
    dirty.current = true;
    setForm(change);
  };
  const setLine = (index: number, change: (l: LineState) => LineState) => {
    update((f) => ({ ...f, lines: f.lines.map((l, i) => (i === index ? change(l) : l)) }));
  };

  const run = async (andSubmit: boolean) => {
    const local = validate(form, setup, exponent);
    setShown(local);
    setOther([]);
    setSubmitError(null);
    if (Object.keys(local).length > 0) return;
    const draft = toDraft(form, exponent);
    try {
      const saved = await save.mutateAsync(
        existing === undefined ? { draft, key: createKey.current } : { draft, id: existing.journal_id, etag: existing.etag },
      );
      createKey.current = newId();
      dirty.current = false;
      if (andSubmit) {
        setSubmitting(true);
        try {
          await api.move(saved.journal_id, "submit", saved.etag, newId());
        } catch (error) {
          setSubmitError(error);
        } finally {
          setSubmitting(false);
        }
      }
      void navigate(`/journals/${saved.journal_id}`, { replace: existing === undefined });
    } catch (error) {
      if (isApiError(error) && error.status === 422) {
        const mapped = issuesToErrors(error.problem.issues?.map(worded), form);
        setShown(mapped.fields);
        setOther(mapped.other);
      }
    }
  };

  const err = (key: string) => shown[key];
  const title =
    existing === undefined ? t("editor.newTitle") : t("editor.editTitle", { entity: existing.entity_id, number: existing.number });
  const busy = save.isPending || submitting;
  const unprocessable = save.error !== null && isApiError(save.error) && save.error.status === 422;

  return (
    <>
      <PageHeader title={title} crumbs={crumbs(existing)} />
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void run(false);
        }}
      >
        <Stack gap="lg">
          <Panel title={t("editor.header")}>
            <Stack gap="md">
              <Grid gap="md" align="flex-end">
                <Grid.Col span={{ base: 12, sm: 6, lg: 3 }}>
                  <Select
                    id="editor-entity"
                    label={t("editor.entity")}
                    data={entities}
                    value={form.entity}
                    allowDeselect={false}
                    disabled={existing !== undefined || entities.length === 1}
                    onChange={(value) => {
                      if (value !== null) update((f) => ({ ...f, entity: value }));
                    }}
                  />
                </Grid.Col>
                <Grid.Col span={{ base: 12, sm: 6, lg: 3 }}>
                  <Select
                    id="editor-template"
                    label={t("editor.template")}
                    data={setup.templates.map((tv) => ({ value: tv.template.template_id, label: tv.template.name }))}
                    value={form.template === "" ? null : form.template}
                    allowDeselect={false}
                    error={err("template_id")}
                    description={template?.description}
                    onChange={(value) => {
                      if (value !== null) update((f) => ({ ...f, template: value, header: {}, currency: "" }));
                    }}
                  />
                </Grid.Col>
                <Grid.Col span={{ base: 12, sm: 6, lg: 3 }}>
                  <TextInput
                    id="editor-date"
                    type="date"
                    label={t("editor.date")}
                    value={form.date}
                    error={err("accounting_date")}
                    onChange={(event) => {
                      const value = event.currentTarget.value;
                      update((f) => ({ ...f, date: value }));
                    }}
                  />
                </Grid.Col>
                {(template?.currencies.length ?? 0) > 0 && (
                  <Grid.Col span={{ base: 12, sm: 6, lg: 3 }}>
                    <Select
                      id="editor-currency"
                      label={t("editor.currency")}
                      allowDeselect={false}
                      data={[
                        { value: "", label: functional },
                        ...(template?.currencies ?? []).filter((c) => c !== functional).map((c) => ({ value: c, label: c })),
                      ]}
                      value={form.currency}
                      onChange={(value) => {
                        update((f) => ({ ...f, currency: value ?? "" }));
                      }}
                    />
                  </Grid.Col>
                )}
                {template?.header_columns.map((column) => (
                  <Grid.Col key={column.column_id} span={{ base: 12, sm: 6, lg: 3 }}>
                    <ColumnField
                      id={`header-${column.column_id}`}
                      column={column}
                      label={column.label}
                      value={form.header[column.column_id] ?? column.default ?? ""}
                      error={err(`header.${column.column_id}`)}
                      onChange={(value) => {
                        update((f) => ({ ...f, header: { ...f.header, [column.column_id]: value } }));
                      }}
                    />
                  </Grid.Col>
                ))}
              </Grid>
              <Textarea
                id="editor-description"
                label={t("editor.description")}
                description={t("editor.descriptionHelp", { min: template?.min_description_length ?? 1 })}
                value={form.description}
                maxLength={1000}
                autosize
                minRows={2}
                error={err("description")}
                onChange={(event) => {
                  const value = event.currentTarget.value;
                  update((f) => ({ ...f, description: value }));
                }}
              />
            </Stack>
          </Panel>

          <Panel title={`${t("editor.lines")} (${currency})`}>
            <Stack gap="sm">
              {err("lines") !== undefined && (
                <Alert color="red" variant="light">
                  {err("lines")}
                </Alert>
              )}
              <Box className="table-scroll" role="region" aria-label={t("editor.lines")} tabIndex={0}>
                <Table aria-label={t("editor.lines")} verticalSpacing={6} className="cw-table cw-lines">
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th w={36}>#</Table.Th>
                      <Table.Th miw={260}>{t("journal.account")}</Table.Th>
                      <Table.Th miw={200}>{t("journal.description")}</Table.Th>
                      <Table.Th miw={160}>{t("journal.dimensions")}</Table.Th>
                      {template?.line_columns.map((c) => (
                        <Table.Th key={c.column_id} miw={140}>
                          {c.label}
                        </Table.Th>
                      ))}
                      <Table.Th w={150} ta="right">
                        {t("journal.debit")}
                      </Table.Th>
                      <Table.Th w={150} ta="right">
                        {t("journal.credit")}
                      </Table.Th>
                      <Table.Th w={44}>
                        <VisuallyHidden>{t("editor.removeLine", { line: "" })}</VisuallyHidden>
                      </Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {form.lines.map((line, index) => (
                      <LineRow
                        key={line.key}
                        index={index}
                        line={line}
                        setup={setup}
                        accounts={accounts}
                        account={byCode.get(line.account)}
                        lineColumns={template?.line_columns ?? []}
                        errors={shown}
                        canRemove={form.lines.length > 2}
                        onChange={(change) => {
                          setLine(index, change);
                        }}
                        onRemove={() => {
                          update((f) => ({ ...f, lines: f.lines.filter((_, i) => i !== index) }));
                        }}
                      />
                    ))}
                  </Table.Tbody>
                </Table>
              </Box>
              <Group justify="space-between" align="center" wrap="wrap" gap="md">
                <Button
                  variant="subtle"
                  size="sm"
                  leftSection={<Add size={16} />}
                  disabled={form.lines.length >= (template?.max_lines ?? 500)}
                  onClick={() => {
                    update((f) => ({ ...f, lines: [...f.lines, blankLine()] }));
                  }}
                >
                  {t("editor.addLine")}
                </Button>
                <Group gap="xl" aria-live="polite" wrap="wrap">
                  <dl className="cw-totals">
                    <Total label={t("editor.totalDebits")}>{formatAmount(sums.debits, exponent)}</Total>
                    <Total label={t("editor.totalCredits")}>{formatAmount(sums.credits, exponent)}</Total>
                    <Total label={t("editor.difference")}>{formatAmount(sums.debits - sums.credits, exponent)}</Total>
                  </dl>
                  <Badge color={balanced ? "teal" : "red"} variant="light" radius="sm" size="lg" tt="none" fw={600}>
                    {balanced ? t("editor.balanced") : t("editor.unbalanced")}
                  </Badge>
                </Group>
              </Group>
              {template?.attachment_required_from_minor !== undefined &&
                template.attachment_required_from_minor !== null &&
                sums.debits >= template.attachment_required_from_minor && (
                  <Alert color="blue" variant="light">
                    {t("editor.attachmentNeeded", {
                      amount: formatMoney(
                        template.attachment_required_from_minor,
                        functional,
                        setup.currency_exponents[functional] ?? 2,
                      ),
                    })}
                  </Alert>
                )}
            </Stack>
          </Panel>

          {other.map((message) => (
            <Alert key={message} color="red" variant="light">
              {message}
            </Alert>
          ))}
          {save.error !== null && !unprocessable && <ProblemNotice error={save.error} />}
          {unprocessable && other.length === 0 && (
            <Alert color="red" variant="light" title={t("problem.invalid.title")}>
              {t("problem.invalid.detail")}
            </Alert>
          )}
          {submitError !== null && <ProblemNotice error={submitError} />}

          <Group gap="sm">
            <Button type="submit" disabled={busy} loading={save.isPending && !submitting}>
              {t("editor.save")}
            </Button>
            <Button
              variant="default"
              disabled={busy}
              onClick={() => {
                void run(true);
              }}
            >
              {t("editor.saveAndSubmit")}
            </Button>
            <Button
              variant="subtle"
              color="gray"
              onClick={() => {
                void navigate(existing === undefined ? "/journals" : `/journals/${existing.journal_id}`);
              }}
            >
              {t("editor.discard")}
            </Button>
          </Group>
        </Stack>
      </form>
      <Modal
        opened={blocker.state === "blocked"}
        onClose={() => {
          blocker.reset?.();
        }}
        title={t("editor.unsaved")}
        closeButtonProps={{ "aria-label": t("app.close") }}
      >
        <Group justify="flex-end" gap="sm">
          <Button
            variant="default"
            onClick={() => {
              blocker.reset?.();
            }}
          >
            {t("editor.stay")}
          </Button>
          <Button
            color="red"
            onClick={() => {
              blocker.proceed?.();
            }}
          >
            {t("editor.leave")}
          </Button>
        </Group>
      </Modal>
    </>
  );
}

function Total({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="cw-totals__item">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function ColumnField({ id, column, label, value, error, onChange, compact = false }: {
  id: string;
  column: Column;
  label: string;
  value: string;
  error: string | undefined;
  onChange: (value: string) => void;
  compact?: boolean;
}) {
  // In a line, the column's header names the field and the label is for screen readers.
  const naming = compact ? { "aria-label": label } : { label };
  if (column.allowed_values.length > 0) {
    return (
      <Select
        id={id}
        {...naming}
        size={compact ? "xs" : "sm"}
        data={[{ value: "", label: t("editor.choose") }, ...column.allowed_values.map((v) => ({ value: v, label: v }))]}
        value={value}
        allowDeselect={false}
        disabled={column.read_only}
        error={error}
        onChange={(next) => {
          onChange(next ?? "");
        }}
      />
    );
  }
  return (
    <TextInput
      id={id}
      {...naming}
      size={compact ? "xs" : "sm"}
      value={value}
      type={column.data_type === "date" ? "date" : "text"}
      inputMode={column.data_type === "decimal" || column.data_type === "integer" ? "decimal" : undefined}
      readOnly={column.read_only}
      maxLength={column.max_length}
      error={error}
      onChange={(event) => {
        onChange(event.currentTarget.value);
      }}
    />
  );
}

function accountLabel(a: Account | null | undefined): string {
  return a ? `${a.code} ${a.name}` : "";
}

const AMOUNT_STYLES = { input: { textAlign: "right" as const, fontVariantNumeric: "tabular-nums" } };

function LineRow({ index, line, setup, accounts, account, lineColumns, errors, canRemove, onChange, onRemove }: {
  index: number;
  line: LineState;
  setup: JournalSetup;
  accounts: Account[];
  account: Account | undefined;
  lineColumns: Column[];
  errors: FieldErrors;
  canRemove: boolean;
  onChange: (change: (l: LineState) => LineState) => void;
  onRemove: () => void;
}) {
  const n = index + 1;
  // The account chosen stays a choice even when the template's list no longer has it, so the field still shows it.
  const choices = useMemo(() => {
    const listed = account !== undefined && !accounts.includes(account) ? [account, ...accounts] : accounts;
    return listed.map((a) => ({ value: a.code, label: accountLabel(a) }));
  }, [accounts, account]);
  const err = (field: string) => errors[`lines.${index}.${field}`];
  return (
    <Table.Tr>
      <Table.Td>
        <Text size="sm" c="dimmed">
          {n}
        </Text>
      </Table.Td>
      <Table.Td>
        <Select
          id={`line-${line.key}-account`}
          aria-label={t("editor.account", { line: n })}
          placeholder={t("editor.chooseAccount")}
          size="xs"
          searchable
          limit={MATCHES}
          data={choices}
          value={line.account === "" ? null : line.account}
          nothingFoundMessage={t("editor.noAccount")}
          error={err("account")}
          comboboxProps={{ withinPortal: true }}
          onChange={(code) => {
            onChange((l) => ({ ...l, account: code ?? "", dimensions: {} }));
          }}
        />
      </Table.Td>
      <Table.Td>
        <TextInput
          id={`line-${line.key}-description`}
          aria-label={t("editor.lineDescription", { line: n })}
          size="xs"
          maxLength={500}
          value={line.description}
          onChange={(event) => {
            const value = event.currentTarget.value;
            onChange((l) => ({ ...l, description: value }));
          }}
        />
      </Table.Td>
      <Table.Td>
        <Stack gap={4}>
          {requiredDimensions(setup, account).map((d) =>
            d.open_values ? (
              <TextInput
                key={d.code}
                id={`line-${line.key}-dim-${d.code}`}
                aria-label={t("editor.dimension", { dimension: d.name, line: n })}
                placeholder={d.name}
                size="xs"
                value={line.dimensions[d.code] ?? ""}
                error={err(`dimensions.${d.code}`)}
                onChange={(event) => {
                  const value = event.currentTarget.value;
                  onChange((l) => ({ ...l, dimensions: { ...l.dimensions, [d.code]: value } }));
                }}
              />
            ) : (
              <Select
                key={d.code}
                id={`line-${line.key}-dim-${d.code}`}
                aria-label={t("editor.dimension", { dimension: d.name, line: n })}
                placeholder={d.name}
                size="xs"
                searchable
                data={d.values.filter((v) => v.status === "active").map((v) => ({ value: v.code, label: `${v.code} ${v.name}` }))}
                value={line.dimensions[d.code] ?? null}
                error={err(`dimensions.${d.code}`)}
                comboboxProps={{ withinPortal: true }}
                onChange={(value) => {
                  onChange((l) => ({ ...l, dimensions: { ...l.dimensions, [d.code]: value ?? "" } }));
                }}
              />
            ),
          )}
        </Stack>
      </Table.Td>
      {lineColumns.map((column) => (
        <Table.Td key={column.column_id}>
          <ColumnField
            id={`line-${line.key}-col-${column.column_id}`}
            column={column}
            label={t("editor.column", { column: column.label, line: n })}
            value={line.values[column.column_id] ?? column.default ?? ""}
            error={err(`values.${column.column_id}`)}
            compact
            onChange={(value) => {
              onChange((l) => ({ ...l, values: { ...l.values, [column.column_id]: value } }));
            }}
          />
        </Table.Td>
      ))}
      <Table.Td>
        <TextInput
          id={`line-${line.key}-debit`}
          aria-label={t("editor.debit", { line: n })}
          size="xs"
          inputMode="decimal"
          autoComplete="off"
          styles={AMOUNT_STYLES}
          value={line.debit}
          error={err("debit")}
          onChange={(event) => {
            const value = event.currentTarget.value;
            onChange((l) => ({ ...l, debit: value }));
          }}
        />
      </Table.Td>
      <Table.Td>
        <TextInput
          id={`line-${line.key}-credit`}
          aria-label={t("editor.credit", { line: n })}
          size="xs"
          inputMode="decimal"
          autoComplete="off"
          styles={AMOUNT_STYLES}
          value={line.credit}
          error={err("credit")}
          onChange={(event) => {
            const value = event.currentTarget.value;
            onChange((l) => ({ ...l, credit: value }));
          }}
        />
      </Table.Td>
      <Table.Td>
        <ActionIcon
          variant="subtle"
          color="gray"
          aria-label={t("editor.removeLine", { line: n })}
          disabled={!canRemove}
          onClick={onRemove}
        >
          <TrashCan size={16} />
        </ActionIcon>
      </Table.Td>
    </Table.Tr>
  );
}
