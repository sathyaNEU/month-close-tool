// Reconciliation profiles built on screen (Stage 17d-2): the set's id, name and statements; its profiles in a table;
// and the one chosen in a form, every field the contract has. The specification is beside them as JSON
// (BuilderFrame), and the server checks the draft on save as any other.

import {
  ActionIcon,
  Alert,
  Button,
  Group,
  MultiSelect,
  NumberInput,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  Textarea,
  TextInput,
} from "@mantine/core";
import { useState } from "react";
import { useNavigate } from "react-router";

import { newId } from "../../api/ids";
import { useConfigChanges, useConfigs, useSetup } from "../../api/queries";
import type { ConfigVersion } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { t } from "../../i18n/i18n";
import { pt } from "./profilesBuilderMessages";
import { Add, TrashCan } from "../../ui/icons";
import { Panel, RecordTable, type Crumb, type TableColumn } from "../../ui/page";
import { BuilderFrame } from "../matching/BuilderFrame";
import {
  FREQUENCIES,
  RISKS,
  RULES,
  SIDES,
  SOURCES,
  STEPS,
  TEMPLATES,
  accountsOf,
  asProfiles,
  newProfile,
  profileProblems,
  setProblems,
  type ProfileSpec,
  type ProfilesSpec,
} from "./profileSpecs";

const MONO = { input: { fontFamily: "var(--mantine-font-family-monospace)" } };

interface Choices {
  accounts: { value: string; label: string }[];
  entities: string[];
  matchSets: string[];
  currencies: string[];
}

