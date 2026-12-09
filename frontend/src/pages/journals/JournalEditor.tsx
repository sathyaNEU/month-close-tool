// A journal's editor (Stage 9a): the template decides its header fields, the accounts it may use and the columns of
// its lines. Debits and credits are typed in their own columns; the totals show whether it balances.

import { newId } from "../../api/ids";
import {
  Breadcrumb,
  BreadcrumbItem,
  Button,
  ComboBox,
  IconButton,
  InlineNotification,
  Layer,
  Modal,
  Select,
  SelectItem,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  TextArea,
  TextInput,
  Tile,
} from "@carbon/react";
import { Add, TrashCan } from "@carbon/icons-react";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useBlocker, useNavigate, useParams } from "react-router";

import { api } from "../../api/endpoints";
import { isApiError, type Issue } from "../../api/problem";
import { useJournal, useSaveDraft, useSetup } from "../../api/queries";
import type { Account, Column, Journal, JournalSetup } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, ProblemNotice } from "../../components/common";
import { formatAmount, formatMoney } from "../../i18n/format";
import { t } from "../../i18n/i18n";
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

export function NewJournal() {
  const workspace = useWorkspace();
  const preparable = workspace.entitiesWhere("journal.prepare");
  const entity = workspace.entity !== undefined && preparable.includes(workspace.entity) ? workspace.entity : preparable[0];
  const setup = useSetup(entity);
  if (entity === undefined) return <PageHeader title={t("editor.newTitle")} subtitle={t("problem.forbidden.detail")} />;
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
      <PageHeader title={t("editor.editTitle", { entity: journal.data.entity_id, number: journal.data.number })}>
        <InlineNotification kind="info" title={t("problem.forbidden.title")} hideCloseButton lowContrast />
      </PageHeader>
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

  return (
    <>
      <PageHeader title={title}>
        <Breadcrumb noTrailingSlash>
          <BreadcrumbItem>
            <Link to="/journals">{t("journals.title")}</Link>
          </BreadcrumbItem>
          {existing !== undefined && (
            <BreadcrumbItem>
              <Link to={`/journals/${existing.journal_id}`}>{journalNumber(existing)}</Link>
            </BreadcrumbItem>
          )}
        </Breadcrumb>
      </PageHeader>
      <form
        className="journal-form"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void run(false);
        }}
      >
        <Tile className="journal-section">
          <h2 className="section-title">{t("editor.header")}</h2>
          <Layer>
            <div className="form-grid">
              <Select
                id="editor-entity"
                labelText={t("editor.entity")}
                value={form.entity}
                disabled={existing !== undefined || entities.length === 1}
                onChange={(e) => {
                  update((f) => ({ ...f, entity: e.target.value }));
                }}
              >
                {entities.map((e) => (
                  <SelectItem key={e} value={e} text={e} />
                ))}
              </Select>
              <Select
                id="editor-template"
                labelText={t("editor.template")}
                value={form.template}
                invalid={err("template_id") !== undefined}
                invalidText={err("template_id")}
                helperText={template?.description}
                onChange={(e) => {
                  update((f) => ({ ...f, template: e.target.value, header: {}, currency: "" }));
                }}
              >
                {setup.templates.map((tv) => (
                  <SelectItem key={tv.template.template_id} value={tv.template.template_id} text={tv.template.name} />
                ))}
              </Select>
              <TextInput
                id="editor-date"
                type="date"
                labelText={t("editor.date")}
                value={form.date}
                invalid={err("accounting_date") !== undefined}
                invalidText={err("accounting_date")}
                onChange={(e) => {
                  update((f) => ({ ...f, date: e.target.value }));
                }}
              />
              {(template?.currencies.length ?? 0) > 0 && (
                <Select
                  id="editor-currency"
                  labelText={t("editor.currency")}
                  value={form.currency}
                  onChange={(e) => {
                    update((f) => ({ ...f, currency: e.target.value }));
                  }}
                >
                  <SelectItem value="" text={functional} />
                  {template?.currencies
                    .filter((c) => c !== functional)
                    .map((c) => <SelectItem key={c} value={c} text={c} />)}
                </Select>
              )}
              {template?.header_columns.map((column) => (
                <ColumnField
                  key={column.column_id}
                  id={`header-${column.column_id}`}
                  column={column}
                  label={column.label}
                  value={form.header[column.column_id] ?? column.default ?? ""}
                  error={err(`header.${column.column_id}`)}
                  onChange={(value) => {
                    update((f) => ({ ...f, header: { ...f.header, [column.column_id]: value } }));
                  }}
                />
              ))}
            </div>
            <TextArea
              id="editor-description"
              labelText={t("editor.description")}
              helperText={t("editor.descriptionHelp", { min: template?.min_description_length ?? 1 })}
              value={form.description}
              maxLength={1000}
              rows={2}
              invalid={err("description") !== undefined}
              invalidText={err("description")}
              onChange={(e) => {
                update((f) => ({ ...f, description: e.target.value }));
              }}
            />
          </Layer>
        </Tile>

        <section aria-labelledby="editor-lines" className="journal-section">
          <h2 id="editor-lines" className="section-title">
            {t("editor.lines")} ({currency})
          </h2>
          {err("lines") !== undefined && (
            <InlineNotification kind="error" title={err("lines") ?? ""} hideCloseButton lowContrast />
          )}
          <div className="lines-grid">
            <Table size="sm" aria-labelledby="editor-lines">
              <TableHead>
                <TableRow>
                  <TableHeader>#</TableHeader>
                  <TableHeader>{t("journal.account")}</TableHeader>
                  <TableHeader>{t("journal.description")}</TableHeader>
                  <TableHeader>{t("journal.dimensions")}</TableHeader>
                  {template?.line_columns.map((c) => <TableHeader key={c.column_id}>{c.label}</TableHeader>)}
                  <TableHeader className="cell-number">{t("journal.debit")}</TableHeader>
                  <TableHeader className="cell-number">{t("journal.credit")}</TableHeader>
                  <TableHeader>
                    <span className="cds--visually-hidden">{t("editor.removeLine", { line: "" })}</span>
                  </TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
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
              </TableBody>
            </Table>
          </div>
          <Button
            kind="ghost"
            size="sm"
            renderIcon={Add}
            disabled={form.lines.length >= (template?.max_lines ?? 500)}
            onClick={() => {
              update((f) => ({ ...f, lines: [...f.lines, blankLine()] }));
            }}
          >
            {t("editor.addLine")}
          </Button>
          <div className="totals-bar" aria-live="polite">
            <dl className="totals-bar__figures">
              <Total label={t("editor.totalDebits")}>{formatAmount(sums.debits, exponent)}</Total>
              <Total label={t("editor.totalCredits")}>{formatAmount(sums.credits, exponent)}</Total>
              <Total label={t("editor.difference")}>{formatAmount(sums.debits - sums.credits, exponent)}</Total>
            </dl>
            <Tag type={balanced ? "green" : "red"} size="sm">
              {balanced ? t("editor.balanced") : t("editor.unbalanced")}
            </Tag>
          </div>
          {template?.attachment_required_from_minor !== undefined &&
            template.attachment_required_from_minor !== null &&
            sums.debits >= template.attachment_required_from_minor && (
              <InlineNotification
                kind="info"
                lowContrast
                hideCloseButton
                title={t("editor.attachmentNeeded", {
                  amount: formatMoney(template.attachment_required_from_minor, functional, setup.currency_exponents[functional] ?? 2),
                })}
              />
            )}
        </section>

        {other.map((message) => (
          <InlineNotification key={message} kind="error" title={message} hideCloseButton lowContrast />
        ))}
        {save.error !== null && !(isApiError(save.error) && save.error.status === 422) && <ProblemNotice error={save.error} />}
        {save.error !== null && isApiError(save.error) && save.error.status === 422 && other.length === 0 && (
          <InlineNotification kind="error" title={t("problem.invalid.title")} subtitle={t("problem.invalid.detail")} hideCloseButton lowContrast />
        )}
        {submitError !== null && <ProblemNotice error={submitError} />}

        <div className="form-actions">
          <Button type="submit" disabled={save.isPending || submitting}>
            {t("editor.save")}
          </Button>
          <Button
            kind="secondary"
            disabled={save.isPending || submitting}
            onClick={() => {
              void run(true);
            }}
          >
            {t("editor.saveAndSubmit")}
          </Button>
          <Button
            kind="ghost"
            onClick={() => {
              void navigate(existing === undefined ? "/journals" : `/journals/${existing.journal_id}`);
            }}
          >
            {t("editor.discard")}
          </Button>
        </div>
      </form>
      <Modal
        open={blocker.state === "blocked"}
        modalHeading={t("editor.unsaved")}
        primaryButtonText={t("editor.leave")}
        secondaryButtonText={t("editor.stay")}
        danger
        onRequestClose={() => {
          blocker.reset?.();
        }}
        onRequestSubmit={() => {
          blocker.proceed?.();
        }}
      />
    </>
  );
}

