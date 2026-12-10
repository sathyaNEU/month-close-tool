// What granting a role asks for, to a person or to a group (Stage 9c, 13a; Mantine since Stage 14): the role, and where
// it holds, an entity or GLOBAL, picked from the caller's entities or typed.

import { Autocomplete, Select } from "@mantine/core";

import { useRoles } from "../../api/queries";
import { useWorkspace } from "../../app/workspace";
import { t } from "../../i18n/i18n";

export const SCOPE = /^(GLOBAL|[A-Z0-9]{2,16})$/;

export function RoleField({ id, value, onChange }: { id: string; value: string; onChange: (role: string) => void }) {
  const roles = useRoles();
  return (
    <Select
      id={id}
      label={t("access.grant.role")}
      placeholder={t("access.grant.pickRole")}
      searchable
      data={(roles.data?.items ?? []).map((r) => r.role)}
      value={value === "" ? null : value}
      comboboxProps={{ withinPortal: true }}
      onChange={(role) => {
        onChange(role ?? "");
      }}
    />
  );
}

export function ScopeField({ id, value, onChange }: { id: string; value: string; onChange: (scope: string) => void }) {
  const workspace = useWorkspace();
  return (
    <Autocomplete
      id={id}
      label={t("access.grant.scope")}
      description={t("access.grant.scopeHelp")}
      data={["GLOBAL", ...workspace.entities]}
      value={value}
      // Upward, over the fields above it: below it are the dialog's buttons, which the open list would cover.
      comboboxProps={{ withinPortal: true, position: "top" }}
      onChange={(text) => {
        onChange(text.trim().toUpperCase());
      }}
    />
  );
}
