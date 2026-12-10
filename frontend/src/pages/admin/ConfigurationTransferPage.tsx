// Configuration moved between installs (Stage 16a, ADR-0040): the active versions of the kinds chosen, exported as a
// bundle; a bundle from another install imported here as drafts, which then go through maker-checker as any other.
// An import is checked first: what it would make here is listed before anything is made.

import { Anchor, Button, Checkbox, Group, SimpleGrid, Stack, Text } from "@mantine/core";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { governanceApi } from "../../api/endpoints";
import { newId } from "../../api/ids";
import { parseJson, stringifyJson } from "../../api/json";
import type { ConfigurationImported } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { PageHeader, ProblemNotice } from "../../components/common";
import { formatDate } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { FilePicker, Panel, RecordTable, type Crumb, type TableColumn } from "../../ui/page";
import { KINDS, kindByConfigKind } from "./kinds";

const CRUMBS: Crumb[] = [
  { label: t("nav.admin") },
  { label: t("configs.title"), to: "/admin/configurations" },
  { label: t("transfer.title") },
];

/** Where a configuration is read: its builder's page, or Administration's. */
function configPath(configKind: string, configId: string): string | undefined {
  const kind = kindByConfigKind(configKind);
  if (kind === undefined) return undefined;
  return `${kind.builder ?? `/admin/configurations/${kind.resource}`}/${encodeURIComponent(configId)}`;
}

function save(fileName: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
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

export function ConfigurationTransferPage() {
  const workspace = useWorkspace();
  const reads = workspace.can("config.read");
  const authors = workspace.can("config.author");
  return (
    <>
      <PageHeader
        title={t("transfer.title")}
        subtitle={reads ? t("transfer.intro") : t("configs.notAllowed")}
        crumbs={CRUMBS}
      />
      <Stack gap="lg">
        {reads && <ExportPanel />}
        {authors && <ImportPanel />}
      </Stack>
    </>
  );
}

function ExportPanel() {
  const [chosen, setChosen] = useState<string[]>(KINDS.map((k) => k.configKind));
  const exporting = useMutation({ mutationFn: (kinds: string[]) => governanceApi.exportConfiguration(kinds) });
  return (
    <Panel title={t("transfer.export")}>
      <Stack gap="md">
        <Text size="sm">{t("transfer.exportIntro")}</Text>
        <Checkbox.Group label={t("transfer.kinds")} value={chosen} onChange={setChosen}>
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="xs" mt="xs">
            {KINDS.map((k) => (
              <Checkbox key={k.configKind} value={k.configKind} label={t(k.label)} />
            ))}
          </SimpleGrid>
        </Checkbox.Group>
        {exporting.isError && <ProblemNotice error={exporting.error} />}
        {exporting.isSuccess && (
          <Text size="sm" role="status">
            {t("transfer.exported", { count: exporting.data.items.length })}
          </Text>
        )}
        <Group>
          <Button
            disabled={chosen.length === 0}
            loading={exporting.isPending}
            onClick={() => {
              exporting.mutate(chosen, {
                onSuccess: (bundle) => {
                  save(`closewise-configuration-${bundle.exported_at.slice(0, 10)}.json`, stringifyJson(bundle, 2));
                },
              });
            }}
          >
            {t("transfer.exportButton")}
          </Button>
        </Group>
      </Stack>
    </Panel>
  );
}

interface Picked {
  name: string;
  bundle: unknown;
  keys: { check: string; run: string };
}

function ImportPanel() {
  const [picked, setPicked] = useState<Picked | null>(null);
  const [unreadable, setUnreadable] = useState(false);
  const check = useMutation({
    mutationFn: (p: Picked) => governanceApi.importConfiguration(p.bundle, true, p.keys.check),
  });
  const run = useMutation({ mutationFn: (p: Picked) => governanceApi.importConfiguration(p.bundle, false, p.keys.run) });
  const pick = (file: File | undefined) => {
    setPicked(null);
    setUnreadable(false);
    check.reset();
    run.reset();
    if (file === undefined) return;
    void file.text().then((text) => {
      let bundle: unknown;
      try {
        bundle = parseJson(text);
      } catch {
        bundle = undefined;
      }
      const isBundle =
        typeof bundle === "object" && bundle !== null && (bundle as { format?: unknown }).format === "closewise.configuration";
      if (!isBundle) {
        setUnreadable(true);
        return;
      }
      const next = { name: file.name, bundle, keys: { check: newId(), run: newId() } };
      setPicked(next);
      check.mutate(next);
    });
  };
  const created = (check.data?.items ?? []).filter((i) => i.outcome === "created").length;
  return (
    <Panel title={t("transfer.import")}>
      <Stack gap="md">
        <Text size="sm">{t("transfer.importIntro")}</Text>
        <Group>
          <FilePicker id="transfer-file" label={t("transfer.file")} accept=".json,application/json" onFile={pick} />
        </Group>
        {unreadable && (
          <Text size="sm" c="red" role="alert">
            {t("transfer.notABundle")}
          </Text>
        )}
        {check.isError && <ProblemNotice error={check.error} issues />}
        {picked !== null && check.isSuccess && !run.isSuccess && (
          <>
            <Outcomes title={t("transfer.checked", { name: picked.name })} items={check.data.items} />
            {run.isError && <ProblemNotice error={run.error} issues />}
            {created === 0 ? (
              <Text size="sm">{t("transfer.nothingNew")}</Text>
            ) : (
              <Group>
                <Button
                  loading={run.isPending}
                  onClick={() => {
                    run.mutate(picked);
                  }}
                >
                  {t("transfer.importButton", { count: created })}
                </Button>
              </Group>
            )}
          </>
        )}
        {run.isSuccess && (
          <>
            <Text size="sm" role="status">
              {t("transfer.imported", { count: run.data.items.filter((i) => i.outcome === "created").length })}
            </Text>
            <Outcomes title={t("transfer.made")} items={run.data.items} links />
          </>
        )}
      </Stack>
    </Panel>
  );
}

function Outcomes({ title, items, links = false }: { title: string; items: ConfigurationImported[]; links?: boolean }) {
  const columns: TableColumn<ConfigurationImported>[] = [
    {
      key: "kind",
      header: t("transfer.col.kind"),
      cell: (item) => {
        const kind = kindByConfigKind(item.kind);
        return kind === undefined ? item.kind : t(kind.label);
      },
    },
    {
      key: "id",
      header: t("transfer.col.id"),
      cell: (item) => {
        const to = configPath(item.kind, item.config_id);
        return links && to !== undefined && item.outcome === "created" ? (
          <Anchor component={Link} to={to}>
            {item.config_id}
          </Anchor>
        ) : (
          item.config_id
        );
      },
    },
    {
      key: "outcome",
      header: t("transfer.col.outcome"),
      cell: (item) =>
        item.outcome === "created"
          ? t("transfer.created", { version: item.version })
          : t("transfer.unchanged", { version: item.version }),
    },
    { key: "effective", header: t("transfer.col.effective"), cell: (item) => formatDate(item.effective_from) },
  ];
  return (
    <RecordTable<ConfigurationImported>
      label={title}
      rows={items}
      rowKey={(item) => `${item.kind}:${item.config_id}`}
      columns={columns}
    />
  );
}
