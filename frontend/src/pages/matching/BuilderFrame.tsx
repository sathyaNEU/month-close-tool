// What the matching builders share (Stage 15c): the forms and the specification as JSON on two tabs, what holds saving
// up, the problems the server found in the draft, each where it is, and saving or leaving.

import { Alert, Button, Group, List, Paper, Stack, Tabs, Text, Textarea } from "@mantine/core";
import { type ReactNode, useCallback, useState } from "react";
import { useNavigate } from "react-router";

import { parseJson, stringifyJson } from "../../api/json";
import { isApiError } from "../../api/problem";
import { PageHeader, ProblemNotice } from "../../components/common";
import { t } from "../../i18n/i18n";
import { whereInWords } from "../../matching/builder";
import type { Crumb } from "../../ui/page";

/** What an expression input says of itself: whether its text reads. */
export type Validity = (id: string, ok: boolean) => void;

/** The problems the server found in a draft, each where it is. */
export function Issues({ issues }: { issues: readonly { path: string; message: string }[] }) {
  if (issues.length === 0) return null;
  return (
    <Alert color="red" variant="light" title={t("editor.config.issues", { count: issues.length })}>
      <List size="sm" spacing={4}>
        {issues.map((issue, i) => (
          <List.Item key={`${issue.path}-${String(i)}`}>
            <Text span fw={600} size="sm">
              {whereInWords(issue.path)}
            </Text>
            {": "}
            {issue.message}
          </List.Item>
        ))}
      </List>
    </Alert>
  );
}

export function BuilderFrame({ id, title, crumbs, spec, onUseJson, unreadable, saving, error, saveLabel, onSave, children }: {
  /** Names the frame's own inputs: ``{id}-json`` and ``{id}-save``. */
  id: string;
  title: string;
  crumbs: Crumb[];
  spec: unknown;
  /** The forms take this specification from the JSON tab. */
  onUseJson: (spec: unknown) => void;
  /** How many expressions don't read: saving waits for them. */
  unreadable: number;
  saving: boolean;
  error: unknown;
  saveLabel: string;
  /** Save this specification: the forms', or the JSON tab's when that is the tab open. */
  onSave: (spec: unknown) => void;
  children: ReactNode;
}) {
  const navigate = useNavigate();
  const [tab, setTab] = useState<string | null>("forms");
  const [revision, setRevision] = useState(0); // the forms start again from the specification the JSON gave them
  const [json, setJson] = useState("");
  const [jsonProblem, setJsonProblem] = useState<string | null>(null);
  const issues = isApiError(error) && error.status === 422 ? (error.problem.issues ?? []) : [];
  const fromJson = (): { spec: unknown } | null => {
    try {
      const read: unknown = parseJson(json); // amounts (*_minor) read exactly, as the server will
      if (typeof read !== "object" || read === null || Array.isArray(read)) throw new Error(t("matching.builder.jsonObject"));
      setJsonProblem(null);
      return { spec: read };
    } catch (thrown) {
      setJsonProblem(thrown instanceof Error ? thrown.message : String(thrown));
      return null;
    }
  };
  return (
    <>
      <PageHeader title={title} subtitle={t("matching.builder.intro")} crumbs={crumbs} />
      <Tabs
        value={tab}
        keepMounted={false}
        onChange={(next) => {
          if (next === "json") {
            setJson(stringifyJson(spec, 2));
            setJsonProblem(null);
          }
          setTab(next);
        }}
      >
        <Tabs.List mb="md">
          <Tabs.Tab value="forms">{t("matching.builder.forms")}</Tabs.Tab>
          <Tabs.Tab value="json">{t("matching.builder.json")}</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="forms">
          <Stack gap="lg" key={revision}>
            {children}
          </Stack>
        </Tabs.Panel>
        <Tabs.Panel value="json">
          <Paper withBorder radius="md" p="lg" shadow="xs">
            <Stack gap="sm">
              <Textarea
                id={`${id}-json`}
                label={t("matching.builder.jsonLabel")}
                description={t("matching.builder.jsonHelp")}
                autosize
                minRows={16}
                maxRows={40}
                spellCheck={false}
                styles={{ input: { fontFamily: "var(--mantine-font-family-monospace)", fontSize: 13 } }}
                value={json}
                error={jsonProblem ?? undefined}
                onChange={(event) => {
                  setJson(event.currentTarget.value);
                }}
              />
              <Group>
                <Button
                  variant="default"
                  onClick={() => {
                    const read = fromJson();
                    if (read === null) return;
                    onUseJson(read.spec);
                    setRevision((r) => r + 1);
                    setTab("forms");
                  }}
                >
                  {t("matching.builder.useJson")}
                </Button>
              </Group>
            </Stack>
          </Paper>
        </Tabs.Panel>
      </Tabs>
      <Stack gap="sm" mt="lg">
        {unreadable > 0 && (
          <Alert color="orange" variant="light">
            {t(unreadable === 1 ? "matching.builder.unreadableOne" : "matching.builder.unreadable", { count: unreadable })}
          </Alert>
        )}
        <Issues issues={issues} />
        {error !== null && issues.length === 0 && <ProblemNotice error={error} />}
        <Group gap="sm">
          <Button
            id={`${id}-save`}
            loading={saving}
            disabled={unreadable > 0}
            onClick={() => {
              if (tab !== "json") {
                onSave(spec);
                return;
              }
              const read = fromJson();
              if (read !== null) onSave(read.spec);
            }}
          >
            {saveLabel}
          </Button>
          <Button
            variant="subtle"
            color="gray"
            onClick={() => {
              void navigate(-1);
            }}
          >
            {t("editor.config.cancel")}
          </Button>
        </Group>
      </Stack>
    </>
  );
}

/** Which expressions of a builder don't read, by input: what ``ExprInput`` reports, kept in one place. */
export function useUnreadable(): [number, Validity] {
  const [invalid, setInvalid] = useState<ReadonlySet<string>>(new Set());
  const onValidity = useCallback<Validity>((id, ok) => {
    setInvalid((was) => {
      if (ok === !was.has(id)) return was;
      const next = new Set(was);
      if (ok) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);
  return [invalid.size, onValidity];
}