export function ProfilesBuilder({ start, effective: startEffective, configId, editing, crumbs }: {
  start: unknown;
  effective: string;
  configId: string | undefined;
  editing?: ConfigVersion;
  crumbs: Crumb[];
}) {
  const navigate = useNavigate();
  const workspace = useWorkspace();
  const setup = useSetup(workspace.entity);
  const matchSets = useConfigs("match-sets");
  const { save } = useConfigChanges("reconciliation-profiles");
  const [spec, setSpec] = useState<ProfilesSpec>(() => asProfiles(start));
  const [effective, setEffective] = useState(startEffective);
  const [chosen, setChosen] = useState<number | null>(null);
  const [key] = useState(newId);
  const set = (change: Partial<ProfilesSpec>) => {
    setSpec((was) => ({ ...was, ...change }));
  };
  const putProfile = (i: number, profile: ProfileSpec) => {
    setSpec((was) => ({ ...was, profiles: was.profiles.map((p, j) => (j === i ? profile : p)) }));
  };
  const choices: Choices = {
    accounts: (setup.data?.chart.accounts ?? []).map((a) => ({ value: a.code, label: `${a.code} ${a.name}` })),
    entities: workspace.entities,
    matchSets: [...new Set((matchSets.data?.items ?? []).map((v) => v.config_id))].sort(),
    currencies: Object.keys(setup.data?.currency_exponents ?? {}).sort(),
  };
  const title =
    editing !== undefined
      ? t("editor.config.edit", { id: editing.config_id, version: editing.version })
      : configId !== undefined
        ? t("editor.config.next", { id: configId })
        : pt("newTitle");
  const setIssues = setProblems(spec);
  const chosenProfile = chosen === null ? undefined : spec.profiles[chosen];
  const columns: TableColumn<ProfileSpec>[] = [
    { key: "id", header: pt("col.id"), cell: (p) => <Text size="sm" ff="monospace">{p.profile_id}</Text> },
    { key: "name", header: pt("col.name"), cell: (p) => p.name },
    { key: "accounts", header: pt("col.accounts"), cell: (p) => accountsOf(p).join(", ") },
    {
      key: "kind",
      header: pt("col.kind"),
      cell: (p) => `${t(`recs.risk.${p.risk}`)} · ${t(`recs.frequency.${p.frequency}`)} · ${t(`recs.template.${p.template}`)}`,
    },
    { key: "people", header: pt("col.people"), cell: (p) => [p.preparer, p.reviewer, p.approver].filter(Boolean).join(" → ") },
    {
      key: "problems",
      header: pt("col.problems"),
      cell: (p) => {
        const found = profileProblems(p).length;
        return found === 0 ? pt("ok") : pt("problems", { count: found });
      },
    },
    {
      key: "actions",
      header: t("recs.item.actions"),
      cell: (p) => {
        const i = spec.profiles.indexOf(p);
        return (
          <Group gap={4} wrap="nowrap">
            <Button
              variant="subtle"
              size="compact-xs"
              aria-label={pt("editOne", { id: p.profile_id })}
              onClick={() => {
                setChosen(i);
              }}
            >
              {pt("edit")}
            </Button>
            <ActionIcon
              variant="subtle"
              color="red"
              aria-label={pt("removeOne", { id: p.profile_id })}
              onClick={() => {
                set({ profiles: spec.profiles.filter((_, j) => j !== i) });
                setChosen(null);
              }}
            >
              <TrashCan size={16} />
            </ActionIcon>
          </Group>
        );
      },
    },
  ];
  return (
    <BuilderFrame
      id="profiles"
      title={title}
      crumbs={[...crumbs, { label: title }]}
      spec={spec}
      onUseJson={(read) => {
        setSpec(asProfiles(read));
        setChosen(null);
      }}
      unreadable={0}
      saving={save.isPending}
      error={save.error}
      saveLabel={t(editing !== undefined ? "matching.builder.saveDraft" : "matching.builder.save")}
      onSave={(body) => {
        const change = { body: { effective_from: effective, spec: body } };
        save.mutate(editing !== undefined ? { ...change, editing } : { ...change, configId, key }, {
          onSuccess: (saved) => {
            void navigate(
              `/admin/configurations/reconciliation-profiles/${encodeURIComponent(saved.config_id)}?version=${String(saved.version)}`,
            );
          },
        });
      }}
    >
      <Panel title={pt("set")}>
        <Stack gap="sm">
          <Group align="flex-start" grow>
            <TextInput
              id="profiles-id"
              label={pt("setId")}
              value={spec.profiles_id}
              styles={MONO}
              required
              disabled={configId !== undefined}
              onChange={(event) => {
                set({ profiles_id: event.currentTarget.value.trim() });
              }}
            />
            <TextInput
              id="profiles-name"
              label={pt("setName")}
              value={spec.name}
              required
              onChange={(event) => {
                set({ name: event.currentTarget.value });
              }}
            />
            <TextInput
              id="profiles-effective"
              type="date"
              label={t("editor.config.effective")}
              description={t("editor.config.effectiveHelp")}
              value={effective}
              onChange={(event) => {
                setEffective(event.currentTarget.value);
              }}
            />
          </Group>
          {STEPS.map((step) => (
            <Textarea
              key={step}
              id={`profiles-statement-${step}`}
              label={pt(`statement.${step}`)}
              description={pt("statementHelp")}
              value={spec.statements[step] ?? ""}
              maxLength={2000}
              autosize
              minRows={1}
              onChange={(event) => {
                const value = event.currentTarget.value;
                set({ statements: { ...spec.statements, [step]: value.trim() === "" ? null : value } });
              }}
            />
          ))}
        </Stack>
      </Panel>
      <Panel
        title={pt("profiles")}
        action={
          <Button
            variant="light"
            size="xs"
            leftSection={<Add size={16} />}
            onClick={() => {
              set({ profiles: [...spec.profiles, newProfile(spec.profiles.map((p) => p.profile_id))] });
              setChosen(spec.profiles.length);
            }}
          >
            {pt("add")}
          </Button>
        }
      >
        <Stack gap="sm">
          {setIssues.length > 0 && (
            <Alert color="orange" variant="light" title={pt("setProblems")}>
              <Stack gap={2} component="ul" style={{ margin: 0, paddingLeft: 18 }}>
                {setIssues.map((issue) => (
                  <Text key={JSON.stringify(issue)} size="sm" component="li">
                    {issue.kind === "twice"
                      ? pt("problem.set.twice", { id: issue.profile })
                      : issue.kind === "account_twice"
                        ? pt("problem.set.account_twice", { account: issue.account })
                        : pt(`problem.set.${issue.kind}`)}
                  </Text>
                ))}
              </Stack>
            </Alert>
          )}
          <RecordTable label={pt("profiles")} rows={spec.profiles} columns={columns} rowKey={(p) => String(spec.profiles.indexOf(p))} />
        </Stack>
      </Panel>
      {chosen !== null && chosenProfile !== undefined && (
        <ProfileForm
          key={chosen}
          profile={chosenProfile}
          choices={choices}
          onChange={(profile) => {
            putProfile(chosen, profile);
          }}
        />
      )}
    </BuilderFrame>
  );
}

