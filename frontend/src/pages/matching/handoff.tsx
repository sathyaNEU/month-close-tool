// Picked items handed on (Stage 15e-3): from the workspace, the picks become one reconciling item on a reconciliation
// of the working period, or a draft journal from a journal template, each linked back to the items. The server checks
// the picks (at the version seen, one currency, none handed on already) and who may do it; the dialogs offer what it
// will take, and show its answer.

import { Anchor, Button, Group, Modal, SegmentedControl, Select, Stack, Text, TextInput } from "@mantine/core";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { newId } from "../../api/ids";
import { useHandOff, useReconciliations, useSetup } from "../../api/queries";
import type { MatchingItem } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { ProblemNotice } from "../../components/common";
import { formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { allowedAccounts, requiredDimensions, templateOf } from "../journals/editorModel";
import { Amount } from "./results";

/** The last day of a period ("2026-09" -> "2026-09-30"). */
export function periodEnd(period: string): string {
  const [year, month] = period.split("-").map(Number) as [number, number];
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  return `${period}-${String(last).padStart(2, "0")}`;
}

/** The picks' total in their one currency, or undefined when they are in more than one. */
export function picksTotal(picked: readonly MatchingItem[]): { currency: string; amount: bigint } | undefined {
  const currencies = new Set(picked.map((item) => item.currency));
  if (currencies.size !== 1) return undefined;
  const [currency] = [...currencies] as [string];
  return { currency, amount: picked.reduce((sum, item) => sum + item.amount_minor, 0n) };
}

const asPicks = (picked: readonly MatchingItem[]) =>
  picked.map((item) => ({ item_id: item.item_id, item_version: item.item_version }));

type Dialog = "reconciliation" | "journal" | null;

/** The two hand-offs, for those who may make them in the entity. */
export function HandOff({ matchSetId, entity, picked, onDone }: {
  matchSetId: string;
  entity: string;
  picked: readonly MatchingItem[];
  onDone: () => void;
}) {
  const workspace = useWorkspace();
  const [open, setOpen] = useState<Dialog>(null);
  const toRecon = workspace.can("close.prepare", entity);
  const toJournal = workspace.can("journal.prepare", entity);
  if (!toRecon && !toJournal) return null;
  const total = picksTotal(picked);
  const close = () => {
    setOpen(null);
  };
  return (
    <>
      <Group gap="sm">
        {toRecon && (
          <Button
            variant="default"
            disabled={total === undefined}
            onClick={() => {
              setOpen("reconciliation");
            }}
          >
            {t("matching.handoff.toReconciliation")}
          </Button>
        )}
        {toJournal && (
          <Button
            variant="default"
            disabled={total === undefined}
            onClick={() => {
              setOpen("journal");
            }}
          >
            {t("matching.handoff.toJournal")}
          </Button>
        )}
        {total === undefined && (
          <Text size="sm" c="dimmed">
            {t("matching.handoff.oneCurrency")}
          </Text>
        )}
      </Group>
      {open === "reconciliation" && total !== undefined && (
        <ToReconciliation
          matchSetId={matchSetId}
          entity={entity}
          picked={picked}
          total={total}
          onClose={close}
          onDone={onDone}
        />
      )}
      {open === "journal" && total !== undefined && (
        <ToJournal
          matchSetId={matchSetId}
          entity={entity}
          picked={picked}
          total={total}
          onClose={close}
          onDone={onDone}
        />
      )}
    </>
  );
}

function ToReconciliation({ matchSetId, entity, picked, total, onClose, onDone }: {
  matchSetId: string;
  entity: string;
  picked: readonly MatchingItem[];
  total: { currency: string; amount: bigint };
  onClose: () => void;
  onDone: () => void;
}) {
  const workspace = useWorkspace();
  const period = workspace.period;
  const recs = useReconciliations(period === undefined ? undefined : { entity_id: entity, period, limit: 500 });
  const { toReconciliation } = useHandOff(matchSetId);
  const [key] = useState(newId);
  const [profile, setProfile] = useState<string | null>(null);
  const [kind, setKind] = useState<"timing" | "adjustment">("timing");
  const [description, setDescription] = useState("");
  const [clears, setClears] = useState("");
  const [made, setMade] = useState<{ profile: string; name: string } | null>(null);
  const options = (recs.data?.items ?? [])
    // not one whose supporting balance is this match set's items: it counts them already
    .filter(
      (r) =>
        r.status === "open" && r.currency === total.currency && r.matching_support?.match_set_id !== matchSetId,
    )
    .map((r) => ({ value: r.profile_id, label: `${r.account} ${r.name}` }));
  const described = description.trim() !== "" && (kind !== "timing" || clears !== "");
  const ready = period !== undefined && profile !== null && described;
  const title = t("matching.handoff.toReconciliationTitle", { count: picked.length });
  // The picks are let go when the answer is closed, not when it comes: the bar holding this dialog goes with them.
  const close = () => {
    onClose();
    if (made !== null) onDone();
  };
  return (
    <Modal opened onClose={close} title={title} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      {made !== null && period !== undefined ? (
        <Stack gap="md">
          <Text size="sm">{t("matching.handoff.addedTo", { name: made.name })}</Text>
          <Group justify="flex-end">
            <Anchor component={Link} to={`/reconciliations/${entity}/${period}/${made.profile}`}>
              {t("matching.handoff.openReconciliation")}
            </Anchor>
            <Button onClick={close}>{t("app.close")}</Button>
          </Group>
        </Stack>
      ) : (
        <Stack gap="md">
          <Text size="sm">
            {t("matching.handoff.reconciliationIntro", { period: period === undefined ? "" : formatPeriod(period) })}
            {" "}
            <Amount minor={total.amount} currency={total.currency} />
          </Text>
          <Select
            label={t("matching.handoff.reconciliation")}
            description={t("matching.handoff.reconciliationHelp")}
            data={options}
            value={profile}
            searchable
            required
            nothingFoundMessage={t("matching.handoff.noReconciliation")}
            comboboxProps={{ withinPortal: true }}
            onChange={setProfile}
          />
          <Stack gap={4}>
            <Text size="sm" fw={500} id="handoff-kind">
              {t("matching.handoff.kind")}
            </Text>
            <SegmentedControl
              aria-labelledby="handoff-kind"
              value={kind}
              data={[
                { value: "timing", label: t("recs.kind.timing") },
                { value: "adjustment", label: t("recs.kind.adjustment") },
              ]}
              onChange={(value) => {
                setKind(value === "adjustment" ? "adjustment" : "timing");
              }}
              style={{ alignSelf: "flex-start" }}
            />
          </Stack>
          <TextInput
            label={t("matching.handoff.description")}
            value={description}
            required
            maxLength={2000}
            onChange={(event) => {
              setDescription(event.currentTarget.value);
            }}
          />
          {kind === "timing" && (
            <TextInput
              type="date"
              label={t("matching.handoff.clears")}
              value={clears}
              required
              onChange={(event) => {
                setClears(event.currentTarget.value);
              }}
            />
          )}
          {toReconciliation.isError && <ProblemNotice error={toReconciliation.error} />}
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={onClose}>
              {t("journal.confirm.back")}
            </Button>
            <Button
              disabled={!ready}
              loading={toReconciliation.isPending}
              onClick={() => {
                if (period === undefined || profile === null) return;
                toReconciliation.mutate(
                  {
                    key,
                    body: {
                      entity_id: entity,
                      period,
                      profile_id: profile,
                      kind,
                      description: description.trim(),
                      expected_clear_on: kind === "timing" ? clears : null,
                      items: asPicks(picked),
                    },
                  },
                  {
                    onSuccess: () => {
                      setMade({ profile, name: options.find((o) => o.value === profile)?.label ?? profile });
                    },
                  },
                );
              }}
            >
              {t("matching.handoff.add")}
            </Button>
          </Group>
        </Stack>
      )}
    </Modal>
  );
}

function ToJournal({ matchSetId, entity, picked, total, onClose, onDone }: {
  matchSetId: string;
  entity: string;
  picked: readonly MatchingItem[];
  total: { currency: string; amount: bigint };
  onClose: () => void;
  onDone: () => void;
}) {
  const workspace = useWorkspace();
  const navigate = useNavigate();
  const setup = useSetup(entity);
  const { toJournal } = useHandOff(matchSetId);
  const [key] = useState(newId);
  const [template, setTemplate] = useState<string | null>(null);
  const [day, setDay] = useState(workspace.period === undefined ? "" : periodEnd(workspace.period));
  const [account, setAccount] = useState<string | null>(null);
  const [offset, setOffset] = useState<string | null>(null);
  const [dims, setDims] = useState<Record<string, string>>({});
  const [offsetDims, setOffsetDims] = useState<Record<string, string>>({});
  const [description, setDescription] = useState("");
  const chosen = setup.data === undefined || template === null ? undefined : templateOf(setup.data, template);
  const accounts = setup.data === undefined ? [] : allowedAccounts(setup.data, chosen, entity);
  const accountOptions = accounts.map((a) => ({ value: a.code, label: `${a.code} ${a.name}` }));
  const needs = (code: string | null) =>
    setup.data === undefined || code === null
      ? []
      : requiredDimensions(setup.data, accounts.find((a) => a.code === code));
  const missing = [
    ...needs(account).filter((d) => !dims[d.code]),
    ...needs(offset).filter((d) => !offsetDims[d.code]),
  ];
  const twoAccounts = account !== null && offset !== null && account !== offset;
  const ready = template !== null && day !== "" && twoAccounts && missing.length === 0;
  const title = t("matching.handoff.toJournalTitle", { count: picked.length });
  const dimensionFields = (
    code: string | null,
    values: Record<string, string>,
    set: (v: Record<string, string>) => void,
    which: string,
  ) =>
    needs(code).map((d) => (
      <Select
        key={`${which}-${d.code}`}
        label={t("matching.handoff.dimension", { dimension: d.name, account: code ?? "" })}
        data={d.values
          .filter((v) => v.status === "active")
          .map((v) => ({ value: v.code, label: `${v.code} ${v.name}` }))}
        value={values[d.code] ?? null}
        searchable
        required
        comboboxProps={{ withinPortal: true }}
        onChange={(value) => {
          set({ ...values, [d.code]: value ?? "" });
        }}
      />
    ));
  return (
    <Modal opened onClose={onClose} title={title} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      <Stack gap="md">
        <Text size="sm">
          {t("matching.handoff.journalIntro")} <Amount minor={total.amount} currency={total.currency} />
        </Text>
        <Select
          label={t("matching.handoff.template")}
          data={(setup.data?.templates ?? []).map((tv) => ({
            value: tv.template.template_id,
            label: tv.template.name,
          }))}
          value={template}
          required
          comboboxProps={{ withinPortal: true }}
          onChange={setTemplate}
        />
        <TextInput
          type="date"
          label={t("matching.handoff.accountingDate")}
          value={day}
          required
          onChange={(event) => {
            setDay(event.currentTarget.value);
          }}
        />
        <Select
          label={t("matching.handoff.account")}
          description={t("matching.handoff.accountHelp")}
          data={accountOptions}
          value={account}
          searchable
          required
          comboboxProps={{ withinPortal: true }}
          onChange={setAccount}
        />
        {dimensionFields(account, dims, setDims, "account")}
        <Select
          label={t("matching.handoff.offsetAccount")}
          description={t("matching.handoff.offsetHelp")}
          data={accountOptions}
          value={offset}
          searchable
          required
          error={account !== null && account === offset ? t("matching.handoff.sameAccount") : undefined}
          comboboxProps={{ withinPortal: true }}
          onChange={setOffset}
        />
        {dimensionFields(offset, offsetDims, setOffsetDims, "offset")}
        <TextInput
          label={t("matching.handoff.description")}
          value={description}
          maxLength={1000}
          onChange={(event) => {
            setDescription(event.currentTarget.value);
          }}
        />
        {toJournal.isError && <ProblemNotice error={toJournal.error} issues />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            disabled={!ready}
            loading={toJournal.isPending}
            onClick={() => {
              if (template === null || account === null || offset === null) return;
              toJournal.mutate(
                {
                  key,
                  body: {
                    entity_id: entity,
                    template_id: template,
                    accounting_date: day,
                    description: description.trim(),
                    account,
                    offset_account: offset,
                    dimensions: dims,
                    offset_dimensions: offsetDims,
                    items: asPicks(picked),
                  },
                },
                {
                  onSuccess: (journal) => {
                    onDone();
                    void navigate(`/journals/${journal.journal_id}`);
                  },
                },
              );
            }}
          >
            {t("matching.handoff.draft")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
