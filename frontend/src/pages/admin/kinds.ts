// Every kind of configuration the platform keeps (Stage 9c), by the API resource that serves it. Two belong to
// entities; the rest are global (close_app/configs.py).

import type { MessageKey } from "../../i18n/i18n";

export interface Kind {
  resource: string;
  label: MessageKey;
  entityScoped: boolean;
  /** Where a builder of its own edits it (Stage 15c), in place of the JSON editor: new, next version and edit. */
  builder?: string;
}

export const KINDS: Kind[] = [
  { resource: "entities", label: "kind.entities", entityScoped: false },
  { resource: "accounts", label: "kind.accounts", entityScoped: false },
  { resource: "dimensions", label: "kind.dimensions", entityScoped: false },
  { resource: "journal-templates", label: "kind.journal-templates", entityScoped: false },
  { resource: "approval-matrices", label: "kind.approval-matrices", entityScoped: false },
  { resource: "recurring-journals", label: "kind.recurring-journals", entityScoped: true },
  { resource: "close-checklists", label: "kind.close-checklists", entityScoped: false },
  { resource: "flux-rules", label: "kind.flux-rules", entityScoped: false },
  { resource: "programs", label: "kind.programs", entityScoped: false },
  { resource: "event-types", label: "kind.event-types", entityScoped: false },
  { resource: "auto-journal-definitions", label: "kind.auto-journal-definitions", entityScoped: false },
  { resource: "account-mappings", label: "kind.account-mappings", entityScoped: false },
  { resource: "data-sources", label: "kind.data-sources", entityScoped: false, builder: "/matching/data-sources" },
  { resource: "match-sets", label: "kind.match-sets", entityScoped: true, builder: "/matching/sets" },
];

export function kindOf(resource: string | undefined): Kind | undefined {
  return KINDS.find((k) => k.resource === resource);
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
