BEGIN;
CREATE TABLE IF NOT EXISTS rc3_temporal_run (
  run_id BIGSERIAL PRIMARY KEY,
  scenario VARCHAR(16) NOT NULL,
  batch_id BIGINT NOT NULL,
  report JSON NOT NULL,
  model_data BYTEA NOT NULL,
  created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rc3_temporal_run_batch_id ON rc3_temporal_run(batch_id);
COMMIT;
BEGIN;
CREATE TABLE IF NOT EXISTS rc3_working_revision (
 revision_id BIGSERIAL PRIMARY KEY,batch_id BIGINT NOT NULL,inn VARCHAR(10) NOT NULL,
 "values" JSON NOT NULL,archived BOOLEAN NOT NULL,author VARCHAR(100) NOT NULL,reason VARCHAR(250) NOT NULL,created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rc3_working_revision_batch_id ON rc3_working_revision(batch_id);
CREATE INDEX IF NOT EXISTS ix_rc3_working_revision_inn ON rc3_working_revision(inn);
CREATE TABLE IF NOT EXISTS rc3_enrichment_copy (
 copy_id BIGSERIAL PRIMARY KEY,original_import_id BIGINT NOT NULL,new_import_id BIGINT NOT NULL UNIQUE,target_batch_id BIGINT NOT NULL,author VARCHAR(100) NOT NULL,created_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS rc3_forecast_check (
 check_id BIGSERIAL PRIMARY KEY,journal_id BIGINT NOT NULL,comparison_batch_id BIGINT NOT NULL,report JSON NOT NULL,author VARCHAR(100) NOT NULL,created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rc3_forecast_check_journal_id ON rc3_forecast_check(journal_id);
COMMIT;
BEGIN;
CREATE TABLE IF NOT EXISTS rc3_control_outcome (
 outcome_id BIGSERIAL PRIMARY KEY,batch_id BIGINT NOT NULL,inn VARCHAR(10) NOT NULL,scenario VARCHAR(16) NOT NULL,contact_date DATE NOT NULL,status VARCHAR(16) NOT NULL,result_date DATE,document_ref VARCHAR(200) NOT NULL,result_document_ref VARCHAR(200),author VARCHAR(100) NOT NULL,created_at TIMESTAMPTZ NOT NULL,
 CONSTRAINT uq_rc3_control_outcome UNIQUE(batch_id,inn,scenario,contact_date)
);
CREATE INDEX IF NOT EXISTS ix_rc3_control_outcome_batch_id ON rc3_control_outcome(batch_id);
COMMIT;
