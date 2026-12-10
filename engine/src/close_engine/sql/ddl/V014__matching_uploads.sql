-- V014__matching_uploads.sql: Files people upload to data sources (Stage 15e-1). One table holds every upload
-- source's rows: the source, the entity, the upload and the row's line in the file, when the file was uploaded, and
-- the row's values by column name as canonical JSON text. The upload_ref job writes it; a matching run types the
-- values by the source's file layout. From here on this file is history.

CREATE TABLE IF NOT EXISTS {landing__matching_uploads} (
  source_id STRING NOT NULL COMMENT 'the upload data source',
  entity_id STRING NOT NULL COMMENT 'the entity the upload is for',
  upload_id STRING NOT NULL,
  row_number INT NOT NULL COMMENT 'the line of the row in the file, the header being line 1',
  uploaded_at TIMESTAMP NOT NULL COMMENT 'when the file was uploaded: the latest upload of a key wins',
  row_values STRING NOT NULL COMMENT 'the values of the row by column name, as canonical JSON text'
) USING DELTA
PARTITIONED BY (source_id)
TBLPROPERTIES ('delta.appendOnly' = 'true');
