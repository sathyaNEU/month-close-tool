// Names for the generated API types (schema.gen.ts) the screens use.
import type { components } from "./schema.gen";

type Schemas = components["schemas"];
export type WhoAmI = Schemas["WhoAmI"];
export type Person = Schemas["Person"];
export type Journal = Schemas["Journal"];
export type JournalSummary = Schemas["JournalSummary"];
export type JournalList = Schemas["JournalList"];
export type JournalLine = Schemas["JournalLine"];
export type JournalStatus = JournalSummary["status"];
export type JournalAction = Journal["allowed_actions"][number];
export type JournalDraft = Schemas["JournalDraft"];
export type JournalLineIn = Schemas["JournalLineIn"];
export type HistoryEntry = Schemas["HistoryEntry"];
export type Attachment = Schemas["Attachment"];
export type JournalSetup = Schemas["JournalSetup"];
export type JournalTemplate = Schemas["JournalTemplate"];
export type Column = Schemas["Column"];
export type Account = Schemas["Account"];
export type Dimension = Schemas["Dimension"];
export type Period = Schemas["Period"];
export type Notification = Schemas["Notification"];
