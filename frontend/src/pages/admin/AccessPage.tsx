// Roles and assignments (Stage 9c): who holds which role where, granting a role to a colleague found by name, and
// revoking one. Access administration is global, and nobody grants themselves a role (the server's rules).
// Stage 12a: found on the server by a part of a person's id or name, a role or a scope, a page at a time.

import {
  Button,
  ComboBox,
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
  TableToolbarSearch,
} from "@carbon/react";
import { Add } from "@carbon/icons-react";
import { useState } from "react";

import { useAccessChanges, useAssignments, useRoles } from "../../api/queries";
import type { Assignment, Person } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { PeoplePicker } from "../../components/PeoplePicker";
import { Pager, useDebounced, usePager } from "../../components/Pager";
import { GroupGrants } from "./GroupGrants";
import { DirectoryNotice, LeaverTag } from "./Leavers";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";

export function AccessPage() {
  const workspace = useWorkspace();
  if (!workspace.can("access.read", "GLOBAL")) {
    return <PageHeader title={t("access.title")} subtitle={t("access.notAllowed")} />;
  }
  return <Access mayGrant={workspace.can("access.grant", "GLOBAL")} />;
}

function Access({ mayGrant }: { mayGrant: boolean }) {
  const { revoke } = useAccessChanges();
  const [filter, setFilter] = useState("");
  const q = useDebounced(filter.trim());
  const pager = usePager({ q });
  const assignments = useAssignments({ ...(q === "" ? {} : { q }), ...(pager.cursor ? { cursor: pager.cursor } : {}) });
  const [granting, setGranting] = useState(false);
  const [revoking, setRevoking] = useState<Assignment | null>(null);
  const shown = assignments.data?.items ?? [];
  return (
    <>
      <PageHeader
        title={t("access.title")}
        subtitle={t("access.intro")}
        actions={
          mayGrant && (
            <Button
              renderIcon={Add}
              onClick={() => {
                setGranting(true);
              }}
            >
              {t("access.grant")}
            </Button>
          )
        }
      />
      {revoke.isError && <ProblemNotice error={revoke.error} />}
      <DirectoryNotice />
      <TableContainer aria-busy={assignments.isFetching}>
        <TableToolbar aria-label={t("access.title")}>
          <TableToolbarContent>
            <TableToolbarSearch
              persistent
              labelText={t("access.filter")}
              placeholder={t("access.filter")}
              onChange={(e) => {
                setFilter(typeof e === "string" ? e : e.target.value);
              }}
            />
          </TableToolbarContent>
        </TableToolbar>
        {assignments.isPending ? (
          <Loading />
        ) : assignments.isError ? (
          <ProblemNotice error={assignments.error} onRetry={() => void assignments.refetch()} />
        ) : (
          <div className="table-scroll" role="region" aria-label={t("access.title")} tabIndex={0}>
            <Table size="md" aria-label={t("access.title")}>
              <TableHead>
                <TableRow>
                  <TableHeader>{t("access.col.person")}</TableHeader>
                  <TableHeader>{t("access.col.role")}</TableHeader>
                  <TableHeader>{t("access.col.scope")}</TableHeader>
                  <TableHeader>{t("access.col.grantedBy")}</TableHeader>
                  <TableHeader>{t("access.col.granted")}</TableHeader>
                  {mayGrant && <TableHeader>{""}</TableHeader>}
                </TableRow>
              </TableHead>
              <TableBody>
                {shown.map((a) => (
                  <TableRow key={a.assignment_id}>
                    <TableCell>
                      <PersonName id={a.user_id} /> <span className="muted">({a.user_id})</span> <LeaverTag item={a} />
                    </TableCell>
                    <TableCell>
                      <code className="column-name">{a.role}</code>
                    </TableCell>
                    <TableCell>{a.scope}</TableCell>
                    <TableCell>
                      <PersonName id={a.granted_by} />
                    </TableCell>
                    <TableCell className="cell-date">{formatDateTime(a.granted_at)}</TableCell>
                    {mayGrant && (
                      <TableCell>
                        <Button
                          kind="ghost"
                          size="sm"
                          onClick={() => {
                            setRevoking(a);
                          }}
                        >
                          {t("access.revoke")}
                          <span className="cds--visually-hidden">
                            {" "}
                            {a.role} {a.scope} {a.user_id}
                          </span>
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </TableContainer>
      <Pager pager={pager} nextCursor={assignments.data?.next_cursor} busy={assignments.isPlaceholderData} />
      <GroupGrants mayGrant={mayGrant} />
      {granting && (
        <Grant
          onClose={() => {
            setGranting(false);
          }}
        />
      )}
      <Modal
        open={revoking !== null}
        danger
        modalHeading={t("access.revoke.title")}
        primaryButtonText={t("access.revoke")}
        secondaryButtonText={t("journal.confirm.back")}
        onRequestClose={() => {
          setRevoking(null);
        }}
        onRequestSubmit={() => {
          if (revoking !== null) revoke.mutate(revoking.assignment_id);
          setRevoking(null);
        }}
      >
        {revoking !== null && (
          <p>{t("access.revoke.detail", { role: revoking.role, scope: revoking.scope, user: revoking.user_id })}</p>
        )}
      </Modal>
    </>
  );
}

function Grant({ onClose }: { onClose: () => void }) {
  const workspace = useWorkspace();
  const roles = useRoles();
  const { grant } = useAccessChanges();
  const [person, setPerson] = useState<Person | null>(null);
  const [role, setRole] = useState("");
  const [scope, setScope] = useState<string>("");
  const scopes = ["GLOBAL", ...workspace.entities];
  const ready = person !== null && role !== "" && /^(GLOBAL|[A-Z0-9]{2,16})$/.test(scope);
  return (
    <Modal
      open
      modalHeading={t("access.grant.title")}
      primaryButtonText={t("access.grant")}
      secondaryButtonText={t("journal.confirm.back")}
      primaryButtonDisabled={!ready || grant.isPending}
      onRequestClose={onClose}
      onRequestSubmit={() => {
        if (person === null) return;
        grant.mutate({ user_id: person.user_id, role, scope }, { onSuccess: onClose });
      }}
    >
      <div className="modal-form">
        <PeoplePicker
          id="grant-person"
          label={t("access.grant.person")}
          exclude={[workspace.me.user_id]}
          onChange={setPerson}
        />
        <Select
          id="grant-role"
          labelText={t("access.grant.role")}
          value={role}
          onChange={(e) => {
            setRole(e.target.value);
          }}
        >
          <SelectItem value="" text={t("access.grant.pickRole")} />
          {(roles.data?.items ?? []).map((r) => (
            <SelectItem key={r.role} value={r.role} text={r.role} />
          ))}
        </Select>
        <ComboBox<string>
          id="grant-scope"
          titleText={t("access.grant.scope")}
          helperText={t("access.grant.scopeHelp")}
          items={scopes}
          allowCustomValue
          onChange={({ selectedItem, inputValue }) => {
            setScope((selectedItem ?? inputValue ?? "").trim().toUpperCase());
          }}
          onInputChange={(text) => {
            setScope(text.trim().toUpperCase());
          }}
        />
        {grant.isError && <ProblemNotice error={grant.error} lowContrast />}
      </div>
    </Modal>
  );
}
