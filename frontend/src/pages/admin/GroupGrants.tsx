// Roles granted to groups (Stage 13a, ADR-0028): a group as the workspace names it holds a role in a scope, and its
// members hold it while the app knows them as members (it reads a person's groups when they sign in). Nobody grants a
// role to their own group (the server's rule).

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
  TextInput,
} from "@carbon/react";
import { Add } from "@carbon/icons-react";
import { useState } from "react";

import { useGroupAssignments, useGroupChanges, useRoles } from "../../api/queries";
import type { GroupAssignment } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PersonName, ProblemNotice } from "../../components/common";
import { Pager, useDebounced, usePager } from "../../components/Pager";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";

const SCOPE = /^(GLOBAL|[A-Z0-9]{2,16})$/;

export function GroupGrants({ mayGrant }: { mayGrant: boolean }) {
  const { me } = useWorkspace();
  const { revoke } = useGroupChanges();
  const [filter, setFilter] = useState("");
  const q = useDebounced(filter.trim());
  const pager = usePager({ q });
  const grants = useGroupAssignments({ ...(q === "" ? {} : { q }), ...(pager.cursor ? { cursor: pager.cursor } : {}) });
  const [granting, setGranting] = useState(false);
  const [revoking, setRevoking] = useState<GroupAssignment | null>(null);
  const shown = grants.data?.items ?? [];
  return (
    <section className="journal-section" aria-labelledby="group-grants">
      <div className="pii-section__header">
        <h2 id="group-grants" className="section-title">
          {t("groups.title")}
        </h2>
        {mayGrant && (
          <Button
            kind="tertiary"
            size="sm"
            renderIcon={Add}
            disabled={!me.groups_known}
            onClick={() => {
              setGranting(true);
            }}
          >
            {t("groups.grant")}
          </Button>
        )}
      </div>
      <p className="muted">{t("groups.intro")}</p>
      {mayGrant && !me.groups_known && <p className="muted">{t("groups.unknownYours")}</p>}
      {revoke.isError && <ProblemNotice error={revoke.error} />}
      <TableContainer aria-busy={grants.isFetching}>
        <TableToolbar aria-label={t("groups.title")}>
          <TableToolbarContent>
            <TableToolbarSearch
              persistent
              id="group-filter"
              labelText={t("groups.filter")}
              placeholder={t("groups.filter")}
              onChange={(e) => {
                setFilter(typeof e === "string" ? e : e.target.value);
              }}
            />
          </TableToolbarContent>
        </TableToolbar>
        {grants.isPending ? (
          <Loading />
        ) : grants.isError ? (
          <ProblemNotice error={grants.error} onRetry={() => void grants.refetch()} />
        ) : shown.length === 0 ? (
          <p className="empty-state">{t("groups.empty")}</p>
        ) : (
          <div className="table-scroll" role="region" aria-label={t("groups.title")} tabIndex={0}>
            <Table size="md" aria-label={t("groups.title")}>
              <TableHead>
                <TableRow>
                  <TableHeader>{t("groups.col.group")}</TableHeader>
                  <TableHeader>{t("access.col.role")}</TableHeader>
                  <TableHeader>{t("access.col.scope")}</TableHeader>
                  <TableHeader className="cell-number">{t("groups.col.members")}</TableHeader>
                  <TableHeader>{t("access.col.grantedBy")}</TableHeader>
                  <TableHeader>{t("access.col.granted")}</TableHeader>
                  {mayGrant && <TableHeader>{""}</TableHeader>}
                </TableRow>
              </TableHead>
              <TableBody>
                {shown.map((g) => (
                  <TableRow key={g.assignment_id}>
                    <TableCell>{g.group}</TableCell>
                    <TableCell>
                      <code className="column-name">{g.role}</code>
                    </TableCell>
                    <TableCell>{g.scope}</TableCell>
                    <TableCell className="cell-number">{g.members_known}</TableCell>
                    <TableCell>
                      <PersonName id={g.granted_by} />
                    </TableCell>
                    <TableCell className="cell-date">{formatDateTime(g.granted_at)}</TableCell>
                    {mayGrant && (
                      <TableCell>
                        <Button
                          kind="ghost"
                          size="sm"
                          onClick={() => {
                            setRevoking(g);
                          }}
                        >
                          {t("access.revoke")}
                          <span className="cds--visually-hidden">
                            {" "}
                            {g.role} {g.scope} {g.group}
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
      <Pager pager={pager} nextCursor={grants.data?.next_cursor} busy={grants.isPlaceholderData} />
      {granting && (
        <GroupGrant
          onClose={() => {
            setGranting(false);
          }}
        />
      )}
      <Modal
        open={revoking !== null}
        danger
        modalHeading={t("groups.revoke.title")}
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
          <p>{t("groups.revoke.detail", { role: revoking.role, scope: revoking.scope, group: revoking.group })}</p>
        )}
      </Modal>
    </section>
  );
}

function GroupGrant({ onClose }: { onClose: () => void }) {
  const workspace = useWorkspace();
  const roles = useRoles();
  const { grant } = useGroupChanges();
  const [group, setGroup] = useState("");
  const [role, setRole] = useState("");
  const [scope, setScope] = useState<string>("");
  const scopes = ["GLOBAL", ...workspace.entities];
  const name = group.trim();
  const ready = name !== "" && !/[,;]/.test(name) && role !== "" && SCOPE.test(scope);
  return (
    <Modal
      open
      modalHeading={t("groups.grant")}
      primaryButtonText={t("access.grant")}
      secondaryButtonText={t("journal.confirm.back")}
      primaryButtonDisabled={!ready || grant.isPending}
      onRequestClose={onClose}
      onRequestSubmit={() => {
        grant.mutate({ group: name, role, scope }, { onSuccess: onClose });
      }}
    >
      <div className="modal-form">
        <TextInput
          id="grant-group"
          labelText={t("groups.grant.group")}
          helperText={t("groups.grant.groupHelp")}
          maxLength={255}
          value={group}
          onChange={(e) => {
            setGroup(e.target.value);
          }}
        />
        <Select
          id="grant-group-role"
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
          id="grant-group-scope"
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
