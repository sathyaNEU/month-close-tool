// Reconciliation profiles as their builder edits them (Stage 17d-2): the shape the contract defines
// (close_contracts.config.reconciliation), filled out from whatever a version holds with the contract's defaults, and
// the problems the builder can tell before the server does. The server checks everything again on save, the chart,
// the entities, the match sets and the people's roles included.

export const RISKS = ["low", "medium", "high"] as const;
export const FREQUENCIES = ["monthly", "quarterly", "daily"] as const; // Stage 17d-3: daily
export const SOURCES = ["entered", "stored_value", "seller_payables", "psp_balance", "match_set", "schedule"] as const;
export const TEMPLATES = ["standard", "bank", "prepaid", "accrual"] as const;
export const RULES = ["zero_balance", "no_activity", "within_tolerance_of_last", "matched"] as const;
export const SIDES = ["a", "b", "c"] as const;
export const STEPS = ["prepare", "review", "approve"] as const;
export type Risk = (typeof RISKS)[number];
export type Frequency = (typeof FREQUENCIES)[number];
export type Source = (typeof SOURCES)[number];
export type Template = (typeof TEMPLATES)[number];
export type Rule = (typeof RULES)[number];
export type Side = (typeof SIDES)[number];
export type Step = (typeof STEPS)[number];
export const MAX_QUESTIONS = 20;
export const MAX_GROUP = 49;
const NAME = /^[a-z][a-z0-9_]{0,40}$/;
const SLUG = /^[a-z][a-z0-9_]{2,63}$/;
const CURRENCY = /^[A-Z]{3}$/;

export interface ProfileSpec {
  profile_id: string;
  name: string;
  account: string;
  group: string[];
  entities: string[];
  risk: Risk;
  frequency: Frequency;
  preparer: string;
  reviewer: string;
  approver: string | null;
  supporting: Source;
  matching: { match_set_id: string; side: Side; negate: boolean } | null;
  tolerance_minor: Record<string, bigint>;
  tolerance_bps: number;
  template: Template;
  auto_certify: Rule | null;
  stale_after_days: number | null;
  instructions: string;
  checklist: { question_id: string; text: string }[];
}

export interface ProfilesSpec {
  profiles_id: string;
  name: string;
  profiles: ProfileSpec[];
  statements: Record<Step, string | null>;
}

const record = (value: unknown): Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const text = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
const strings = (value: unknown): string[] => list(value).filter((v): v is string => typeof v === "string");
const whole = (value: unknown): number | null =>
  typeof value === "bigint" ? Number(value) : typeof value === "number" && Number.isInteger(value) ? value : null;
const one = <T extends string>(choices: readonly T[], value: unknown, fallback: T): T =>
  choices.find((c) => c === value) ?? fallback;

export function asProfile(value: unknown): ProfileSpec {
  const p = record(value);
  const matching = p.matching === null || p.matching === undefined ? null : record(p.matching);
  return {
    profile_id: text(p.profile_id),
    name: text(p.name),
    account: text(p.account),
    group: strings(p.group),
    entities: strings(p.entities),
    risk: one(RISKS, p.risk, "medium"),
    frequency: one(FREQUENCIES, p.frequency, "monthly"),
    preparer: text(p.preparer),
    reviewer: text(p.reviewer),
    approver: typeof p.approver === "string" ? p.approver : null,
    supporting: one(SOURCES, p.supporting, "entered"),
    matching:
      matching === null
        ? null
        : { match_set_id: text(matching.match_set_id), side: one(SIDES, matching.side, "a"), negate: matching.negate === true },
    tolerance_minor: Object.fromEntries(
      Object.entries(record(p.tolerance_minor)).flatMap(([currency, amount]) => {
        const n = whole(amount);
        return typeof amount === "bigint" ? [[currency, amount]] : n === null ? [] : [[currency, BigInt(n)]];
      }),
    ),
    tolerance_bps: whole(p.tolerance_bps) ?? 0,
    template: one(TEMPLATES, p.template, "standard"),
    auto_certify: RULES.find((r) => r === p.auto_certify) ?? null,
    stale_after_days: whole(p.stale_after_days),
    instructions: text(p.instructions),
    checklist: list(p.checklist).map((q) => ({ question_id: text(record(q).question_id), text: text(record(q).text) })),
  };
}

export function asProfiles(value: unknown): ProfilesSpec {
  const s = record(value);
  const statements = record(s.statements);
  return {
    profiles_id: text(s.profiles_id),
    name: text(s.name),
    profiles: list(s.profiles).map(asProfile),
    statements: {
      prepare: typeof statements.prepare === "string" ? statements.prepare : null,
      review: typeof statements.review === "string" ? statements.review : null,
      approve: typeof statements.approve === "string" ? statements.approve : null,
    },
  };
}

