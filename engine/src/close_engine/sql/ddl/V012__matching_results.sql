-- V012__matching_results.sql: Matching results through the read path (Stage 15b). An item's current state carries its
-- current version's fields, a group its entity and size, and a group's members and an item's moves their entity, so
-- the read path reads each of them from one table, scoped to the caller's entities.
-- Added columns are nullable: rows from before Stage 15b keep nulls until their match set's next run writes them.
-- From here on this file is history.

ALTER TABLE {match__items} ADD COLUMNS (
  entity_id STRING,
  currency STRING,
  amount_minor BIGINT,
  transaction_date DATE,
  value_date DATE,
  reference STRING,
  reference_2 STRING,
  reference_3 STRING,
  description STRING,
  counterparty STRING,
  text_1 STRING,
  text_2 STRING,
  text_3 STRING,
  text_4 STRING,
  text_5 STRING,
  text_6 STRING,
  number_1 BIGINT,
  number_2 BIGINT,
  number_3 BIGINT,
  number_4 BIGINT,
  date_1 DATE,
  date_2 DATE,
  source_key STRING COMMENT 'the identity key values of the landing row, as canonical JSON'
);

ALTER TABLE {match__groups} ADD COLUMNS (
  entity_id STRING COMMENT 'the entity whose items the group holds: a run matches one at a time',
  item_count INT
);

ALTER TABLE {match__group_items} ADD COLUMNS (
  entity_id STRING COMMENT 'the entity whose items the group holds'
);

ALTER TABLE {match__item_state_log} ADD COLUMNS (
  entity_id STRING COMMENT 'the entity of the item'
);
