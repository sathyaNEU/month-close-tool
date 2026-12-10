-- V015__matching_cleared.sql: when a matched item cleared (Stage 15e-3). A matched item carries the latest transaction
-- date among its match's members, so a reconciliation reads which of a match set's items were still open at a period's
-- end: those dated on or before it that are unmatched, or matched by a match that cleared after it.
-- A row no run has written since this migration has none, and counts as cleared when it was matched.
-- From here on this file is history.

ALTER TABLE {match__items} ADD COLUMNS (
  cleared_on DATE COMMENT 'a matched item: the latest transaction date among its match''s members'
);
