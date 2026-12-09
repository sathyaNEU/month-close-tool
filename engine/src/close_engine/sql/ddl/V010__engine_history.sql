-- V010__engine_history.sql: The engine's match and ledger tables keep 400 days of Delta history (Stage 11a, ADR-0024).
-- The writer check reads who committed to each table from its history, and an audit samples a year; Delta's default
-- is 30 days. Every table in close_contracts.table_schemas.ENGINE_WRITTEN. From here on this file is history.

ALTER TABLE {match__item_versions} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {match__items} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {match__groups} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {match__group_items} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {match__adjustment_requests} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {match__item_state_log} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {match__timing_classifications} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {ledger__accounting_events} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {ledger__subledger_lines} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {ledger__gl_rollup_lines} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {ledger__gl_outbox} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {ledger__adjustment_consumption} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {ledger__journal_lines} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');

ALTER TABLE {ledger__journal_postings} SET TBLPROPERTIES ('delta.logRetentionDuration' = 'interval 400 days');
