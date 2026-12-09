import { stringifyJson } from "../../api/json";

// What changed between two versions of a configuration (Stage 9c), path by path. Lists of records are matched by
// the field that names each record (an account's code, a template's id...), so adding one account reads as one
// addition rather than every later account changing.

export interface Change {
  /** Where, as a JSON pointer with each list entry named by its key where it has one: /accounts/5020/name. */
  path: string;
  kind: "added" | "removed" | "changed";
  before?: unknown;
  after?: unknown;
}

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

/** Fields that name a record in a configuration's lists, the first one every entry has, unique, being used. */
const IDENTITIES = [
  "id",
  "code",
  "config_id",
  "template_id",
  "entity_id",
  "task_id",
  "column_id",
  "rule_id",
  "source_id",
  "event_type",
  "definition_id",
  "account",
  "level",
  "name",
];

function isRecord(value: unknown): value is Record<string, Json> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** The fields naming every entry of ``items``, each uniquely. */
function identities(items: Json[]): string[] {
  if (items.length === 0 || !items.every(isRecord)) return [];
  return IDENTITIES.filter((key) => {
    const values = items.map((item) => item[key]);
    return (
      values.every((v) => typeof v === "string" || typeof v === "number") &&
      new Set(values.map(String)).size === values.length
    );
  });
}

/** The field naming every entry of ``items``, uniquely, or undefined. */
export function identityOf(items: Json[]): string | undefined {
  return identities(items)[0];
}

/** A field naming the entries of both lists, each list on its own (an empty list takes any). */
function sharedIdentity(before: Json[], after: Json[]): string | undefined {
  if (before.length === 0 && after.length === 0) return undefined;
  const was = before.length === 0 ? undefined : new Set(identities(before));
  const now = after.length === 0 ? undefined : new Set(identities(after));
  return IDENTITIES.find((key) => (was === undefined || was.has(key)) && (now === undefined || now.has(key)) && (was !== undefined || now !== undefined));
}

const pointer = (segment: string | number): string => String(segment).replace(/~/g, "~0").replace(/\//g, "~1");

function same(a: unknown, b: unknown): boolean {
  return stringifyJson(a) === stringifyJson(b); // amounts (*_minor) are BigInts, which JSON.stringify refuses
}

/** Every change from ``before`` to ``after``, in the order the paths sort. */
export function diff(before: unknown, after: unknown, path = ""): Change[] {
  if (same(before, after)) return [];
  if (isRecord(before) && isRecord(after)) {
    const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort();
    return keys.flatMap((key) => {
      const at = `${path}/${pointer(key)}`;
      if (!(key in after)) return [{ path: at, kind: "removed" as const, before: before[key] }];
      if (!(key in before)) return [{ path: at, kind: "added" as const, after: after[key] }];
      return diff(before[key], after[key], at);
    });
  }
  if (Array.isArray(before) && Array.isArray(after)) {
    const key = sharedIdentity(before as Json[], after as Json[]);
    if (key === undefined) {
      const longest = Math.max(before.length, after.length);
      return Array.from({ length: longest }, (_, i) => {
        const at = `${path}/${String(i)}`;
        if (i >= after.length) return [{ path: at, kind: "removed" as const, before: before[i] as unknown }];
        if (i >= before.length) return [{ path: at, kind: "added" as const, after: after[i] as unknown }];
        return diff(before[i], after[i], at);
      }).flat();
    }
    const nameOf = (item: unknown): string => {
      const value = (item as Record<string, Json>)[key];
      return typeof value === "string" ? value : typeof value === "number" ? String(value) : "";
    };
    const named = (items: unknown[]) => new Map(items.map((item) => [nameOf(item), item] as const));
    const was = named(before);
    const now = named(after);
    const names = [...new Set([...was.keys(), ...now.keys()])].sort();
    return names.flatMap((name) => {
      const at = `${path}/${pointer(name)}`;
      if (!now.has(name)) return [{ path: at, kind: "removed" as const, before: was.get(name) }];
      if (!was.has(name)) return [{ path: at, kind: "added" as const, after: now.get(name) }];
      return diff(was.get(name), now.get(name), at);
    });
  }
  return [{ path: path || "/", kind: "changed", before, after }];
}

/** A value as one short line, for showing beside its path. */
export function shortly(value: unknown, max = 120): string {
  const text = value === undefined ? "" : stringifyJson(value);
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}
