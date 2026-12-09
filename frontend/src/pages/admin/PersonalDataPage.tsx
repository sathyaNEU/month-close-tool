// Personal data (Stage 11d): the landing data's personal values are tokens. A personal-data viewer reveals a token's
// value in a scope where they hold pii.read, or finds the tokens whose values contain a text; a privacy officer erases
// people from the vault. Every reveal and search is audited by the server with its case and tokens, never a value, and
// the answers live only while this page shows them.

import {
  Button,
  InlineNotification,
  Modal,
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
  TextArea,
  TextInput,
} from "@carbon/react";
import { TrashCan, View, ViewOff } from "@carbon/icons-react";
import { useState } from "react";

import { useErasureChanges, useErasures, usePersonalData } from "../../api/queries";
import type { PiiErasure, RevealedValue } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";

const GLOBAL = "GLOBAL";
const CASE = /^[A-Za-z0-9][A-Za-z0-9 ._/#:()-]{2,79}$/; // close_app.pii.CASE
const TOKEN = /pii_[0-9a-f]{32}/g;
const MAX_TOKENS = 100;

/** The tokens in a pasted text, in order and each once. */
export function tokensIn(text: string): string[] {
  return [...new Set(text.match(TOKEN) ?? [])];
}

export function caseIsValid(value: string): boolean {
  return CASE.test(value);
}

export function PersonalDataPage() {
  const workspace = useWorkspace();
  const scopes = [...workspace.entitiesWhere("pii.read"), ...(workspace.can("pii.read", GLOBAL) ? [GLOBAL] : [])];
  const erases = workspace.can("pii.erase", GLOBAL);
  if (scopes.length === 0 && !erases) {
    return <PageHeader title={t("pii.title")} subtitle={t("pii.notAllowed")} />;
  }
  return (
    <>
      <PageHeader title={t("pii.title")} subtitle={t("pii.intro")} />
      {scopes.length > 0 && <Reveal scopes={scopes} />}
      {scopes.length > 0 && <Search scopes={scopes} />}
      {erases && <Erasures />}
    </>
  );
}

function ScopeSelect(props: { id: string; scopes: string[]; value: string; onChange: (v: string) => void }) {
  return (
    <Select
      id={props.id}
      labelText={t("pii.scope")}
      value={props.value}
      onChange={(e) => {
        props.onChange(e.target.value);
      }}
    >
      {props.scopes.map((s) => (
        <SelectItem key={s} value={s} text={s === GLOBAL ? t("pii.global") : s} />
      ))}
    </Select>
  );
}

function CaseInput({ id, value, onChange }: { id: string; value: string; onChange: (v: string) => void }) {
  return (
    <TextInput
      id={id}
      labelText={t("pii.case")}
      helperText={t("pii.caseHelp")}
      value={value}
      invalid={value !== "" && !caseIsValid(value)}
      invalidText={t("pii.caseInvalid")}
      autoComplete="off"
      onChange={(e) => {
        onChange(e.target.value);
      }}
    />
  );
}

function Values({ label, items }: { label: string; items: RevealedValue[] }) {
  return (
    <TableContainer>
      <Table size="sm" aria-label={label}>
        <TableHead>
          <TableRow>
            <TableHeader>{t("pii.col.token")}</TableHeader>
            <TableHeader>{t("pii.col.column")}</TableHeader>
            <TableHeader>{t("pii.col.value")}</TableHeader>
          </TableRow>
        </TableHead>
        <TableBody>
          {items.map((r) => (
            <TableRow key={r.token}>
              <TableCell className="digest">{r.token}</TableCell>
              <TableCell>{r.source_column}</TableCell>
              <TableCell>{r.value}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  );
}

function Reveal({ scopes }: { scopes: string[] }) {
  const { reveal } = usePersonalData();
  const [scope, setScope] = useState(scopes[0] ?? GLOBAL);
  const [pasted, setPasted] = useState("");
  const [caseRef, setCaseRef] = useState("");
  const tokens = tokensIn(pasted);
  const ready = tokens.length > 0 && tokens.length <= MAX_TOKENS && caseIsValid(caseRef) && !reveal.isPending;
  const answer = reveal.data;
  return (
    <section className="pii-section" aria-labelledby="pii-reveal">
      <h2 id="pii-reveal" className="section-title">
        {t("pii.reveal.title")}
      </h2>
      <form
        className="pii-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) reveal.mutate({ scope, tokens, case: caseRef });
        }}
      >
        <ScopeSelect id="pii-reveal-scope" scopes={scopes} value={scope} onChange={setScope} />
        <TextArea
          id="pii-reveal-tokens"
          labelText={t("pii.reveal.tokens")}
          helperText={pasted === "" ? t("pii.reveal.tokensHelp") : t("pii.reveal.found", { count: tokens.length })}
          invalid={tokens.length > MAX_TOKENS}
          invalidText={t("pii.reveal.tokensHelp")}
          rows={4}
          value={pasted}
          onChange={(e) => {
            setPasted(e.target.value);
          }}
        />
        <CaseInput id="pii-reveal-case" value={caseRef} onChange={setCaseRef} />
        <div className="row-actions">
          <Button type="submit" renderIcon={View} disabled={!ready}>
            {t("pii.reveal.submit")}
          </Button>
          {answer !== undefined && (
            <Button
              kind="ghost"
              renderIcon={ViewOff}
              onClick={() => {
                reveal.reset();
              }}
            >
              {t("pii.hide")}
            </Button>
          )}
        </div>
      </form>
      {reveal.error !== null && <ProblemNotice error={reveal.error} lowContrast />}
      {answer !== undefined && answer.items.length > 0 && <Values label={t("pii.reveal.title")} items={answer.items} />}
      {answer !== undefined && answer.missing.length > 0 && (
        <InlineNotification
          kind="info"
          lowContrast
          hideCloseButton
          title={t("pii.reveal.missing", { scope: answer.scope, tokens: answer.missing.join(", ") })}
        />
      )}
    </section>
  );
}

function Search({ scopes }: { scopes: string[] }) {
  const { search } = usePersonalData();
  const [scope, setScope] = useState(scopes[0] ?? GLOBAL);
  const [value, setValue] = useState("");
  const [caseRef, setCaseRef] = useState("");
  const ready = value.length >= 4 && value.length <= 200 && caseIsValid(caseRef) && !search.isPending;
  const answer = search.data;
  return (
    <section className="pii-section" aria-labelledby="pii-search">
      <h2 id="pii-search" className="section-title">
        {t("pii.search.title")}
      </h2>
      <form
        className="pii-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) search.mutate({ scope, value, case: caseRef });
        }}
      >
        <ScopeSelect id="pii-search-scope" scopes={scopes} value={scope} onChange={setScope} />
        <TextInput
          id="pii-search-value"
          labelText={t("pii.search.value")}
          helperText={t("pii.search.valueHelp")}
          autoComplete="off"
          value={value}
          onChange={(e) => {
            setValue(e.target.value);
          }}
        />
        <CaseInput id="pii-search-case" value={caseRef} onChange={setCaseRef} />
        <div className="row-actions">
          <Button type="submit" disabled={!ready}>
            {t("pii.search.submit")}
          </Button>
          {answer !== undefined && (
            <Button
              kind="ghost"
              renderIcon={ViewOff}
              onClick={() => {
                search.reset();
              }}
            >
              {t("pii.hide")}
            </Button>
          )}
        </div>
      </form>
      {search.error !== null && <ProblemNotice error={search.error} lowContrast />}
      {answer !== undefined &&
        (answer.items.length === 0 ? (
          <p className="empty-state">{t("pii.search.none", { scope: answer.scope })}</p>
        ) : (
          <Values label={t("pii.search.title")} items={answer.items} />
        ))}
      {answer?.limited === true && (
        <InlineNotification kind="info" lowContrast hideCloseButton title={t("pii.search.limited")} />
      )}
    </section>
  );
}

