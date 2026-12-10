// Roles and assignments (Stage 9c; Closewise's design since Stage 14): who holds which role where, granting a role to a
// colleague found by name, and revoking one. Access administration is global, and nobody grants themselves a role (the
// server's rules). Stage 12a: found on the server by a part of a person's id or name, a role or a scope, a page at a
// time.

import { Add, Search } from "@carbon/icons-react";
import { Button, Group, Modal, Paper, Stack, Text, TextInput, VisuallyHidden } from "@mantine/core";
import { useState } from "react";

import { useAccessChanges, useAssignments } from "../../api/queries";
import type { Assignment, Person } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { PeoplePicker } from "../../components/PeoplePicker";
import { Pager, useDebounced, usePager } from "../../components/Pager";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { ConfirmDialog, Empty, RecordTable, type Crumb } from "../../ui/page";
import { RoleField, SCOPE, ScopeField } from "./fields";
import { GroupGrants } from "./GroupGrants";
import { DirectoryNotice, LeaverTag } from "./Leavers";

const CRUMBS: Crumb[] = [{ label: t("nav.admin") }, { label: t("access.title") }];

export function AccessPage() {
  const workspace = useWorkspace();
  if (!workspace.can("access.read", "GLOBAL")) {
    return <PageHeader title={t("access.title")} subtitle={t("access.notAllowed")} crumbs={CRUMBS} />;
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
        crumbs={CRUMBS}
        actions={
          mayGrant && (
            <Button
              leftSection={<Add size={16} />}
              onClick={() => {
                setGranting(true);
              }}
            >
              {t("access.grant")}
            </Button>
          )
        }
      />
      <Stack gap="lg">
        {revoke.isError && <ProblemNotice error={revoke.error} />}
        <DirectoryNotice />
        <Paper withBorder radius="md" p="md" shadow="xs" aria-busy={assignments.isFetching}>
          <Stack gap="sm">
            <TextInput
              id="access-filter"
              aria-label={t("access.filter")}
              placeholder={t("access.filter")}
              leftSection={<Search size={16} />}
              maw={420}
              value={filter}
              onChange={(event) => {
                setFilter(event.currentTarget.value);
              }}
            />
            {assignments.isPending ? (
              <Loading />
            ) : assignments.isError ? (
              <ProblemNotice error={assignments.error} onRetry={() => void assignments.refetch()} />
            ) : shown.length === 0 ? (
              <Empty>{t("access.empty")}</Empty>
            ) : (
              <RecordTable
                label={t("access.title")}
                rows={shown}
                rowKey={(a) => a.assignment_id}
                columns={[
                  {
                    key: "person",
                    header: t("access.col.person"),
                    cell: (a) => (
                      <>
                        <PersonName id={a.user_id} />{" "}
                        <Text span size="sm" c="dimmed">
                          ({a.user_id})
                        </Text>
                        <LeaverTag item={a} />
                      </>
                    ),
                  },
                  { key: "role", header: t("access.col.role"), cell: (a) => <code className="column-name">{a.role}</code> },
                  { key: "scope", header: t("access.col.scope"), cell: (a) => a.scope },
                  { key: "by", header: t("access.col.grantedBy"), cell: (a) => <PersonName id={a.granted_by} /> },
                  { key: "at", header: t("access.col.granted"), cell: (a) => formatDateTime(a.granted_at) },
                  ...(mayGrant
                    ? [
                        {
                          key: "revoke",
                          header: "",
                          cell: (a: Assignment) => (
                            <Button
                              variant="subtle"
                              color="red"
                              size="compact-sm"
                              onClick={() => {
                                setRevoking(a);
                              }}
                            >
                              {t("access.revoke")}
                              <VisuallyHidden>
                                {" "}
                                {a.role} {a.scope} {a.user_id}
                              </VisuallyHidden>
                            </Button>
                          ),
                        },
                      ]
                    : []),
                ]}
              />
            )}
          </Stack>
        </Paper>
        <Pager pager={pager} nextCursor={assignments.data?.next_cursor} busy={assignments.isPlaceholderData} />
        <GroupGrants mayGrant={mayGrant} />
      </Stack>
      {granting && (
        <Grant
          onClose={() => {
            setGranting(false);
          }}
        />
      )}
      <ConfirmDialog
        opened={revoking !== null}
        title={t("access.revoke.title")}
        confirmLabel={t("access.revoke")}
        onClose={() => {
          setRevoking(null);
        }}
        onConfirm={() => {
          if (revoking !== null) revoke.mutate(revoking.assignment_id);
          setRevoking(null);
        }}
      >
        {revoking !== null && t("access.revoke.detail", { role: revoking.role, scope: revoking.scope, user: revoking.user_id })}
      </ConfirmDialog>
    </>
  );
}

function Grant({ onClose }: { onClose: () => void }) {
  const workspace = useWorkspace();
  const { grant } = useAccessChanges();
  const [person, setPerson] = useState<Person | null>(null);
  const [role, setRole] = useState("");
  const [scope, setScope] = useState<string>("");
  const ready = person !== null && role !== "" && SCOPE.test(scope);
  return (
    <Modal opened onClose={onClose} title={t("access.grant.title")} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      <Stack gap="md">
        <PeoplePicker
          id="grant-person"
          label={t("access.grant.person")}
          exclude={[workspace.me.user_id]}
          onChange={setPerson}
        />
        <RoleField id="grant-role" value={role} onChange={setRole} />
        <ScopeField id="grant-scope" value={scope} onChange={setScope} />
        {grant.isError && <ProblemNotice error={grant.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            disabled={!ready}
            loading={grant.isPending}
            onClick={() => {
              if (person === null) return;
              grant.mutate({ user_id: person.user_id, role, scope }, { onSuccess: onClose });
            }}
          >
            {t("access.grant")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
