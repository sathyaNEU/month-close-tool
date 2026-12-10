// Every kind of configuration the platform keeps (Stage 9c), by the API resource that serves it. Three belong to
// entities; the rest are global (close_app/configs.py).

import type { MessageKey } from "../../i18n/i18n";

export interface Kind {
  resource: string;
  /** Its name in a configuration bundle and the API's audit (Stage 16a): the kind the server keeps it as. */
  configKind: string;
  label: MessageKey;
  entityScoped: boolean;
  /** Where a builder of its own edits it (Stage 15c), in place of the JSON editor: new, next version and edit. */
  builder?: string;
}

export const KINDS: Kind[] = [
  { resource: "entities", configKind: "entity_set", label: "kind.entities", entityScoped: false },
  { resource: "accounts", configKind: "chart_of_accounts", label: "kind.accounts", entityScoped: false },
  { resource: "dimensions", configKind: "dimension_set", label: "kind.dimensions", entityScoped: false },
  { resource: "journal-templates", configKind: "journal_template", label: "kind.journal-templates", entityScoped: false },
  { resource: "approval-matrices", configKind: "approval_matrix", label: "kind.approval-matrices", entityScoped: false },
  { resource: "recurring-journals", configKind: "recurring_journal", label: "kind.recurring-journals", entityScoped: true },
  { resource: "journal-rules", configKind: "journal_rule", label: "kind.journal-rules", entityScoped: true },
  { resource: "close-checklists", configKind: "close_checklist", label: "kind.close-checklists", entityScoped: false },
  { resource: "flux-rules", configKind: "flux_rules", label: "kind.flux-rules", entityScoped: false },
  { resource: "reconciliation-profiles", configKind: "reconciliation_profiles", label: "kind.reconciliation-profiles", entityScoped: false },
  { resource: "programs", configKind: "accounting_policy", label: "kind.programs", entityScoped: false },
  { resource: "event-types", configKind: "event_type", label: "kind.event-types", entityScoped: false },
  { resource: "auto-journal-definitions", configKind: "auto_journal_definition", label: "kind.auto-journal-definitions", entityScoped: false },
  { resource: "account-mappings", configKind: "account_mapping", label: "kind.account-mappings", entityScoped: false },
  { resource: "data-sources", configKind: "data_source", label: "kind.data-sources", entityScoped: false, builder: "/matching/data-sources" },
  { resource: "match-sets", configKind: "match_set", label: "kind.match-sets", entityScoped: true, builder: "/matching/sets" },
];

export function kindOf(resource: string | undefined): Kind | undefined {
  return KINDS.find((k) => k.resource === resource);
}

/** The kind a bundle's item names by the server's name for it. */
export function kindByConfigKind(configKind: string): Kind | undefined {
  return KINDS.find((k) => k.configKind === configKind);
}

const base = (kind: Kind) => kind.builder ?? `/admin/configurations/${kind.resource}`;

/** Where a new configuration of the kind is drafted. */
export function newPath(kind: Kind): string {
  return `${base(kind)}/new`;
}

/** Where the next version of a configuration is drafted, starting from version ``from``. */
export function nextPath(kind: Kind, configId: string, from: number): string {
  return `${base(kind)}/${encodeURIComponent(configId)}/new?from=${String(from)}`;
}

/** Where a draft version is edited. */
export function editPath(kind: Kind, configId: string, version: number): string {
  return `${base(kind)}/${encodeURIComponent(configId)}/edit?version=${String(version)}`;
}

/** Whether the caller may author the configuration: the role where it lives, every entity for an entity-scoped one. */
export function mayAuthor(can: (action: string, scope?: string) => boolean, kind: Kind, entityIds: string[]): boolean {
  if (!kind.entityScoped) return can("config.author", "GLOBAL");
  return entityIds.length > 0 && entityIds.every((e) => can("config.author", e));
}