function StatusTag({ erasure }: { erasure: PiiErasure }) {
  const kind = erasure.status === "erased" ? "green" : erasure.status === "failed" ? "red" : "blue";
  return <Tag type={kind}>{t(`pii.erasures.status.${erasure.status}`)}</Tag>;
}

function Erasures() {
  const pager = usePager({}); // Stage 12a: newest first, a page at a time
  const erasures = useErasures(true, pager.cursor);
  const [erasing, setErasing] = useState(false);
  const items = erasures.data?.items ?? [];
  return (
    <section className="pii-section" aria-labelledby="pii-erasures">
      <div className="pii-section__header">
        <h2 id="pii-erasures" className="section-title">
          {t("pii.erasures.title")}
        </h2>
        <Button
          kind="danger--tertiary"
          renderIcon={TrashCan}
          onClick={() => {
            setErasing(true);
          }}
        >
          {t("pii.erasures.new")}
        </Button>
      </div>
      <p className="muted">{t("pii.erasures.intro")}</p>
      {erasures.isPending ? (
        <Loading />
      ) : erasures.isError ? (
        <ProblemNotice error={erasures.error} onRetry={() => void erasures.refetch()} />
      ) : items.length === 0 ? (
        <p className="empty-state">{t("pii.erasures.empty")}</p>
      ) : (
        <TableContainer>
          <Table size="md" aria-label={t("pii.erasures.title")}>
            <TableHead>
              <TableRow>
                <TableHeader>{t("pii.erasures.col.requested")}</TableHeader>
                <TableHeader>{t("pii.erasures.col.by")}</TableHeader>
                <TableHeader>{t("pii.erasures.col.case")}</TableHeader>
                <TableHeader>{t("pii.erasures.col.tokens")}</TableHeader>
                <TableHeader>{t("pii.erasures.col.status")}</TableHeader>
                <TableHeader>{t("pii.erasures.col.deleted")}</TableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {items.map((e) => (
                <TableRow key={e.run_id}>
                  <TableCell>{formatDateTime(e.requested_at)}</TableCell>
                  <TableCell>
                    <PersonName id={e.requested_by} />
                  </TableCell>
                  <TableCell>{e.case_ref}</TableCell>
                  <TableCell>{e.tokens.length}</TableCell>
                  <TableCell>
                    <StatusTag erasure={e} />
                  </TableCell>
                  <TableCell>{e.deleted_rows ?? e.failure ?? ""}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
      <Pager pager={pager} nextCursor={erasures.data?.next_cursor} busy={erasures.isPlaceholderData} />
      {erasing && (
        <Erase
          onDone={() => {
            setErasing(false);
          }}
        />
      )}
    </section>
  );
}

function Erase({ onDone }: { onDone: () => void }) {
  const { erase } = useErasureChanges();
  const [pasted, setPasted] = useState("");
  const [caseRef, setCaseRef] = useState("");
  const tokens = tokensIn(pasted);
  const ready = tokens.length > 0 && tokens.length <= MAX_TOKENS && caseIsValid(caseRef) && !erase.isPending;
  return (
    <Modal
      open
      danger
      modalHeading={t("pii.erasures.new")}
      primaryButtonText={t("pii.erasures.submit")}
      secondaryButtonText={t("journal.confirm.back")}
      primaryButtonDisabled={!ready}
      onRequestClose={onDone}
      onRequestSubmit={() => {
        erase.mutate({ tokens, case: caseRef }, { onSuccess: onDone });
      }}
    >
      <div className="modal-form">
        <p>{t("pii.erasures.confirm")}</p>
        <TextArea
          id="pii-erase-tokens"
          labelText={t("pii.reveal.tokens")}
          helperText={pasted === "" ? t("pii.reveal.tokensHelp") : t("pii.reveal.found", { count: tokens.length })}
          rows={4}
          value={pasted}
          onChange={(e) => {
            setPasted(e.target.value);
          }}
        />
        <CaseInput id="pii-erase-case" value={caseRef} onChange={setCaseRef} />
        {erase.error !== null && <ProblemNotice error={erase.error} lowContrast />}
      </div>
    </Modal>
  );
}