/** A new profile, its id not taken by the set's others. */
export function newProfile(taken: readonly string[]): ProfileSpec {
  let n = taken.length + 1;
  while (taken.includes(`profile_${String(n)}`)) n += 1;
  return { ...asProfile({}), profile_id: `profile_${String(n)}`, name: "" };
}

/** Every account a profile reconciles as one: its own, then its group's. */
export function accountsOf(profile: Pick<ProfileSpec, "account" | "group">): string[] {
  return [profile.account, ...profile.group].filter((a) => a !== "");
}

export type ProfileProblem =
  | "id"
  | "name"
  | "account"
  | "people"
  | "same_people"
  | "high_needs_approver"
  | "approver_only_high"
  | "high_never_automatic"
  | "matching"
  | "schedule"
  | "bank_entered"
  | "daily"
  | "matched_needs_match_set"
  | "stale_only_matched"
  | "stale_days"
  | "bps"
  | "tolerance"
  | "group"
  | "group_size"
  | "checklist_size"
  | "question";

/** What the contract would refuse in one profile, each once, in a stable order. */
export function profileProblems(p: ProfileSpec): ProfileProblem[] {
  const out: ProfileProblem[] = [];
  const add = (problem: ProfileProblem, when: boolean) => {
    if (when) out.push(problem);
  };
  add("id", !NAME.test(p.profile_id));
  add("name", p.name.trim() === "" || p.name.length > 200);
  add("account", p.account.trim() === "");
  add("people", p.preparer.trim() === "" || p.reviewer.trim() === "");
  const people = [p.preparer, p.reviewer, ...(p.approver === null ? [] : [p.approver])].filter((x) => x !== "");
  add("same_people", new Set(people).size !== people.length);
  add("high_needs_approver", p.risk === "high" && (p.approver === null || p.approver === ""));
  add("approver_only_high", p.risk !== "high" && p.approver !== null);
  add("high_never_automatic", p.risk === "high" && p.auto_certify !== null);
  add("matching", (p.supporting === "match_set") !== (p.matching !== null) || p.matching?.match_set_id === "");
  add("schedule", (p.template === "prepaid" || p.template === "accrual") !== (p.supporting === "schedule"));
  add("bank_entered", p.template === "bank" && p.supporting !== "entered");
  add("daily", p.frequency === "daily" && p.template !== "bank" && p.supporting !== "match_set"); // Stage 17d-3
  add("matched_needs_match_set", p.auto_certify === "matched" && p.supporting !== "match_set");
  add("stale_only_matched", p.stale_after_days !== null && p.auto_certify !== "matched");
  add("stale_days", p.stale_after_days !== null && (p.stale_after_days < 1 || p.stale_after_days > 3650));
  add("bps", !Number.isInteger(p.tolerance_bps) || p.tolerance_bps < 0 || p.tolerance_bps > 10_000);
  add("tolerance", Object.entries(p.tolerance_minor).some(([c, amount]) => !CURRENCY.test(c) || amount < 0n));
  add("group", new Set(p.group).size !== p.group.length || p.group.includes(p.account));
  add("group_size", p.group.length > MAX_GROUP);
  add("checklist_size", p.checklist.length > MAX_QUESTIONS);
  const ids = p.checklist.map((q) => q.question_id);
  add(
    "question",
    new Set(ids).size !== ids.length || p.checklist.some((q) => !NAME.test(q.question_id) || q.text.trim() === "" || q.text.length > 500),
  );
  return out;
}

export type SetProblem = { kind: "id" } | { kind: "name" } | { kind: "none" } | { kind: "twice"; profile: string } | { kind: "account_twice"; account: string };

/** What the contract would refuse in the set: its id and name, profiles' ids twice, an account twice in an entity. */
export function setProblems(s: ProfilesSpec): SetProblem[] {
  const out: SetProblem[] = [];
  if (!SLUG.test(s.profiles_id)) out.push({ kind: "id" });
  if (s.name.trim() === "") out.push({ kind: "name" });
  if (s.profiles.length === 0) out.push({ kind: "none" });
  const seen = new Set<string>();
  for (const p of s.profiles) {
    if (seen.has(p.profile_id)) out.push({ kind: "twice", profile: p.profile_id });
    seen.add(p.profile_id);
  }
  const byAccount = new Map<string, ProfileSpec[]>();
  for (const p of s.profiles) for (const a of accountsOf(p)) byAccount.set(a, [...(byAccount.get(a) ?? []), p]);
  for (const [account, ps] of byAccount) {
    const clash = ps.some((a, i) =>
      ps.slice(i + 1).some((b) => a.entities.length === 0 || b.entities.length === 0 || a.entities.some((e) => b.entities.includes(e))),
    );
    if (clash) out.push({ kind: "account_twice", account });
  }
  return out;
}
