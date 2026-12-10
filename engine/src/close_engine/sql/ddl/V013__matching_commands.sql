-- V013__matching_commands.sql: People's commands on matching results (Stage 15b-2). A group a person matched by hand,
-- confirmed, rejected or unmatched names the command that did it, and so does each move a command made in the state
-- log, so the lake's trail joins the app's record of who asked, who approved and why.
-- Item status gains held (a person set the item aside, or rejected or unmatched its group): the column is a string.
-- From here on this file is history.

ALTER TABLE {match__groups} ADD COLUMNS (
  command_id STRING COMMENT 'the command of a person that made the group or last changed it'
);

ALTER TABLE {match__item_state_log} ADD COLUMNS (
  command_id STRING COMMENT 'the command of a person behind the move'
);
