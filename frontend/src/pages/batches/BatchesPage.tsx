// Journal batches (Stage 9b; Closewise's design since Stage 14): journals submitted, approved and rejected together.
// The list pages through the working entity's batches, newest first, and a preparer starts a new one here.

import { Add } from "@carbon/icons-react";
import { Anchor, Button, Group, Modal, Paper, Select, Stack, Text, TextInput } from "@mantine/core";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { newId } from "../../api/ids";
import { useBatches, useCreateBatch, usePeriods } from "../../api/queries";
import type { BatchStatus, BatchSummary } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice, StatusTag } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { DataGrid, type GridColumn } from "../../ui/DataGrid";
import { Empty, type Crumb } from "../../ui/page";

const STATUSES: BatchStatus[] = ["draft", "pending_approval", "approved", "cancelled"];
const CRUMBS: Crumb[] = [{ label: t("nav.module.journals") }, { label: t("batches.title") }];

export function BatchesPage() {
  const workspace = useWorkspace();
  const periods = usePeriods();
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  const [status, setStatus] = useState<BatchStatus | "">("");
  const [cursors, setCursors] = useState<string[]>([]); // the cursor of each page after the first
  const cursor = cursors.at(-1);
  const batches = useBatches(
    {
      ...(entity === undefined ? {} : { entity_id: entity }),
      ...(status === "" ? {} : { status }),
      ...(cursor === undefined ? {} : { cursor }),
    },
    entity !== undefined,
  );
  const [creating, setCreating] = useState(false);
  if (entity === undefined) {
    return <PageHeader title={t("batches.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  }
  const canPrepare = workspace.can("journal.prepare", entity);
  const next = batches.data?.next_cursor ?? null;
  return (
    <>
      <PageHeader
        title={t("batches.title")}
        subtitle={t("batches.intro")}
        crumbs={CRUMBS}
        actions={
          canPrepare && (
            <Button
              leftSection={<Add size={16} />}
              onClick={() => {
                setCreating(true);
              }}
            >
              {t("batches.new")}
            </Button>
          )
        }
      />
      <Stack gap="md">
        <Paper withBorder radius="md" p="md" aria-label={t("journals.filters")} component="section">
          <Group gap="lg" align="flex-end">
            <Select
              id="batch-status"
              label={t("batches.filter.status")}
              w={220}
              allowDeselect={false}
              data={[
                { value: "", label: t("batches.filter.any") },
                ...STATUSES.map((s) => ({ value: s, label: t(`status.${s}`) })),
              ]}
              value={status}
              onChange={(value) => {
                setStatus(value ?? "");
                setCursors([]);
              }}
            />
          </Group>
        </Paper>
        <div aria-busy={batches.isFetching}>
          {batches.isPending ? (
            <Loading />
          ) : batches.isError ? (
            <ProblemNotice error={batches.error} onRetry={() => void batches.refetch()} />
          ) : batches.data.items.length === 0 ? (
            <Paper withBorder radius="md" p="xl">
              <Empty>{t("batches.empty")}</Empty>
            </Paper>
          ) : (
            <BatchGrid items={batches.data.items} />
          )}
        </div>
        {(cursors.length > 0 || next !== null) && (
          <Group component="nav" aria-label={t("journals.page", { page: cursors.length + 1 })} justify="flex-end" gap="xs">
            <Button
              variant="subtle"
              size="xs"
              disabled={cursors.length === 0}
              onClick={() => {
                setCursors((list) => list.slice(0, -1));
              }}
            >
              {t("journals.previous")}
            </Button>
            <Text size="sm" c="dimmed">
              {t("journals.page", { page: cursors.length + 1 })}
            </Text>
            <Button
              variant="subtle"
              size="xs"
              disabled={next === null}
              onClick={() => {
                if (next !== null) setCursors((list) => [...list, next]);
              }}
            >
              {t("journals.next")}
            </Button>
          </Group>
        )}
      </Stack>
      {creating && (
        <NewBatch
          entity={entity}
          onClose={() => {
            setCreating(false);
          }}
        />
      )}
    </>
  );
}

function BatchGrid({ items }: { items: BatchSummary[] }) {
  const columns: GridColumn<BatchSummary>[] = [
    {
      colId: "description",
      headerName: t("batches.col.description"),
      field: "description",
      flex: 2,
      minWidth: 260,
      pinned: "left",
      cellRenderer: ({ data }: { data?: BatchSummary }) =>
        data && (
          <Anchor component={Link} to={`/batches/${data.batch_id}`} fw={600} size="sm">
            {data.description}
          </Anchor>
        ),
    },
    {
      colId: "status",
      headerName: t("journals.col.status"),
      field: "status",
      width: 170,
      cellRenderer: ({ data }: { data?: BatchSummary }) => data && <StatusTag status={data.status} />,
    },
    {
      colId: "journals",
      headerName: t("batches.col.journals"),
      field: "journal_count",
      type: "rightAligned",
      width: 120,
    },
    {
      colId: "approval",
      headerName: t("batches.col.approval"),
      width: 150,
      valueGetter: ({ data }) =>
        data?.status === "pending_approval" && data.current_level !== null && data.required_levels !== null
          ? t("journals.level", { level: data.current_level, levels: data.required_levels })
          : "",
    },
    {
      colId: "createdBy",
      headerName: t("batches.col.createdBy"),
      field: "created_by",
      width: 170,
      cellRenderer: ({ data }: { data?: BatchSummary }) => data && <PersonName id={data.created_by} />,
    },
    {
      colId: "created",
      headerName: t("batches.col.created"),
      field: "created_at",
      width: 190,
      valueFormatter: ({ value }: { value?: string }) => (value === undefined ? "" : formatDateTime(value)),
    },
  ];
  return <DataGrid rows={items} columns={columns} label={t("batches.title")} rowId={(b) => b.batch_id} />;
}

function NewBatch({ entity, onClose }: { entity: string; onClose: () => void }) {
  const navigate = useNavigate();
  const create = useCreateBatch();
  const [description, setDescription] = useState("");
  const [key] = useState(newId); // one key for this dialog: sending again can't make a second batch
  const ready = description.trim() !== "" && !create.isPending;
  const submit = () => {
    create.mutate(
      { entityId: entity, description: description.trim(), key },
      {
        onSuccess: (batch) => {
          void navigate(`/batches/${batch.batch_id}`);
        },
      },
    );
  };
  return (
    <Modal
      opened
      onClose={onClose}
      title={t("batches.create.title", { entity })}
      closeButtonProps={{ "aria-label": t("app.close") }}
      size="lg"
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (ready) submit();
        }}
      >
        <Stack gap="md">
          <TextInput
            id="batch-description"
            label={t("batches.create.description")}
            description={t("batches.create.help")}
            value={description}
            maxLength={500}
            data-autofocus
            onChange={(event) => {
              setDescription(event.currentTarget.value);
            }}
          />
          {create.isError && <ProblemNotice error={create.error} />}
          <Group justify="flex-end" gap="sm">
            <Button variant="default" onClick={onClose}>
              {t("batches.create.back")}
            </Button>
            <Button type="submit" disabled={!ready} loading={create.isPending}>
              {t("batches.create.submit")}
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