function ProfileForm({ profile, choices, onChange }: {
  profile: ProfileSpec;
  choices: Choices;
  onChange: (profile: ProfileSpec) => void;
}) {
  const put = (change: Partial<ProfileSpec>) => {
    onChange({ ...profile, ...change });
  };
  const problems = profileProblems(profile);
  const id = profile.profile_id || "—";
  return (
    <Panel title={pt("profile", { id })}>
      <Stack gap="sm">
        {problems.length > 0 && (
          <Alert color="orange" variant="light" title={pt("profileProblems")}>
            <Stack gap={2} component="ul" style={{ margin: 0, paddingLeft: 18 }}>
              {problems.map((problem) => (
                <Text key={problem} size="sm" component="li">
                  {pt(`problem.${problem}`)}
                </Text>
              ))}
            </Stack>
          </Alert>
        )}
        <Group align="flex-start" grow>
          <TextInput id="profile-id" label={pt("col.id")} value={profile.profile_id} styles={MONO}
            onChange={(event) => { put({ profile_id: event.currentTarget.value.trim() }); }} />
          <TextInput id="profile-name" label={pt("col.name")} value={profile.name} maxLength={200}
            onChange={(event) => { put({ name: event.currentTarget.value }); }} />
        </Group>
        <Group align="flex-start" grow>
          <Select id="profile-account" label={pt("account")} data={choices.accounts} searchable
            value={profile.account || null} onChange={(value) => { put({ account: value ?? "" }); }} />
          <MultiSelect id="profile-group" label={pt("group")} description={pt("groupHelp")}
            data={choices.accounts.filter((a) => a.value !== profile.account)} searchable value={profile.group}
            onChange={(group) => { put({ group }); }} />
        </Group>
        <MultiSelect id="profile-entities" label={pt("entities")} description={pt("entitiesHelp")}
          data={choices.entities} value={profile.entities} onChange={(entities) => { put({ entities }); }} />
        <Group align="flex-end" gap="lg">
          <Stack gap={4}>
            <Text size="sm" fw={500} id="profile-risk-label">{t("recs.filter.risk")}</Text>
            <SegmentedControl aria-labelledby="profile-risk-label" value={profile.risk}
              data={RISKS.map((value) => ({ value, label: t(`recs.risk.${value}`) }))}
              onChange={(value) => {
                const risk = RISKS.find((r) => r === value) ?? "medium";
                put({ risk, approver: risk === "high" ? (profile.approver ?? "") : null, auto_certify: risk === "high" ? null : profile.auto_certify });
              }} />
          </Stack>
          <Stack gap={4}>
            <Text size="sm" fw={500} id="profile-frequency-label">{t("recs.frequency")}</Text>
            <SegmentedControl aria-labelledby="profile-frequency-label" value={profile.frequency}
              data={FREQUENCIES.map((value) => ({ value, label: t(`recs.frequency.${value}`) }))}
              onChange={(value) => { put({ frequency: FREQUENCIES.find((f) => f === value) ?? "monthly" }); }} />
          </Stack>
        </Group>
        <Group align="flex-start" grow>
          <TextInput id="profile-preparer" label={t("recs.preparer")} description={pt("userHelp")} value={profile.preparer} styles={MONO}
            onChange={(event) => { put({ preparer: event.currentTarget.value.trim() }); }} />
          <TextInput id="profile-reviewer" label={t("recs.reviewer")} description={pt("userHelp")} value={profile.reviewer} styles={MONO}
            onChange={(event) => { put({ reviewer: event.currentTarget.value.trim() }); }} />
          {profile.risk === "high" && (
            <TextInput id="profile-approver" label={t("recs.approver")} description={pt("userHelp")} value={profile.approver ?? ""} styles={MONO}
              onChange={(event) => { put({ approver: event.currentTarget.value.trim() }); }} />
          )}
        </Group>
        <Group align="flex-start" grow>
          <Select id="profile-template" label={t("recs.templateLabel")} allowDeselect={false} value={profile.template}
            data={TEMPLATES.map((value) => ({ value, label: t(`recs.template.${value}`) }))}
            onChange={(value) => {
              const template = TEMPLATES.find((x) => x === value) ?? "standard";
              const supporting = template === "prepaid" || template === "accrual" ? "schedule" : template === "bank" ? "entered" : profile.supporting === "schedule" ? "entered" : profile.supporting;
              put({ template, supporting, matching: supporting === "match_set" ? profile.matching : null });
            }} />
          <Select id="profile-supporting" label={t("recs.supportingSource")} allowDeselect={false} value={profile.supporting}
            data={SOURCES.map((value) => ({ value, label: t(`recs.source.${value}`) }))}
            onChange={(value) => {
              const supporting = SOURCES.find((x) => x === value) ?? "entered";
              put({ supporting, matching: supporting === "match_set" ? (profile.matching ?? { match_set_id: "", side: "a", negate: false }) : null });
            }} />
        </Group>
        {profile.matching !== null && (
          <Group align="flex-end" grow>
            <Select id="profile-match-set" label={t("recs.matchSet")} data={choices.matchSets} searchable
              value={profile.matching.match_set_id || null}
              onChange={(value) => { if (profile.matching !== null) put({ matching: { ...profile.matching, match_set_id: value ?? "" } }); }} />
            <Select id="profile-side" label={pt("side")} allowDeselect={false} data={[...SIDES]} value={profile.matching.side}
              onChange={(value) => { if (profile.matching !== null) put({ matching: { ...profile.matching, side: SIDES.find((x) => x === value) ?? "a" } }); }} />
            <Switch label={pt("negate")} checked={profile.matching.negate}
              onChange={(event) => { if (profile.matching !== null) put({ matching: { ...profile.matching, negate: event.currentTarget.checked } }); }} />
          </Group>
        )}
        <Tolerances profile={profile} currencies={choices.currencies} put={put} />
        <Group align="flex-start" grow>
          <Select id="profile-rule" label={pt("rule")} clearable disabled={profile.risk === "high"}
            value={profile.auto_certify} placeholder={pt("noRule")}
            data={RULES.map((value) => ({ value, label: t(`recs.rule.${value}`) }))}
            onChange={(value) => {
              const rule = RULES.find((x) => x === value) ?? null;
              put({ auto_certify: rule, stale_after_days: rule === "matched" ? profile.stale_after_days : null });
            }} />
          {profile.auto_certify === "matched" && (
            <NumberInput id="profile-stale" label={pt("stale")} min={1} max={3650} allowDecimal={false}
              value={profile.stale_after_days ?? ""} placeholder="30"
              onChange={(value) => { put({ stale_after_days: typeof value === "number" ? value : null }); }} />
          )}
        </Group>
        <Questions profile={profile} put={put} />
        <Textarea id="profile-instructions" label={pt("instructions")} value={profile.instructions} maxLength={4000} autosize minRows={2}
          onChange={(event) => { put({ instructions: event.currentTarget.value }); }} />
      </Stack>
    </Panel>
  );
}

