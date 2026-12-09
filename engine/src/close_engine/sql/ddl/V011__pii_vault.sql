-- V011__pii_vault.sql: The vault of personal values (Stage 11d, ADR-0027). Each personal value in the landing tables is
-- a token there, and its clear value is here, one row per token and scope. Only the jobs write it; the app reads it for
-- pii.read. Generated once from close_contracts.table_schemas; from here on it is history and never edited.

CREATE TABLE IF NOT EXISTS {pii__vault} (
  token STRING NOT NULL COMMENT 'pii_ and 32 hex characters (close_contracts.personal)',
  scope STRING NOT NULL COMMENT 'the entity whose landing rows carried the token, or GLOBAL for rows of none',
  source_column STRING NOT NULL COMMENT 'the landing column it was first seen in, as schema.table.column',
  value STRING NOT NULL COMMENT 'the clear value'
) USING DELTA
COMMENT 'The clear value of each token (Stage 11d, ADR-0027): written by the jobs, revealed through pii.read'
TBLPROPERTIES ('delta.dataSkippingStatsColumns' = 'token,scope,source_column', 'delta.deletedFileRetentionDuration' = 'interval 7 days', 'delta.enableDeletionVectors' = 'false', 'delta.logRetentionDuration' = 'interval 7 days');
