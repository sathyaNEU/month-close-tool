// Journal batches (Stage 9b): journals submitted, approved and rejected together. The list pages through the working
// entity's batches, newest first, and a preparer starts a new one here.

import {
  Button,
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
  TableToolbar,
  TableToolbarContent,
  TextInput,
} from "@carbon/react";
import { Add } from "@carbon/icons-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { newId } from "../../api/ids";
import { useBatches, useCreateBatch, usePeriods } from "../../api/queries";
import type { BatchStatus, BatchSummary } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice, StatusTag } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";

const STATUSES: BatchStatus[] = ["draft", "pending_approval", "approved", "cancelled"];

export function BatchesPage() {
  const workspace = useWorkspace();
  const periods = usePeriods();
  const { entity } = useWorkingContext(periods.data?.items ?? []);
  const [status, setStatus] = useState<BatchStatus | "">("");
  const [cursors, setCursors] = useState<string[]>([]); // the cursor of each page after the first
  const cursor = cursors.at(-1);
  const batches = useBatches(
    { ...(entity === undefined ? {} : { entity_id: entity }), ...(status === "" ? {} : { status }), ...(cursor === undefined ? {} : { cursor }) },
    entity !== undefined,
  );
  const [creating, setCreating] = useState(false);
  if (entity === undefined) return <PageHeader title={t("batches.title")} subtitle={t("context.pickEntity")} />;
  const canPrepare = workspace.can("journal.prepare", entity);
  return (
    <>
      <PageHeader
        title={t("batches.title")}
        subtitle={t("batches.intro")}
        actions={
          canPrepare && (
            <Button
              renderIcon={Add}
              onClick={() => {
                setCreating(true);
              }}
            >
              {t("batches.new")}
            </Button>
          )
        }
      />
      <TableContainer aria-busy={batches.isFetching}>
        <TableToolbar aria-label={t("batches.title")}>
          <TableToolbarContent className="journal-filters">
            <Select
              id="batch-status"
              labelText={t("batches.filter.status")}
              inline
              size="sm"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value as BatchStatus | "");
                setCursors([]);
              }}
            >
              <SelectItem value="" text={t("batches.filter.any")} />
              {STATUSES.map((s) => (
                <SelectItem key={s} value={s} text={t(`status.${s}`)} />
              ))}
            </Select>
          </TableToolbarContent>
        </TableToolbar>
        {batches.isPending ? (
          <Loading />
        ) : batches.isError ? (
          <ProblemNotice error={batches.error} onRetry={() => void batches.refetch()} />
        ) : batches.data.items.length === 0 ? (
          <p className="empty-state">{t("batches.empty")}</p>
        ) : (
          <BatchTable items={batches.data.items} />
        )}
      </TableContainer>
      <div className="pager">
        <Button
          kind="ghost"
          size="sm"
          disabled={cursors.length === 0}
          onClick={() => {
            setCursors((list) => list.slice(0, -1));
          }}
        >
          {t("journals.previous")}
        </Button>
        <span className="muted">{t("journals.page", { page: cursors.length + 1 })}</span>
        <Button
          kind="ghost"
          size="sm"
          disabled={(batches.data?.next_cursor ?? null) === null}
          onClick={() => {
            const next = batches.data?.next_cursor ?? null;
            if (next !== null) setCursors((list) => [...list, next]);
          }}
        >
          {t("journals.next")}
        </Button>
      </div>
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

function BatchTable({ items }: { items: BatchSummary[] }) {
  return (
    <div className="table-scroll" role="region" aria-label={t("batches.title")} tabIndex={0}>
      <Table size="md" aria-label={t("batches.title")}>
        <TableHead>
          <TableRow>
            <TableHeader>{t("batches.col.description")}</TableHeader>
            <TableHeader>{t("journals.col.status")}</TableHeader>
            <TableHeader className="cell-number">{t("batches.col.journals")}</TableHeader>
            <TableHeader>{t("batches.col.approval")}</TableHeader>
            <TableHeader>{t("batches.col.createdBy")}</TableHeader>
            <TableHeader>{t("batches.col.created")}</TableHeader>
          </TableRow>
        </TableHead>
        <TableBody>
          {items.map((b) => (
            <TableRow key={b.batch_id}>
              <TableCell>
                <Link to={`/batches/${b.batch_id}`}>{b.description}</Link>
              </TableCell>
              <TableCell>
                <StatusTag status={b.status} />
              </TableCell>
              <TableCell className="cell-number">{b.journal_count}</TableCell>
              <TableCell>
                {b.status === "pending_approval" && b.current_level !== null && b.required_levels !== null
                  ? t("journals.level", { level: b.current_level, levels: b.required_levels })
                  : ""}
              </TableCell>
              <TableCell>
                <PersonName id={b.created_by} />
              </TableCell>
              <TableCell>{formatDateTime(b.created_at)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function NewBatch({ entity, onClose }: { entity: string; onClose: () => void }) {
  const navigate = useNavigate();
  const create = useCreateBatch();
  const [description, setDescription] = useState("");
  const [key] = useState(newId); // one key for this dialog: sending again can't make a second batch
  return (
    <Modal
      open
      modalHeading={t("batches.create.title", { entity })}
      primaryButtonText={t("batches.create.submit")}
      secondaryButtonText={t("batches.create.back")}
      primaryButtonDisabled={description.trim() === "" || create.isPending}
      onRequestClose={onClose}
      onRequestSubmit={() => {
        create.mutate(
          { entityId: entity, description: description.trim(), key },
          {
            onSuccess: (batch) => {
              void navigate(`/batches/${batch.batch_id}`);
            },
          },
        );
      }}
    >
      <TextInput
        id="batch-description"
        labelText={t("batches.create.description")}
        helperText={t("batches.create.help")}
        value={description}
        maxLength={500}
        onChange={(e) => {
          setDescription(e.target.value);
        }}
      />
      {create.isError && <ProblemNotice error={create.error} lowContrast />}
    </Modal>
  );
}
