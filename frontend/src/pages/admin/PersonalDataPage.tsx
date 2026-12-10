// Personal data (Stage 11d; Closewise's design since Stage 14): the landing data's personal values are tokens. A
// personal-data viewer reveals a token's value in a scope where they hold pii.read, or finds the tokens whose values
// contain a text; a privacy officer erases people from the vault. Every reveal and search is audited by the server
// with its case and tokens, never a value, and the answers live only while this page shows them.

import { TrashCan, View, ViewOff } from "@carbon/icons-react";
import { Alert, Badge, Button, Grid, Group, Modal, Select, Stack, Text, Textarea, TextInput } from "@mantine/core";
import { useState } from "react";

import { useErasureChanges, useErasures, usePersonalData } from "../../api/queries";
import type { PiiErasure, RevealedValue } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Panel, RecordTable, type Crumb } from "../../ui/page";

const CRUMBS: Crumb[] = [{ label: t("nav.admin") }, { label: t("pii.title") }];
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
    return <PageHeader title={t("pii.title")} subtitle={t("pii.notAllowed")} crumbs={CRUMBS} />;
  }
  return (
    <>
      <PageHeader title={t("pii.title")} subtitle={t("pii.intro")} crumbs={CRUMBS} />
      <Stack gap="lg">
        {scopes.length > 0 && <Reveal scopes={scopes} />}
        {scopes.length > 0 && <Search scopes={scopes} />}
        {erases && <Erasures />}
      </Stack>
    </>
  );
}

function ScopeSelect(props: { id: string; scopes: string[]; value: string; onChange: (v: string) => void }) {
  return (
    <Select
      id={props.id}
      label={t("pii.scope")}
      allowDeselect={false}
      data={props.scopes.map((s) => ({ value: s, label: s === GLOBAL ? t("pii.global") : s }))}
      value={props.value}
      comboboxProps={{ withinPortal: true }}
      onChange={(value) => {
        if (value !== null) props.onChange(value);
      }}
    />
  );
}

function CaseInput({ id, value, onChange }: { id: string; value: string; onChange: (v: string) => void }) {
  return (
    <TextInput
      id={id}
      label={t("pii.case")}
      description={t("pii.caseHelp")}
      value={value}
      error={value !== "" && !caseIsValid(value) ? t("pii.caseInvalid") : undefined}
      autoComplete="off"
      onChange={(event) => {
        onChange(event.currentTarget.value);
      }}
    />
  );
}

function Values({ label, items }: { label: string; items: RevealedValue[] }) {
  return (
    <RecordTable
      label={label}
      rows={items}
      rowKey={(r) => r.token}
      columns={[
        { key: "token", header: t("pii.col.token"), cell: (r) => <span className="digest">{r.token}</span> },
        { key: "column", header: t("pii.col.column"), cell: (r) => r.source_column },
        { key: "value", header: t("pii.col.value"), cell: (r) => r.value },
      ]}
    />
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
    <Panel title={t("pii.reveal.title")}>
      <Stack gap="md">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (ready) reveal.mutate({ scope, tokens, case: caseRef });
          }}
        >
          <Stack gap="sm">
            <Grid gap="md" align="flex-end">
              <Grid.Col span={{ base: 12, sm: 4 }}>
                <ScopeSelect id="pii-reveal-scope" scopes={scopes} value={scope} onChange={setScope} />
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 8 }}>
                <CaseInput id="pii-reveal-case" value={caseRef} onChange={setCaseRef} />
              </Grid.Col>
            </Grid>
            <Textarea
              id="pii-reveal-tokens"
              label={t("pii.reveal.tokens")}
              description={pasted === "" ? t("pii.reveal.tokensHelp") : t("pii.reveal.found", { count: tokens.length })}
              error={tokens.length > MAX_TOKENS ? t("pii.reveal.tokensHelp") : undefined}
              autosize
              minRows={3}
              value={pasted}
              onChange={(event) => {
                setPasted(event.currentTarget.value);
              }}
            />
            <Group gap="sm">
              <Button type="submit" leftSection={<View size={16} />} disabled={!ready}>
                {t("pii.reveal.submit")}
              </Button>
              {answer !== undefined && (
                <Button
                  variant="subtle"
                  color="gray"
                  leftSection={<ViewOff size={16} />}
                  onClick={() => {
                    reveal.reset();
                  }}
                >
                  {t("pii.hide")}
                </Button>
              )}
            </Group>
          </Stack>
        </form>
        {reveal.error !== null && <ProblemNotice error={reveal.error} />}
        {answer !== undefined && answer.items.length > 0 && <Values label={t("pii.reveal.title")} items={answer.items} />}
        {answer !== undefined && answer.missing.length > 0 && (
          <Alert color="blue" variant="light">
            {t("pii.reveal.missing", { scope: answer.scope, tokens: answer.missing.join(", ") })}
          </Alert>
        )}
      </Stack>
    </Panel>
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
    <Panel title={t("pii.search.title")}>
      <Stack gap="md">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (ready) search.mutate({ scope, value, case: caseRef });
          }}
        >
          <Stack gap="sm">
            <Grid gap="md" align="flex-end">
              <Grid.Col span={{ base: 12, sm: 4 }}>
                <ScopeSelect id="pii-search-scope" scopes={scopes} value={scope} onChange={setScope} />
              </Grid.Col>
              <Grid.Col span={{ base: 12, sm: 8 }}>
                <TextInput
                  id="pii-search-value"
                  label={t("pii.search.value")}
                  description={t("pii.search.valueHelp")}
                  autoComplete="off"
                  value={value}
                  onChange={(event) => {
                    setValue(event.currentTarget.value);
                  }}
                />
              </Grid.Col>
            </Grid>
            <CaseInput id="pii-search-case" value={caseRef} onChange={setCaseRef} />
            <Group gap="sm">
              <Button type="submit" disabled={!ready}>
                {t("pii.search.submit")}
              </Button>
              {answer !== undefined && (
                <Button
                  variant="subtle"
                  color="gray"
                  leftSection={<ViewOff size={16} />}
                  onClick={() => {
                    search.reset();
                  }}
                >
                  {t("pii.hide")}
                </Button>
              )}
            </Group>
          </Stack>
        </form>
        {search.error !== null && <ProblemNotice error={search.error} />}
        {answer !== undefined &&
          (answer.items.length === 0 ? (
            <Empty>{t("pii.search.none", { scope: answer.scope })}</Empty>
          ) : (
            <Values label={t("pii.search.title")} items={answer.items} />
          ))}
        {answer?.limited === true && (
          <Alert color="blue" variant="light">
            {t("pii.search.limited")}
          </Alert>
        )}
      </Stack>
    </Panel>
  );
}

