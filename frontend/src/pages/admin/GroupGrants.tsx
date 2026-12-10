// Roles granted to groups (Stage 13a, ADR-0028; Mantine since Stage 14): a group as the workspace names it holds a
// role in a scope, and its members hold it while the app knows them as members (it reads a person's groups when they
// sign in). Nobody grants a role to their own group (the server's rule).

import { Add, Search } from "@carbon/icons-react";
import { Button, Group, Modal, Stack, Text, TextInput, VisuallyHidden } from "@mantine/core";
import { useState } from "react";

import { useGroupAssignments, useGroupChanges } from "../../api/queries";
import type { GroupAssignment } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PersonName, ProblemNotice } from "../../components/common";
import { Pager, useDebounced, usePager } from "../../components/Pager";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { ConfirmDialog, Empty, Panel, RecordTable } from "../../ui/page";
import { RoleField, SCOPE, ScopeField } from "./fields";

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
    <Panel
      title={t("groups.title")}
      action={
        mayGrant && (
          <Button
            variant="light"
            size="xs"
            leftSection={<Add size={14} />}
            disabled={!me.groups_known}
            onClick={() => {
              setGranting(true);
            }}
          >
            {t("groups.grant")}
          </Button>
        )
      }
    >
      <Stack gap="sm" aria-busy={grants.isFetching}>
        <Text size="sm" c="dimmed">
          {t("groups.intro")}
        </Text>
        {mayGrant && !me.groups_known && (
          <Text size="sm" c="dimmed">
            {t("groups.unknownYours")}
          </Text>
        )}
        {revoke.isError && <ProblemNotice error={revoke.error} />}
        <TextInput
          id="group-filter"
          aria-label={t("groups.filter")}
          placeholder={t("groups.filter")}
          leftSection={<Search size={16} />}
          maw={420}
          value={filter}
          onChange={(event) => {
            setFilter(event.currentTarget.value);
          }}
        />
        {grants.isPending ? (
          <Loading />
        ) : grants.isError ? (
          <ProblemNotice error={grants.error} onRetry={() => void grants.refetch()} />
        ) : shown.length === 0 ? (
          <Empty>{t("groups.empty")}</Empty>
        ) : (
          <RecordTable
            label={t("groups.title")}
            rows={shown}
            rowKey={(g) => g.assignment_id}
            columns={[
              { key: "group", header: t("groups.col.group"), cell: (g) => g.group },
              { key: "role", header: t("access.col.role"), cell: (g) => <code className="column-name">{g.role}</code> },
              { key: "scope", header: t("access.col.scope"), cell: (g) => g.scope },
              { key: "members", header: t("groups.col.members"), numeric: true, cell: (g) => g.members_known },
              { key: "by", header: t("access.col.grantedBy"), cell: (g) => <PersonName id={g.granted_by} /> },
              { key: "at", header: t("access.col.granted"), cell: (g) => formatDateTime(g.granted_at) },
              ...(mayGrant
                ? [
                    {
                      key: "revoke",
                      header: "",
                      cell: (g: GroupAssignment) => (
                        <Button
                          variant="subtle"
                          color="red"
                          size="compact-sm"
                          onClick={() => {
                            setRevoking(g);
                          }}
                        >
                          {t("access.revoke")}
                          <VisuallyHidden>
                            {" "}
                            {g.role} {g.scope} {g.group}
                          </VisuallyHidden>
                        </Button>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        )}
        <Pager pager={pager} nextCursor={grants.data?.next_cursor} busy={grants.isPlaceholderData} />
      </Stack>
      {granting && (
        <GroupGrant
          onClose={() => {
            setGranting(false);
          }}
        />
      )}
      <ConfirmDialog
        opened={revoking !== null}
        title={t("groups.revoke.title")}
        confirmLabel={t("access.revoke")}
        onClose={() => {
          setRevoking(null);
        }}
        onConfirm={() => {
          if (revoking !== null) revoke.mutate(revoking.assignment_id);
          setRevoking(null);
        }}
      >
        {revoking !== null && t("groups.revoke.detail", { role: revoking.role, scope: revoking.scope, group: revoking.group })}
      </ConfirmDialog>
    </Panel>
  );
}

function GroupGrant({ onClose }: { onClose: () => void }) {
  const { grant } = useGroupChanges();
  const [group, setGroup] = useState("");
  const [role, setRole] = useState("");
  const [scope, setScope] = useState<string>("");
  const name = group.trim();
  const ready = name !== "" && !/[,;]/.test(name) && role !== "" && SCOPE.test(scope);
  return (
    <Modal opened onClose={onClose} title={t("groups.grant")} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      <Stack gap="md">
        <TextInput
          id="grant-group"
          label={t("groups.grant.group")}
          description={t("groups.grant.groupHelp")}
          maxLength={255}
          value={group}
          data-autofocus
          onChange={(event) => {
            setGroup(event.currentTarget.value);
          }}
        />
        <RoleField id="grant-group-role" value={role} onChange={setRole} />
        <ScopeField id="grant-group-scope" value={scope} onChange={setScope} />
        {grant.isError && <ProblemNotice error={grant.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            disabled={!ready}
            loading={grant.isPending}
            onClick={() => {
              grant.mutate({ group: name, role, scope }, { onSuccess: onClose });
            }}
          >
            {t("access.grant")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
