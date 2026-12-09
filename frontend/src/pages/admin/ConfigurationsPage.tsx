// Configurations (Stage 9c): every kind the platform configures, and a kind's configurations with their latest
// versions. Each change goes through maker-checker: a draft, submitted, approved by someone else, then activated.

import {
  Button,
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
} from "@carbon/react";
import { Add } from "@carbon/icons-react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { useConfigs } from "../../api/queries";
import type { ConfigStatus, ConfigVersionSummary } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { KINDS, kindOf, type Kind } from "./kinds";

export const STATUS_TAG: Record<ConfigStatus, "gray" | "blue" | "teal" | "green" | "cool-gray"> = {
  draft: "gray",
  submitted: "blue",
  approved: "teal",
  active: "green",
  retired: "cool-gray",
};

export function ConfigStatusTag({ status }: { status: ConfigStatus }) {
  return (
    <Tag type={STATUS_TAG[status]} size="sm">
      {t(`config.status.${status}`)}
    </Tag>
  );
}

export function ConfigurationsPage() {
  const workspace = useWorkspace();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const kind = kindOf(params.get("kind") ?? undefined) ?? KINDS[0];
  if (!workspace.can("config.read") || kind === undefined) {
    return <PageHeader title={t("configs.title")} subtitle={t("configs.notAllowed")} />;
  }
  const authorsGlobally = workspace.can("config.author", "GLOBAL");
  return (
    <>
      <PageHeader
        title={t("configs.title")}
        subtitle={t("configs.intro")}
        actions={
          (kind.entityScoped ? workspace.can("config.author") : authorsGlobally) && (
            <Button
              renderIcon={Add}
              onClick={() => {
                void navigate(`/admin/configurations/${kind.resource}/new`);
              }}
            >
              {t("configs.new")}
            </Button>
          )
        }
      />
      <div className="helper-block">
        <Select
          id="config-kind"
          labelText={t("configs.kind")}
          value={kind.resource}
          onChange={(e) => {
            setParams({ kind: e.target.value }, { replace: true });
          }}
        >
          {KINDS.map((k) => (
            <SelectItem key={k.resource} value={k.resource} text={t(k.label)} />
          ))}
        </Select>
      </div>
      <KindTable kind={kind} />
    </>
  );
}

function waiting(v: ConfigVersionSummary): boolean {
  return v.allowed_actions.some((a) => a === "approve" || a === "activate");
}

function KindTable({ kind }: { kind: Kind }) {
  const configs = useConfigs(kind.resource);
  if (configs.isPending) return <Loading />;
  if (configs.isError) return <ProblemNotice error={configs.error} onRetry={() => void configs.refetch()} />;
  const items = configs.data.items;
  if (items.length === 0) return <p className="empty-state">{t("configs.none", { kind: t(kind.label) })}</p>;
  return (
    <TableContainer>
      <div className="table-scroll" role="region" aria-label={t(kind.label)} tabIndex={0}>
        <Table size="md" aria-label={t(kind.label)}>
          <TableHead>
            <TableRow>
              <TableHeader>{t("configs.col.id")}</TableHeader>
              <TableHeader>{t("configs.col.version")}</TableHeader>
              <TableHeader>{t("configs.col.status")}</TableHeader>
              {kind.entityScoped && <TableHeader>{t("configs.col.entities")}</TableHeader>}
              <TableHeader>{t("configs.col.effective")}</TableHeader>
              <TableHeader>{t("configs.col.changedBy")}</TableHeader>
              <TableHeader>{t("configs.col.changed")}</TableHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {items.map((v) => (
              <TableRow key={v.config_id}>
                <TableCell>
                  <Link to={`/admin/configurations/${kind.resource}/${encodeURIComponent(v.config_id)}`}>
                    <code className="column-name">{v.config_id}</code>
                  </Link>
                  {waiting(v) && (
                    <Tag type="purple" size="sm">
                      {t("configs.yourTurn")}
                    </Tag>
                  )}
                </TableCell>
                <TableCell className="cell-number">{v.version}</TableCell>
                <TableCell>
                  <ConfigStatusTag status={v.status} />
                </TableCell>
                {kind.entityScoped && <TableCell>{v.entity_ids.join(", ")}</TableCell>}
                <TableCell className="cell-date">{formatDate(v.effective_from)}</TableCell>
                <TableCell>
                  <PersonName id={v.authors.at(-1) ?? v.created_by} />
                </TableCell>
                <TableCell className="cell-date">{formatDateTime(v.created_at)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </TableContainer>
  );
}