function StatusBadge({ erasure }: { erasure: PiiErasure }) {
  const colour = erasure.status === "erased" ? "teal" : erasure.status === "failed" ? "red" : "blue";
  return (
    <Badge color={colour} variant="light" radius="sm" tt="none">
      {t(`pii.erasures.status.${erasure.status}`)}
    </Badge>
  );
}

function Erasures() {
  const pager = usePager({}); // Stage 12a: newest first, a page at a time
  const erasures = useErasures(true, pager.cursor);
  const [erasing, setErasing] = useState(false);
  const items = erasures.data?.items ?? [];
  return (
    <Panel
      title={t("pii.erasures.title")}
      action={
        <Button
          variant="outline"
          color="red"
          size="xs"
          leftSection={<TrashCan size={14} />}
          onClick={() => {
            setErasing(true);
          }}
        >
          {t("pii.erasures.new")}
        </Button>
      }
    >
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("pii.erasures.intro")}
        </Text>
        {erasures.isPending ? (
          <Loading />
        ) : erasures.isError ? (
          <ProblemNotice error={erasures.error} onRetry={() => void erasures.refetch()} />
        ) : items.length === 0 ? (
          <Empty>{t("pii.erasures.empty")}</Empty>
        ) : (
          <RecordTable
            label={t("pii.erasures.title")}
            rows={items}
            rowKey={(e) => e.run_id}
            columns={[
              { key: "requested", header: t("pii.erasures.col.requested"), cell: (e) => formatDateTime(e.requested_at) },
              { key: "by", header: t("pii.erasures.col.by"), cell: (e) => <PersonName id={e.requested_by} /> },
              { key: "case", header: t("pii.erasures.col.case"), cell: (e) => e.case_ref },
              { key: "tokens", header: t("pii.erasures.col.tokens"), numeric: true, cell: (e) => e.tokens.length },
              { key: "status", header: t("pii.erasures.col.status"), cell: (e) => <StatusBadge erasure={e} /> },
              { key: "deleted", header: t("pii.erasures.col.deleted"), cell: (e) => e.deleted_rows ?? e.failure ?? "" },
            ]}
          />
        )}
        <Pager pager={pager} nextCursor={erasures.data?.next_cursor} busy={erasures.isPlaceholderData} />
      </Stack>
      {erasing && (
        <Erase
          onDone={() => {
            setErasing(false);
          }}
        />
      )}
    </Panel>
  );
}

function Erase({ onDone }: { onDone: () => void }) {
  const { erase } = useErasureChanges();
  const [pasted, setPasted] = useState("");
  const [caseRef, setCaseRef] = useState("");
  const tokens = tokensIn(pasted);
  const ready = tokens.length > 0 && tokens.length <= MAX_TOKENS && caseIsValid(caseRef) && !erase.isPending;
  return (
    <Modal opened onClose={onDone} title={t("pii.erasures.new")} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      <Stack gap="md">
        <Text size="sm">{t("pii.erasures.confirm")}</Text>
        <Textarea
          id="pii-erase-tokens"
          label={t("pii.reveal.tokens")}
          description={pasted === "" ? t("pii.reveal.tokensHelp") : t("pii.reveal.found", { count: tokens.length })}
          autosize
          minRows={3}
          value={pasted}
          data-autofocus
          onChange={(event) => {
            setPasted(event.currentTarget.value);
          }}
        />
        <CaseInput id="pii-erase-case" value={caseRef} onChange={setCaseRef} />
        {erase.error !== null && <ProblemNotice error={erase.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onDone}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            color="red"
            disabled={!ready}
            loading={erase.isPending}
            onClick={() => {
              erase.mutate({ tokens, case: caseRef }, { onSuccess: onDone });
            }}
          >
            {t("pii.erasures.submit")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