function Total({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="totals-bar__item">
      <dt>{label}</dt>
      <dd className="money">{children}</dd>
    </div>
  );
}

function ColumnField({ id, column, label, value, error, onChange }: {
  id: string;
  column: Column;
  label: string;
  value: string;
  error: string | undefined;
  onChange: (value: string) => void;
}) {
  if (column.allowed_values.length > 0) {
    return (
      <Select
        id={id}
        labelText={label}
        value={value}
        disabled={column.read_only}
        invalid={error !== undefined}
        invalidText={error}
        onChange={(e) => {
          onChange(e.target.value);
        }}
      >
        <SelectItem value="" text={t("editor.choose")} />
        {column.allowed_values.map((v) => (
          <SelectItem key={v} value={v} text={v} />
        ))}
      </Select>
    );
  }
  return (
    <TextInput
      id={id}
      labelText={label}
      value={value}
      type={column.data_type === "date" ? "date" : "text"}
      inputMode={column.data_type === "decimal" || column.data_type === "integer" ? "decimal" : undefined}
      readOnly={column.read_only}
      maxLength={column.max_length}
      invalid={error !== undefined}
      invalidText={error}
      onChange={(e) => {
        onChange(e.target.value);
      }}
    />
  );
}

function accountLabel(a: Account | null | undefined): string {
  return a ? `${a.code} ${a.name}` : "";
}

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
  const [typed, setTyped] = useState("");
  const needle = typed.trim().toLowerCase();
  const matches = (needle === "" ? accounts : accounts.filter((a) => accountLabel(a).toLowerCase().includes(needle))).slice(0, MATCHES);
  const items = account !== undefined && !matches.includes(account) ? [account, ...matches] : matches;
  const err = (field: string) => errors[`lines.${index}.${field}`];
  return (
    <TableRow>
      <TableCell>{n}</TableCell>
      <TableCell className="cell-account">
        <ComboBox
          id={`line-${line.key}-account`}
          titleText={<span className="cds--visually-hidden">{t("editor.account", { line: n })}</span>}
          placeholder={t("editor.chooseAccount")}
          size="sm"
          items={items}
          itemToString={accountLabel}
          selectedItem={account ?? null}
          shouldFilterItem={() => true}
          onInputChange={setTyped}
          invalid={err("account") !== undefined}
          invalidText={err("account")}
          onChange={({ selectedItem }) => {
            onChange((l) => ({ ...l, account: selectedItem?.code ?? "", dimensions: {} }));
          }}
        />
      </TableCell>
      <TableCell>
        <TextInput
          id={`line-${line.key}-description`}
          labelText={t("editor.lineDescription", { line: n })}
          hideLabel
          size="sm"
          maxLength={500}
          value={line.description}
          onChange={(e) => {
            onChange((l) => ({ ...l, description: e.target.value }));
          }}
        />
      </TableCell>
      <TableCell className="cell-dimensions">
        {requiredDimensions(setup, account).map((d) =>
          d.open_values ? (
            <TextInput
              key={d.code}
              id={`line-${line.key}-dim-${d.code}`}
              labelText={t("editor.dimension", { dimension: d.name, line: n })}
              hideLabel
              placeholder={d.name}
              size="sm"
              value={line.dimensions[d.code] ?? ""}
              invalid={err(`dimensions.${d.code}`) !== undefined}
              invalidText={err(`dimensions.${d.code}`)}
              onChange={(e) => {
                onChange((l) => ({ ...l, dimensions: { ...l.dimensions, [d.code]: e.target.value } }));
              }}
            />
          ) : (
            <Select
              key={d.code}
              id={`line-${line.key}-dim-${d.code}`}
              labelText={t("editor.dimension", { dimension: d.name, line: n })}
              hideLabel
              size="sm"
              value={line.dimensions[d.code] ?? ""}
              invalid={err(`dimensions.${d.code}`) !== undefined}
              invalidText={err(`dimensions.${d.code}`)}
              onChange={(e) => {
                onChange((l) => ({ ...l, dimensions: { ...l.dimensions, [d.code]: e.target.value } }));
              }}
            >
              <SelectItem value="" text={d.name} />
              {d.values
                .filter((v) => v.status === "active")
                .map((v) => (
                  <SelectItem key={v.code} value={v.code} text={`${v.code} ${v.name}`} />
                ))}
            </Select>
          ),
        )}
      </TableCell>
      {lineColumns.map((column) => (
        <TableCell key={column.column_id}>
          <ColumnField
            id={`line-${line.key}-col-${column.column_id}`}
            column={column}
            label={t("editor.column", { column: column.label, line: n })}
            value={line.values[column.column_id] ?? column.default ?? ""}
            error={err(`values.${column.column_id}`)}
            onChange={(value) => {
              onChange((l) => ({ ...l, values: { ...l.values, [column.column_id]: value } }));
            }}
          />
        </TableCell>
      ))}
      <TableCell className="cell-number">
        <TextInput
          id={`line-${line.key}-debit`}
          labelText={t("editor.debit", { line: n })}
          hideLabel
          size="sm"
          inputMode="decimal"
          autoComplete="off"
          value={line.debit}
          invalid={err("debit") !== undefined}
          invalidText={err("debit")}
          onChange={(e) => {
            onChange((l) => ({ ...l, debit: e.target.value }));
          }}
        />
      </TableCell>
      <TableCell className="cell-number">
        <TextInput
          id={`line-${line.key}-credit`}
          labelText={t("editor.credit", { line: n })}
          hideLabel
          size="sm"
          inputMode="decimal"
          autoComplete="off"
          value={line.credit}
          invalid={err("credit") !== undefined}
          invalidText={err("credit")}
          onChange={(e) => {
            onChange((l) => ({ ...l, credit: e.target.value }));
          }}
        />
      </TableCell>
      <TableCell>
        <IconButton
          kind="ghost"
          size="sm"
          label={t("editor.removeLine", { line: n })}
          disabled={!canRemove}
          onClick={onRemove}
        >
          <TrashCan />
        </IconButton>
      </TableCell>
    </TableRow>
  );
}