function Tolerances({ profile, currencies, put }: {
  profile: ProfileSpec;
  currencies: string[];
  put: (change: Partial<ProfileSpec>) => void;
}) {
  const rows = Object.entries(profile.tolerance_minor);
  const unused = currencies.filter((c) => !(c in profile.tolerance_minor));
  return (
    <Stack gap={6}>
      <Text size="sm" fw={500}>
        {pt("tolerance")}
      </Text>
      {rows.map(([currency, amount]) => (
        <Group key={currency} gap="sm" align="flex-end">
          <NumberInput
            label={pt("toleranceIn", { currency })}
            min={0}
            allowDecimal={false}
            value={Number(amount)}
            w={240}
            onChange={(value) => {
              put({ tolerance_minor: { ...profile.tolerance_minor, [currency]: BigInt(typeof value === "number" ? value : 0) } });
            }}
          />
          <ActionIcon
            variant="subtle"
            color="red"
            aria-label={pt("removeTolerance", { currency })}
            onClick={() => {
              put({ tolerance_minor: Object.fromEntries(rows.filter(([c]) => c !== currency)) });
            }}
          >
            <TrashCan size={16} />
          </ActionIcon>
        </Group>
      ))}
      <Group gap="sm" align="flex-end">
        {unused.length > 0 && (
          <Select
            label={pt("addTolerance")}
            data={unused}
            value={null}
            w={240}
            onChange={(value) => {
              if (value !== null) put({ tolerance_minor: { ...profile.tolerance_minor, [value]: 0n } });
            }}
          />
        )}
        <NumberInput
          id="profile-bps"
          label={pt("percent")}
          description={pt("percentHelp")}
          min={0}
          max={100}
          decimalScale={2}
          value={profile.tolerance_bps / 100}
          w={240}
          onChange={(value) => {
            put({ tolerance_bps: Math.round((typeof value === "number" ? value : 0) * 100) });
          }}
        />
      </Group>
    </Stack>
  );
}

