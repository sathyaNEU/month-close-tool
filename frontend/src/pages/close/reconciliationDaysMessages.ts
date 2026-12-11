// A daily reconciliation's days panel's own messages (Stage 17d-3): they travel with the reconciliation page, which is
// loaded on demand, rather than with the shell (i18n.messagesOf).

import { messagesOf } from "../../i18n/i18n";

export const RECONCILIATION_DAYS = {
  title: "Business days",
  intro:
    "Each business day of {calendar} in the period, with its GL balance at the day's end and its supporting balance. " +
    "The month is prepared once every day is certified by its rule or explained.",
  summary: "{done} of {total} days done: {certified} certified by the rule, {explained} explained. {open} open.",
  table: "Business days",
  "col.day": "Day",
  "col.gl": "GL balance",
  "col.supporting": "Supporting balance",
  "col.difference": "Difference",
  "col.status": "Status",
  "state.certified": "Certified by the rule",
  "state.explained": "Explained",
  "state.open": "Open",
  "state.unread": "Not read yet",
  "state.notEnded": "Read before it ended",
  explain: "Explain",
  explainDay: "Explain {day}",
  explainTitle: "Explain {day}",
  statement: "The statement's closing balance for the day ({currency})",
  explanation: "Why the day stands as it does",
  amountInvalid: "Enter an amount, such as 1234.56 or -12.50",
  save: "Save the explanation",
  cancel: "Cancel",
  none: "—",
};

export const dt = messagesOf(RECONCILIATION_DAYS);