function Questions({ profile, put }: { profile: ProfileSpec; put: (change: Partial<ProfileSpec>) => void }) {
  const rows = profile.checklist;
  const putRow = (i: number, change: Partial<ProfileSpec["checklist"][number]>) => {
    put({ checklist: rows.map((q, j) => (j === i ? { ...q, ...change } : q)) });
  };
  return (
    <Stack gap={6}>
      <Group justify="space-between">
        <Text size="sm" fw={500}>
          {t("recs.checklist.title")}
        </Text>
        <Button
          variant="subtle"
          size="compact-sm"
          leftSection={<Add size={14} />}
          disabled={rows.length >= 20}
          onClick={() => {
            put({ checklist: [...rows, { question_id: `question_${String(rows.length + 1)}`, text: "" }] });
          }}
        >
          {pt("addQuestion")}
        </Button>
      </Group>
      {rows.map((q, i) => (
        <Group key={String(i)} gap="sm" align="flex-end" wrap="nowrap">
          <TextInput
            label={pt("questionId", { n: i + 1 })}
            value={q.question_id}
            styles={MONO}
            w={200}
            onChange={(event) => {
              putRow(i, { question_id: event.currentTarget.value.trim() });
            }}
          />
          <TextInput
            label={pt("questionText", { n: i + 1 })}
            value={q.text}
            maxLength={500}
            style={{ flex: 1 }}
            onChange={(event) => {
              putRow(i, { text: event.currentTarget.value });
            }}
          />
          <ActionIcon
            variant="subtle"
            color="red"
            aria-label={pt("removeQuestion", { n: i + 1 })}
            onClick={() => {
              put({ checklist: rows.filter((_, j) => j !== i) });
            }}
          >
            <TrashCan size={16} />
          </ActionIcon>
        </Group>
      ))}
    </Stack>
  );
}
